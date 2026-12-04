"""Scanning must admit what it could not look at, and say why."""

from __future__ import annotations

import os

from muz import stats as statmod
from muz.actions import Context
from muz.config import load_rules
from muz.library import Library
from muz.reports import report_missing
from muz.scanner import scan, walk
from tests.conftest import needs_ffmpeg

pytestmark = needs_ffmpeg


def _ctx(root) -> Context:
    lib = Library.open(root)
    rules, _ = load_rules(lib.rules_file)
    return Context(lib, rules, scan(lib, use_cache=False))


def test_walk_records_a_folder_it_cannot_open(make_track, monkeypatch):
    make_track("A/B/01.flac", TITLE="t")
    real_walk = os.walk

    def fake_walk(root, onerror=None, **kwargs):
        assert onerror is not None
        onerror(OSError(13, "Permission denied", os.path.join(root, "Locked")))
        return real_walk(root, **kwargs)

    monkeypatch.setattr("muz.scanner.os.walk", fake_walk)
    _, result = walk(Library.open(make_track.root))
    assert result.unreadable_dirs == [("Locked", "Permission denied")]
    assert statmod.compute(result).issues["unreadable_dirs"] == 1


def test_report_missing_shows_why_a_file_could_not_be_read(make_track, capsys):
    good = make_track("A/B/01.flac", TITLE="t", ARTIST="a", ALBUMARTIST="a", ALBUM="b")
    bad = make_track.root / "A/B/02.flac"
    bad.write_bytes(b"not audio at all")

    ctx = _ctx(make_track.root)
    assert any(t.rel.endswith("02.flac") and t.error for t in ctx.scan.tracks)
    report_missing(ctx, limit=10)
    out = capsys.readouterr().out
    assert "02.flac" in out
    assert "valid flac" in out.lower(), out  # the mutagen message, not just the path
    assert good.exists()
