"""The scan cache must never freeze a failure: permissions get fixed."""

from __future__ import annotations

from muz.library import Library
from muz.scanner import CACHE_VERSION, Cache, scan
from tests.conftest import needs_ffmpeg

pytestmark = needs_ffmpeg


def test_an_error_is_never_cached(make_track):
    path = make_track("A/B/01.flac", TITLE="t")
    lib = Library.open(make_track.root)
    scan(lib, use_cache=True)

    rows = Cache(lib.cache_file).load()
    assert "A/B/01.flac" in rows

    import sqlite3

    db = sqlite3.connect(lib.cache_file)
    with db:
        db.execute(
            "UPDATE tracks SET row = ? WHERE rel = ?",
            ('{"info": {"duration": 0.0, "bitrate": 0, "sample_rate": 0, "channels": 0, "lossless": false}, '
             '"tags": {}, "has_cover": false, "error": "Permission denied"}', "A/B/01.flac"),
        )
    db.close()

    result = scan(lib, use_cache=True)
    assert result.tracks[0].error == ""  # re-read instead of trusting the cached failure
    assert result.tracks[0].tags.get("TITLE") == ["t"]
    assert path.exists()
    assert CACHE_VERSION >= 1
