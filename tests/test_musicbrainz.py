import urllib.parse

import pytest

from muz.providers.base import Query
from muz.providers.builtin import BuiltinProvider
from muz.providers.musicbrainz import Candidate, MusicBrainzProvider

RECORDING = {
    "id": "rec-1",
    "score": 100,
    "title": "Faded",
    "length": 212000,
    "artist-credit": [{"name": "Alan Walker"}],
    "isrcs": ["NOG841549010"],
    "genres": [{"name": "electronic"}, {"name": "dance"}],
    "releases": [
        {"id": "rel-1", "title": "Faded", "date": "2015-12-04", "track-count": 4,
         "release-group": {"primary-type": "Single"}},
    ],
}

RELEASE = {
    "id": "rel-1",
    "barcode": "886446321981",
    "label-info": [{"label": {"name": "Kreatell Music"}}],
    "media": [{"track-count": 4}],
}


@pytest.fixture
def provider(monkeypatch):
    p = MusicBrainzProvider()
    monkeypatch.setattr(p, "_sleep", lambda: None)
    return p


def test_genres_are_title_cased(provider):
    from muz.providers.musicbrainz import title_case

    assert title_case("electro house") == "Electro House"
    assert title_case("drum and bass") == "Drum and Bass"
    assert title_case("r&b") == "R&B"
    tags = provider._tags(Candidate(recording=RECORDING, release=RELEASE), RELEASE)
    assert tags["GENRE"] == ["Electronic", "Dance"]


def test_verdict_needs_title_and_artist(provider):
    rec = {"title": "Faded", "length": 212000, "artist-credit": [{"name": "Alan Walker"}]}
    assert provider._verdict(Query(title="Faded", artist="Alan Walker", duration=212.0), rec) == "title+duration"
    # 30 seconds longer: a remix or an extended version, usable but not a fact.
    assert provider._verdict(Query(title="Faded", artist="Alan Walker", duration=182.0), rec) == "title"
    assert provider._verdict(Query(title="Faded (Remix)", artist="Alan Walker", duration=212.0), rec) == ""
    assert provider._verdict(Query(title="Faded", artist="Someone Else", duration=212.0), rec) == ""


def fake_json(monkeypatch, provider, responses: dict):
    calls = []

    def _json(url, params=None, timeout=20):
        calls.append((url, params or {}))
        full = f"{url}?{urllib.parse.urlencode(params)}" if params else url
        for fragment, value in responses.items():
            if fragment in full:
                return value
        return None

    monkeypatch.setattr(provider, "_json", _json)
    return calls


def test_search_match_and_tags(monkeypatch, provider):
    fake_json(monkeypatch, provider, {"/recording?": {"recordings": [RECORDING]}, "/release/": RELEASE})
    found = provider.lookup(Query(title="Faded", artist="Alan Walker", album="Faded", duration=212.0), {"tags", "cover"})
    assert found.tags["ISRC"] == ["NOG841549010"]
    assert found.tags["DATE"] == ["2015-12-04"]
    assert found.tags["BARCODE"] == ["886446321981"]
    assert found.tags["ORGANIZATION"] == ["Kreatell Music"]
    assert found.tags["RELEASETYPE"] == ["Single"]
    assert found.tags["TRACKTOTAL"] == ["4"]
    assert found.tags["GENRE"] == ["Electronic", "Dance"]
    assert found.cover_url == "https://coverartarchive.org/release/rel-1/front-500"


def test_lyrics_come_from_the_builtin_client(monkeypatch, provider):
    fake_json(monkeypatch, provider, {"/recording?": {"recordings": [RECORDING]}, "/release/": RELEASE})

    def fake_lookup(self, query, want):
        from muz.providers.base import Found

        assert "lyrics" in want
        return Found(lyrics="[00:01.00]hello", source="deezer")

    monkeypatch.setattr(BuiltinProvider, "lookup", fake_lookup)
    found = provider.lookup(Query(title="Faded", artist="Alan Walker"), {"lyrics"})
    assert found.lyrics == "[00:01.00]hello"


def test_empty_search_falls_back_to_builtin(monkeypatch, provider):
    fake_json(monkeypatch, provider, {})

    def fake_lookup(self, query, want):
        from muz.providers.base import Found

        return Found(tags={"GENRE": ["Pop"]}, cover_url="https://x/y.jpg", source="deezer")

    monkeypatch.setattr(BuiltinProvider, "lookup", fake_lookup)
    found = provider.lookup(Query(title="Unknown thing", artist="Nobody"), {"tags", "cover"})
    assert found.tags == {"GENRE": ["Pop"]}
    assert found.cover_url == "https://x/y.jpg"
    assert found.source == "musicbrainz + deezer"


def test_isrc_search_matches_the_exact_recording(monkeypatch, provider):
    calls = fake_json(monkeypatch, provider, {"/recording?": {"recordings": [RECORDING]}, "/release/": RELEASE})
    provider.lookup(Query(title="Faded", artist="Alan Walker", isrc="NOG841549010"), {"tags"})
    assert "isrc" in str(calls[0][1].get("query", ""))


def test_acoustid_identifies_by_fingerprint(monkeypatch, provider, tmp_path):
    provider.acoustid_key = "key"
    provider._acoustid_off = False
    audio = tmp_path / "a.flac"
    audio.write_bytes(b"x")
    monkeypatch.setattr(provider, "_fingerprint", lambda path: (212, "AQADt"))
    monkeypatch.setattr(
        MusicBrainzProvider,
        "_json",
        lambda self, url, params=None, timeout=20: (
            {"status": "ok", "results": [{"score": 0.98, "recordings": [{"id": "rec-1"}]}]}
            if "acoustid" in url
            else RECORDING
        ),
    )
    candidate = provider._match(Query(title="", artist="", path=str(audio)))
    assert candidate is not None
    assert candidate.recording["id"] == "rec-1"
    # Nothing to check the title against, so it is not a fact - genres refuse it.
    assert candidate.confidence == "fingerprint"


def test_acoustid_is_skipped_without_key(provider, monkeypatch):
    monkeypatch.setattr(provider, "_fingerprint", lambda path: (212, "AQADt"))
    monkeypatch.setattr(provider, "_json", lambda *a, **k: pytest.fail("no request expected"))
    assert provider._acoustid_recordings(Query(title="t", artist="a", path="/music/a.flac")) == []


def test_tags_prefer_the_matching_release(provider):
    recording = dict(RECORDING, releases=[
        {"id": "other", "title": "Something Else", "date": "2001"},
        {"id": "rel-1", "title": "Faded", "date": "2015-12-04"},
    ])
    release = provider._release(recording, Query(title="Faded", artist="A", album="Faded"))
    assert release["id"] == "rel-1"


def test_tags_from_candidate_build_what_is_known(provider):
    tags = provider._tags(Candidate(recording=RECORDING, release=RECORDING["releases"][0]), {})
    assert tags["ISRC"] == ["NOG841549010"]
    assert tags["DATE"] == ["2015-12-04"]


def test_multi_disc_release_gets_disctotal(provider):
    release = dict(RELEASE, media=[{"track-count": 10}, {"track-count": 12}])
    tags = provider._tags(Candidate(recording=RECORDING, release=release), release)
    assert tags["DISCTOTAL"] == ["2"]


def test_bad_acoustid_key_warns_once_and_falls_back(monkeypatch, provider, tmp_path):
    provider.acoustid_key = "wrong"
    provider._acoustid_off = False
    audio = tmp_path / "a.flac"
    audio.write_bytes(b"x")
    monkeypatch.setattr(provider, "_fingerprint", lambda path: (212, "AQADt"))
    monkeypatch.setattr(
        MusicBrainzProvider,
        "_json",
        lambda self, url, params=None, timeout=20, attempts=3: (
            {"status": "error", "error": {"code": 4, "message": "invalid API key"}}
            if "acoustid" in url
            else {"recordings": [RECORDING]}
        ),
    )
    assert provider._acoustid_recordings(Query(title="", artist="", path=str(audio))) == []
    assert provider.warnings and "invalid API key" in provider.warnings[0]
    # The key is switched off, so the next file does not ask again.
    assert provider._acoustid_recordings(Query(title="", artist="", path=str(audio))) == []
    assert len(provider.warnings) == 1


def test_http_400_json_body_is_returned_not_swallowed(provider, monkeypatch):
    import io
    import json as jsonmod
    import urllib.error

    body = jsonmod.dumps({"status": "error", "error": {"code": 4, "message": "invalid API key"}}).encode()

    def boom(request, timeout=20):
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, io.BytesIO(body))

    monkeypatch.setattr("urllib.request.urlopen", boom)
    data = provider._json("https://api.acoustid.org/v2/lookup", {"client": "x"}, attempts=1)
    assert data and data["error"]["message"] == "invalid API key"
