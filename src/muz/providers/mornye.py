"""Adapter to Mornye (https://github.com/mornyeapp/Mornye-Python).

Mornye is a downloader first. Two consequences for muz:

* there is no public lyrics lookup - lyrics are fetched only as a step of a
  download - so ``--fetch lyrics`` keeps using the built-in Deezer + LRCLIB
  client, and this provider never returns lyrics;
* its Spotify metadata client is an optional extension (``utilities.sflx``)
  which nothing installs by default. Without it every lookup raises, so this
  provider returns nothing instead of failing and ``auto`` falls back to the
  built-in client.

Everything Mornye-specific is in this file: the package's public API is
``AsyncMornye.search()`` and ``get_track_metadata()``, and the import is lazy so
muz works without the package at all.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile

from muz.providers.base import Found, Query

# Mornye tag name -> muz tag name. None drops the value: iTunes' explicit flag
# is not something muz fills.
RENAME: dict[str, str | None] = {"UPC": "BARCODE", "ITUNESADVISORY": None}
# Extra fields TrackMetadata exposes that as_flac_tags() does not cover.
EXTRA = (("upc", "BARCODE"), ("album_type", "RELEASETYPE"))
DURATION_TOLERANCE_S = 3.0
LOG_LEVEL = logging.CRITICAL


def _tokens(text: str) -> set[str]:
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if w}


def _score(query: Query, track: dict) -> float:
    """How well one search hit matches the track we are filling."""
    score = 0.0
    title = str(track.get("title") or "")
    if _tokens(title) == _tokens(query.title):
        score += 3
    elif _tokens(query.title) <= _tokens(title):
        score += 1
    artists = _tokens(str(track.get("artists") or ""))
    wanted = _tokens(query.artist)
    if wanted and wanted <= artists:
        score += 2
    elif wanted & artists:
        score += 1
    duration_ms = int(track.get("duration_ms") or 0)
    if query.duration and duration_ms:
        if abs(duration_ms / 1000 - query.duration) <= DURATION_TOLERANCE_S:
            score += 2
    album = _tokens(str(track.get("album") or ""))
    if query.album and album and _tokens(query.album) == album:
        score += 1
    isrc = str(track.get("isrc") or "")
    if query.isrc and isrc and query.isrc.upper() == isrc.upper():
        score += 3
    return score


class MornyeProvider:
    """Mornye first, the built-in Deezer + LRCLIB client as a second source.

    Mornye answers nothing at all when its utilities extension is not configured
    (the usual case out of the box) and never answers lyrics, so a came-back-empty
    lookup is not an error - it just means the built-in client gets asked instead.
    """

    name = "Mornye"

    def __init__(self) -> None:
        self._fallback = None
        self._mornye_failed = 0

    def _builtin(self):
        if self._fallback is None:
            from muz.providers.builtin import BuiltinProvider

            self._fallback = BuiltinProvider()
        return self._fallback

    async def _lookup(self, query: Query, want: set[str]) -> Found:
        from mornye import AsyncMornye

        found = Found(source="mornye")
        if not (want & {"tags", "cover"}):
            return found
        with tempfile.TemporaryDirectory(prefix="muz-mornye-") as work:
            # services=[] / enrich_metadata=False: nothing is downloaded and no
            # provider extension is touched, only the catalogue lookup happens.
            client = AsyncMornye(
                output_dir=work,
                services=[],
                embed_lyrics=False,
                enrich_metadata=False,
                log_level=LOG_LEVEL,
            )
            async with client:
                track = await self._best_match(client, query)
                if not track:
                    return found
                meta = await self._metadata(client, track)
                if "tags" in want:
                    found.tags.update(self._tags(meta, track))
                if "cover" in want:
                    found.cover_url = self._cover(meta, track)
        return found

    async def _best_match(self, client, query: Query) -> dict | None:
        text = " ".join(part for part in (query.artist, query.title, query.album) if part)
        result = await client.search(text, limit=10)
        tracks = [t for t in result.get("tracks", []) if isinstance(t, dict)]
        if not tracks:
            return None
        best = max(tracks, key=lambda t: _score(query, t))
        return best if _score(query, best) >= 3 else None

    async def _metadata(self, client, track: dict):
        ref = str(track.get("external_url") or track.get("id") or "")
        if not ref:
            return None
        try:
            return await client.get_track_metadata(ref)
        except Exception:
            # An extension that cannot answer is not an error for a dry run.
            return None

    def _tags(self, meta, track: dict) -> dict[str, list[str]]:
        tags: dict[str, list[str]] = {}
        if meta is not None:
            for key, value in meta.as_flac_tags().items():
                key = RENAME.get(key, key)
                if key and value:
                    tags[key] = [str(value)]
            for attr, key in EXTRA:
                value = getattr(meta, attr, "")
                if value:
                    tags[key] = [str(value)]
            if meta.genre:
                tags["GENRE"] = [str(meta.genre)]
            return tags
        # Search results already carry title, artists, album, cover and ISRC;
        # their release date is missing, so only the safe fields are used.
        isrc = str(track.get("isrc") or "")
        if isrc:
            tags["ISRC"] = [isrc]
        return tags

    def _cover(self, meta, track: dict) -> str:
        if meta is not None and getattr(meta, "cover_url", ""):
            return str(meta.cover_url)
        return str(track.get("cover") or "")

    def lookup(self, query: Query, want: set[str]) -> Found:
        if self._mornye_failed < 3:
            try:
                found = asyncio.run(self._lookup(query, want))
                if found.tags or found.cover_url or found.lyrics:
                    return found
            except Exception:
                # Missing package, missing utilities.sflx extension, network down.
                self._mornye_failed += 1
        return self._builtin().lookup(query, want)


__all__ = ["MornyeProvider"]
