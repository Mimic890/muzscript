from types import SimpleNamespace

import pytest

from muz.providers import get_provider
from muz.providers.base import Query
from muz.providers.mornye import MornyeProvider, _score

LRC = "[ar:Someone]\n[ti:Song]\n[by:x]\n[00:01.00]one\n[00:03.00]two"


def test_auto_falls_back_to_builtin_without_mornye(monkeypatch):
    monkeypatch.setattr("muz.providers.mornye_available", lambda: False)
    assert get_provider("auto").name != "Mornye"


def test_missing_mornye_is_a_clear_error(monkeypatch):
    monkeypatch.setattr("muz.providers.mornye_available", lambda: False)
    with pytest.raises(RuntimeError, match=r"muz\[mornye\]"):
        get_provider("mornye")


def test_mornye_is_preferred_when_present(monkeypatch):
    monkeypatch.setattr("muz.providers.mornye_available", lambda: True)
    assert get_provider("auto").name == "Mornye"


def test_builtin_is_always_available():
    assert get_provider("builtin").name


def test_score_prefers_same_title_artist_and_length():
    provider = MornyeProvider()
    query = Query(title="Faded", artist="Alan Walker", album="Faded", duration=212.0, isrc="NOG841549010")
    same = {"title": "Faded", "artists": "Alan Walker", "album": "Faded", "duration_ms": 212000, "isrc": "NOG841549010"}
    other = {"title": "Faded (Remix)", "artists": "Someone", "album": "X", "duration_ms": 180000, "isrc": ""}
    assert _score(query, same) > _score(query, other)
    assert provider.name == "Mornye"


def test_tags_from_metadata_object():
    provider = MornyeProvider()
    meta = SimpleNamespace(
        as_flac_tags=lambda: {"TITLE": "T", "ARTIST": "A", "ISRC": "X1", "ITUNESADVISORY": "1", "ORGANIZATION": "Pub"},
        upc="1234",
        album_type="album",
        genre="Electronic",
        cover_url="https://example/cover.jpg",
    )
    tags = provider._tags(meta, {})
    assert tags["ISRC"] == ["X1"]
    assert tags["BARCODE"] == ["1234"]
    assert tags["RELEASETYPE"] == ["album"]
    assert tags["GENRE"] == ["Electronic"]
    assert "ITUNESADVISORY" not in tags
    assert provider._cover(meta, {}) == "https://example/cover.jpg"


def test_tags_without_metadata_use_search_result_only():
    provider = MornyeProvider()
    tags = provider._tags(None, {"isrc": "X1", "cover": "https://example/c.jpg"})
    assert tags == {"ISRC": ["X1"]}
    assert provider._cover(None, {"cover": "https://example/c.jpg"}) == "https://example/c.jpg"
