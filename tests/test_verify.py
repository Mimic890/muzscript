"""--verify must catch what plays wrong and pass what is fine."""

from __future__ import annotations

from muz import verify
from muz.actions import Context
from muz.config import load_rules
from muz.library import Library
from muz.scanner import scan
from tests.conftest import needs_ffmpeg

pytestmark = needs_ffmpeg

def _ctx(root) -> Context:
    lib = Library.open(root)
    rules, _ = load_rules(lib.rules_file)
    return Context(lib, rules, scan(lib, use_cache=False))

def _kinds(result) -> set[str]:
    return {p.kind for p in result.problems}

def test_sound_files_pass(make_track):
    make_track("A/B/01.flac", TITLE="t", seconds=6)
    make_track("A/B/02.mp3", TITLE="t", seconds=6)
    result = verify.run(_ctx(make_track.root))
    assert result.checked == 2
    assert result.broken == 0, result.problems

def test_a_download_cut_in_the_middle_is_caught(make_track):
    path = make_track("A/B/01.flac", TITLE="t", seconds=12)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) * 3 // 5])

    result = verify.run(_ctx(make_track.root))
    assert "length" in _kinds(result), result.problems
    detail = next(p.detail for p in result.problems if p.kind == "length")
    assert "header says" in detail

def test_a_truncated_mp3_is_caught(make_track):
    path = make_track("A/B/01.mp3", TITLE="t", seconds=12)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])

    result = verify.run(_ctx(make_track.root))
    assert _kinds(result) & {"length", "decode"}, result.problems

def test_a_file_that_is_not_audio_is_caught(make_track):
    (make_track.root / "A/B").mkdir(parents=True, exist_ok=True)
    (make_track.root / "A/B/01.flac").write_bytes(b"nonsense" * 100)

    result = verify.run(_ctx(make_track.root))
    assert "header" in _kinds(result)

def test_flac_checksum_mismatch_is_caught(make_track):
    """A changed byte keeps the file decodable, but not identical to what was encoded."""
    path = make_track("A/B/01.flac", TITLE="t", seconds=8)
    data = bytearray(path.read_bytes())
    middle = len(data) // 2
    data[middle] ^= 0xFF
    path.write_bytes(bytes(data))

    result = verify.run(_ctx(make_track.root))
    assert _kinds(result) & {"checksum", "decode"}, result.problems
