"""The menu is built from the same pieces as the flags; check the pieces."""

from __future__ import annotations

from muz import stats as statmod
from muz.cli import main
from muz.library import Library
from muz.scanner import scan
from muz.ui import menu
from tests.conftest import needs_ffmpeg

pytestmark = needs_ffmpeg


def test_header_shows_the_library_at_a_glance(make_track):
    make_track("A/L/01.flac", TITLE="t", ARTIST="a", ALBUMARTIST="A", ALBUM="L")
    make_track("A/L/02.flac", TITLE="u", ARTIST="a", ALBUMARTIST="A", ALBUM="L")
    s = statmod.compute(scan(Library.open(make_track.root)))
    panel = menu.header(s, "/music")
    text = str(panel.renderable)
    assert "2" in text and "/music" in text


def test_menu_table_lists_every_key():
    entries = [menu.Entry("1", "Statistics", "look", lambda: 0), menu.Entry("2", "Clean", "tidy", lambda: 0)]
    table = menu.menu_table(entries)
    assert table.row_count == 2


def test_bare_run_without_a_terminal_prints_statistics(make_track, capsys):
    make_track("A/L/01.flac", TITLE="t", ARTIST="a", ALBUMARTIST="A", ALBUM="L")
    assert main([str(make_track.root)]) == 0
    out = capsys.readouterr().out
    assert "Overview" in out and "Audio formats" in out