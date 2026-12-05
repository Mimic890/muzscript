"""MusicBrainz (+ AcoustID) as the metadata source.

Why two services: MusicBrainz knows far more about underground and non-Spotify
releases than Deezer does, but its search is name-based and can pick the wrong
recording. AcoustID identifies a file by its Chromaprint fingerprint and returns
a MusicBrainz recording id, which turns a guess into a fact - it needs an API key
(free, https://acoustid.org/new-application) and `fpcalc` from
libchromaprint-tools.

MusicBrainz has no lyrics at all, so lyrics are always asked from the built-in
LRCLIB + Deezer client; the same client answers when MusicBrainz has no match.
MusicBrainz allows one request per second from an IP, so every call goes through
one lock with a one-second gap - a big run is slow on purpose.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from muz import __version__
from muz.providers.base import Found, Query

MB_API = "https://musicbrainz.org/ws/2"
COVER_ART = "https://coverartarchive.org"
ACOUSTID_API = "https://api.acoustid.org/v2/lookup"
USER_AGENT = f"muz/{__version__} (https://github.com/mimic890/muzscript)"
MIN_INTERVAL_S = 1.0
DURATION_TOLERANCE_MS = 3000
# MusicBrainz tags are free-form ("seen live", "3 star"); these read like genres.
GENRE_LIMIT = 4


@dataclass
class Candidate:
    score: float = 0.0
    recording: dict = field(default_factory=dict)
    release: dict = field(default_factory=dict)
    confidence: str = ""


# MusicBrainz writes genres in lower case ("electro house"); the rest of a
# library is Title Case, and Navidrome groups by the exact string.
SMALL_WORDS = {"and", "of", "the", "in", "or", "a", "to", "for", "n"}


def title_case(value: str) -> str:
    words = value.split()
    out = []
    for i, word in enumerate(words):
        if i and word.lower() in SMALL_WORDS:
            out.append(word.lower())
            continue
        if "&" in word:  # r&b -> R&B
            word = "&".join([word.split("&")[0]] + [part[:1].upper() + part[1:] for part in word.split("&")[1:]])
        if word[:1].isalpha():
            word = word[0].upper() + word[1:]
        out.append(word)
    return " ".join(out)


def _describe(recording: dict) -> str:
    title = str(recording.get("title") or "")
    artists = ", ".join(str(c.get("name") or "") for c in recording.get("artist-credit") or [])
    length = int(recording.get("length") or 0)
    return f"{artists} - {title}" + (f" ({length // 1000}s)" if length else "")


def _tokens(text: str) -> set[str]:
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if w}


def _quote(text: str) -> str:
    """Escape a Lucene query value for the MusicBrainz search API."""
    return "".join("\\" + c if c in '\\"()[]{}:+-!^~*?|&/' else c for c in text)


class MusicBrainzProvider:
    name = "MusicBrainz"

    def __init__(self, acoustid_key: str = ""):
        self.acoustid_key = acoustid_key.strip()
        self._lock = threading.Lock()
        self._last_call = 0.0
        self._fallback = None
        self._acoustid_off = not self.acoustid_key
        self.warnings: list[str] = []

    # ---------------------------------------------------------------- http

    def _sleep(self) -> None:
        elapsed = time.monotonic() - self._last_call
        if elapsed < MIN_INTERVAL_S:
            time.sleep(MIN_INTERVAL_S - elapsed)
        self._last_call = time.monotonic()

    def _json(self, url: str, params: dict | None = None, timeout: float = 20, attempts: int = 3) -> dict | None:
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        for attempt in range(attempts):
            with self._lock:
                self._sleep()
                try:
                    with urllib.request.urlopen(request, timeout=timeout) as response:
                        return json.loads(response.read())
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:  # no cover, no such release: not an error
                        return None
                    if exc.code in (400, 401, 403):
                        # AcoustID answers a rejected key with HTTP 400 and a JSON
                        # body that says why; keep it so the caller can report it.
                        try:
                            payload = json.loads(exc.read())
                        except (ValueError, OSError):
                            return None
                        return payload if isinstance(payload, dict) else None
                    if exc.code not in (429, 500, 502, 503) or attempt == attempts - 1:
                        return None
                    wait = 2 * (attempt + 1)
                except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                    if attempt == attempts - 1:
                        return None
                    wait = 2 * (attempt + 1)
            time.sleep(wait)
        return None

    # ------------------------------------------------------------ acoustid

    def _fingerprint(self, path: Path) -> tuple[int, str] | None:
        if shutil.which("fpcalc") is None:
            return None
        try:
            out = subprocess.run(
                ["fpcalc", "-json", "-length", "120", str(path)],
                capture_output=True,
                text=True,
                timeout=120,
                check=True,
            )
            data = json.loads(out.stdout)
            return int(data["duration"]), str(data["fingerprint"])
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            return None

    def _acoustid_recordings(self, query: Query) -> list[tuple[str, float]]:
        """MusicBrainz recording ids from the file's own fingerprint, best first."""
        if self._acoustid_off or not self.acoustid_key or not (query.path and Path(query.path).is_file()):
            return []
        print_ = self._fingerprint(Path(query.path))
        if not print_:
            return []
        duration, fingerprint = print_
        data = self._json(
            ACOUSTID_API,
            {
                "client": self.acoustid_key,
                "meta": "recordings releasegroups",
                "duration": duration,
                "fingerprint": fingerprint,
                "format": "json",
            },
        )
        if data and data.get("status") == "error":
            # A wrong key would otherwise fail every track in the run: say it once
            # and carry on with the name-based search. Lookups run in several
            # threads, so the flag is set under the lock to keep it to one line.
            message = (data.get("error") or {}).get("message") or "request failed"
            with self._lock:
                if not self._acoustid_off:
                    self._acoustid_off = True
                    self.warnings.append(f"AcoustID rejected the key ({message}); matching by name instead")
            return []
        if not data or data.get("status") != "ok":
            return []
        found: list[tuple[str, float]] = []
        for result in data.get("results", []):
            score = float(result.get("score") or 0)
            if score < 0.5:
                continue
            for recording in result.get("recordings") or []:
                if recording.get("id"):
                    found.append((str(recording["id"]), score))
        found.sort(key=lambda item: -item[1])
        return found

    # ----------------------------------------------------------------- mb

    def _search(self, query: Query) -> list[dict]:
        parts = []
        if query.title:
            parts.append(f'recording:"{_quote(query.title)}"')
        if query.artist:
            parts.append(f'artist:"{_quote(query.artist)}"')
        if query.isrc:
            parts.append(f'isrc:{_quote(query.isrc)}')
        if not parts:
            return []
        data = self._json(f"{MB_API}/recording", {"query": " AND ".join(parts), "fmt": "json", "limit": 8})
        return list((data or {}).get("recordings") or [])

    def _by_id(self, recording_id: str) -> dict | None:
        return self._json(
            f"{MB_API}/recording/{recording_id}",
            {"inc": "isrcs+releases+genres+artist-credits", "fmt": "json"},
        )

    def _score(self, query: Query, recording: dict) -> float:
        score = float(recording.get("score") or 0) / 100 * 3
        if _tokens(query.title) and _tokens(query.title) == _tokens(str(recording.get("title") or "")):
            score += 3
        credits = " ".join(str(c.get("name") or "") for c in recording.get("artist-credit") or [])
        if query.artist and _tokens(query.artist) <= _tokens(credits):
            score += 2
        length = int(recording.get("length") or 0)
        if query.duration and length and abs(length - int(query.duration * 1000)) <= DURATION_TOLERANCE_MS:
            score += 2
        isrcs = {str(v).upper() for v in recording.get("isrcs") or []}
        if query.isrc and query.isrc.upper() in isrcs:
            score += 4
        return score

    def _release(self, recording: dict, query: Query) -> dict:
        """Pick the release that best matches the album we already have."""
        releases = [r for r in recording.get("releases") or [] if r.get("id")]
        if not releases:
            return {}
        if query.album:
            wanted = _tokens(query.album)
            for release in releases:
                if _tokens(str(release.get("title") or "")) == wanted:
                    return release
        return releases[0]

    def _verdict(self, query: Query, recording: dict) -> str:
        """How much the recording can be trusted to be the track we hold.

        A name search that agrees on the title and the artist but not on the
        length is a re-release, a remix or a live version - usable, but it must
        not be presented as a fact.
        """
        title_ok = _tokens(query.title) and _tokens(query.title) == _tokens(str(recording.get("title") or ""))
        if not title_ok:
            return ""
        credits = " ".join(str(c.get("name") or "") for c in recording.get("artist-credit") or [])
        artist_ok = bool(query.artist) and _tokens(query.artist) <= _tokens(credits)
        if not artist_ok:
            return ""
        length = int(recording.get("length") or 0)
        if query.duration and length:
            if abs(length - int(query.duration * 1000)) <= DURATION_TOLERANCE_MS:
                return "title+duration"
            return "title"
        return "title"

    def _match(self, query: Query) -> Candidate | None:
        ids = self._acoustid_recordings(query)
        for recording_id, _ in ids:
            candidate = self._by_id(recording_id)
            if candidate is None:
                continue
            # A fingerprint says "this audio", but AcoustID's corpus is small and
            # short pop tracks collide: insist that the recording also carries the
            # title we have and the same length before believing it.
            verdict = self._verdict(query, candidate)
            return Candidate(
                recording=candidate,
                release=self._release(candidate, query),
                confidence=f"fingerprint+{verdict}" if verdict else "fingerprint",
            )
        found = self._search(query)
        if not found:
            return None
        best = max(found, key=lambda r: self._score(query, r))
        if self._score(query, best) < 3:
            return None
        verdict = self._verdict(query, best)
        if not verdict:
            return None
        return Candidate(recording=best, release=self._release(best, query), confidence=verdict)

    # ------------------------------------------------------------- output

    def _tags(self, candidate: Candidate, release_details: dict) -> dict[str, list[str]]:
        rec = candidate.recording
        # The search result carries date and track counts, /release carries the
        # barcode and label; neither has everything.
        release = {**(candidate.release or {}), **(release_details or {})}
        tags: dict[str, list[str]] = {}

        def put(key: str, value) -> None:
            if value:
                tags[key] = [str(value)]

        isrcs = rec.get("isrcs") or []
        if isrcs:
            tags["ISRC"] = [str(isrcs[0])]
        put("DATE", release.get("date"))
        total = release.get("track-count")
        if total:
            tags["TRACKTOTAL"] = [str(total)]
        media = release.get("media") or []
        if len(media) > 1:
            tags["DISCTOTAL"] = [str(len(media))]
        put("BARCODE", release.get("barcode"))
        label_info = release.get("label-info") or []
        if label_info:
            label = (label_info[0].get("label") or {}).get("name")
            put("ORGANIZATION", label)
        release_group = release.get("release-group") or {}
        put("RELEASETYPE", release_group.get("primary-type"))
        genres = [title_case(g.get("name")) for g in (rec.get("genres") or []) if g.get("name")]
        if genres:
            tags["GENRE"] = genres[:GENRE_LIMIT]
        return tags

    def _cover(self, candidate: Candidate) -> str:
        release_id = (candidate.release or {}).get("id")
        return f"{COVER_ART}/release/{release_id}/front-500" if release_id else ""

    def _builtin(self):
        if self._fallback is None:
            from muz.providers.builtin import BuiltinProvider

            self._fallback = BuiltinProvider()
        return self._fallback

    def lookup(self, query: Query, want: set[str]) -> Found:
        found = Found(source="musicbrainz")
        candidate = None
        try:
            candidate = self._match(query)
        except Exception:
            candidate = None

        if candidate is not None:
            found.confidence = candidate.confidence
            found.matched = _describe(candidate.recording)
            if "tags" in want or "genres" in want:
                release_details: dict = {}
                release_id = (candidate.release or {}).get("id")
                if release_id:
                    release_details = self._json(f"{MB_API}/release/{release_id}", {"inc": "labels", "fmt": "json"}) or {}
                found.tags = self._tags(candidate, release_details)
                if not found.tags.get("GENRE"):
                    # The recording often has no genre while its release group has
                    # one ("rock", "hip hop") - better than nothing, same release.
                    group_id = ((candidate.release or {}).get("release-group") or {}).get("id")
                    if group_id:
                        group = self._json(
                            f"{MB_API}/release-group/{group_id}", {"inc": "genres", "fmt": "json"}
                        ) or {}
                        names = [title_case(g.get("name")) for g in (group.get("genres") or []) if g.get("name")]
                        if names:
                            found.tags["GENRE"] = names[:GENRE_LIMIT]
            if "cover" in want:
                found.cover_url = self._cover(candidate)

        # MusicBrainz never has lyrics and often has no genre; the fast client
        # fills whatever is still missing, field by field.
        if want & {"tags", "cover", "lyrics"}:
            other = self._builtin().lookup(query, want)
            added = False
            for key, values in (other.tags or {}).items():
                if key not in found.tags:
                    found.tags[key] = values
                    added = True
            if "cover" in want and not found.cover_url and other.cover_url:
                found.cover_url = other.cover_url
                added = True
            if "lyrics" in want and other.lyrics:
                found.lyrics = other.lyrics
                added = True
            if added:
                found.source = f"{found.source} + {other.source}"
        return found


__all__ = ["MusicBrainzProvider"]
