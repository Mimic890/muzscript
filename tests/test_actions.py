from pathlib import Path

from muz import plan as planmod
from muz import tags as tagmod
from muz.actions import Context, artists, clean, convert, dupes, embed, genres, rename
from muz.actions.clean import strip_lrc_headers
from muz.config import load_rules
from muz.history import list_sessions
from muz.library import Library
from muz.scanner import scan
from tests.conftest import PNG, needs_ffmpeg, needs_fpcalc

pytestmark = needs_ffmpeg


def ctx_for(root: Path) -> Context:
    lib = Library.open(root)
    rules, _ = load_rules(lib.rules_file)
    return Context(lib, rules, scan(lib))


def accept_all(proposals):
    ops = []
    for p in proposals:
        ops.extend(p.build(p.suggested))
    return ops


def test_artists_split_and_undo(make_track):
    a = make_track("X/Al/01.flac", TITLE="t1", ARTIST="X feat. Y", ALBUMARTIST="X")
    b = make_track("X/Al/02.mp3", TITLE="t2", ARTIST="X feat. Y", ALBUMARTIST="X")
    make_track("X/Al/03.mp3", TITLE="t3", ARTIST="Simon & Garfunkel", ALBUMARTIST="X")
    ctx = ctx_for(make_track.root)
    proposals = artists.plan(ctx)
    assert len(proposals) == 1  # same problem in two files -> one question
    assert proposals[0].suggested == ["X", "Y"]
    result = planmod.apply(ctx.lib, accept_all(proposals), "split-artists")
    assert not result.errors and result.applied == 2
    for path in (a, b):
        tags = tagmod.read(path)[1]
        assert tags["ARTISTS"] == ["X", "Y"]
        assert tags["ARTIST"] == ["X feat. Y"]  # display value is kept
    assert result.session.path.name.startswith("001_") and result.session.path.name.endswith("_split-artists_2-changes")

    undo = planmod.undo(ctx.lib, result.session)
    assert not undo.errors
    assert "ARTISTS" not in tagmod.read(a)[1]
    assert [s.action for s in list_sessions(ctx.lib)] == ["split-artists", "undo-001"]


def test_existing_artists_left_alone(make_track):
    make_track("a.flac", TITLE="t", ARTIST="X, Y", ARTISTS=["X", "Y"])
    assert artists.plan(ctx_for(make_track.root)) == []


def test_genres(make_track):
    p = make_track("a.flac", TITLE="t", GENRE="Rock, hip hop")
    proposals = genres.plan(ctx_for(make_track.root))
    assert proposals[0].suggested == ["Rock", "Hip-Hop"]
    planmod.apply(Library.open(make_track.root), accept_all(proposals), "g")
    assert tagmod.read(p)[1]["GENRE"] == ["Rock", "Hip-Hop"]


def test_genres_split_bare_slash_and_semicolon(make_track):
    # Downloaders write both forms; neither is one genre.
    make_track("X/a.flac", TITLE="t1", GENRE=["Rap/Hip Hop"])
    make_track("X/b.flac", TITLE="t2", GENRE=["Techno; House"])
    make_track("X/c.flac", TITLE="t3", GENRE=["Films/Games"])
    proposed = {tuple(p.suggested) for p in genres.plan(ctx_for(make_track.root))}
    assert ("Rap", "Hip-Hop") in proposed
    assert ("Techno", "House") in proposed
    assert ("Soundtrack",) in proposed


def test_genres_translate_and_drop_junk(make_track):
    make_track("X/a.flac", TITLE="t1", GENRE=["Поп, Альтернативная музыка"])
    make_track("X/b.flac", TITLE="t2", GENRE=["Billboard Hot 100"])
    make_track("X/c.flac", TITLE="t3", GENRE=["Hip-Hop/Rap"])
    proposed = {tuple(p.suggested) for p in genres.plan(ctx_for(make_track.root))}
    assert ("Pop", "Alternative") in proposed
    assert () in proposed  # chart name is not a genre
    assert ("Hip-Hop", "Rap") in proposed


def test_clean_rewrites_id3v23_as_v24(make_track):
    from mutagen.id3 import ID3

    p = make_track("X/a.mp3", TITLE="t", ARTIST="A")
    ID3(p).save(p, v2_version=3)  # v2.3 cannot hold multi-valued ARTISTS
    assert tagmod.read(p)[0].id3_version == 3
    ctx = ctx_for(make_track.root)
    proposals = clean.plan(ctx)
    assert any("ID3v2.3" in prop.title for prop in proposals)
    result = planmod.apply(ctx.lib, accept_all(proposals), "clean")
    assert not result.errors
    assert tagmod.read(p)[0].id3_version == 4
    assert tagmod.read(p)[1]["TITLE"] == ["t"]


def test_clean(make_track):
    p = make_track(
        "a.mp3",
        TITLE="  Song  ",
        DESCRIPTION="https://github.com/x/SpotiFLAC",
        LYRICS="[ar:Someone]\n[ti:Song]\n[offset:+100]\n[00:01.00]hello",
    )
    ctx = ctx_for(make_track.root)
    result = planmod.apply(ctx.lib, accept_all(clean.plan(ctx)), "clean")
    assert not result.errors
    tags = tagmod.read(p)[1]
    assert "DESCRIPTION" not in tags
    assert tags["TITLE"] == ["Song"]
    assert tags["LYRICS"] == ["[offset:+100]\n[00:01.00]hello"]


def test_strip_lrc_headers():
    assert strip_lrc_headers("[ar:a]\n\n[by:b]\n[00:00.10]x\n[ar:not header]") == "[00:00.10]x\n[ar:not header]"


def test_embed_cover_and_lyrics(make_track):
    p = make_track("A/B/01 - x.flac", TITLE="x")
    (p.parent / "cover.png").write_bytes(PNG)
    p.with_suffix(".lrc").write_text("[ti:x]\n[00:01.00]la", encoding="utf-8")
    ctx = ctx_for(make_track.root)
    result = planmod.apply(ctx.lib, accept_all(embed.plan(ctx)), "embed")
    assert not result.errors
    info, tags, has_cover = tagmod.read(p)
    assert has_cover and tags["LYRICS"] == ["[00:01.00]la"]
    planmod.undo(ctx.lib, result.session)
    assert not tagmod.read(p)[2]


def test_rename_moves_folder_with_cover_and_lrc(make_track):
    p = make_track("incoming/stuff/track.flac", TITLE="Song/Name", ALBUMARTIST="Band", ALBUM="LP", TRACKNUMBER="3")
    (p.parent / "cover.jpg").write_bytes(b"\xff\xd8\xff")
    p.with_suffix(".lrc").write_text("x")
    ctx = ctx_for(make_track.root)
    proposals = rename.plan(ctx)
    result = planmod.apply(ctx.lib, accept_all(proposals), "rename")
    assert not result.errors
    root = make_track.root
    assert (root / "Band/LP/03 - Song_Name.flac").is_file()
    assert (root / "Band/LP/03 - Song_Name.lrc").is_file()
    assert (root / "Band/LP/cover.jpg").is_file()
    assert not (root / "incoming").exists()  # emptied folders are removed
    planmod.undo(ctx.lib, result.session)
    assert p.is_file() and (p.parent / "cover.jpg").is_file()


def test_rename_skips_missing_albumartist_and_multidisc(make_track):
    make_track("a.flac", TITLE="t", ALBUM="LP")
    make_track("b.flac", TITLE="t2", ALBUMARTIST="Band", ALBUM="LP", TRACKNUMBER="1", DISCNUMBER="2", DISCTOTAL="2")
    ctx = ctx_for(make_track.root)
    ops = accept_all(rename.plan(ctx))
    assert [(o.src, o.dst) for o in ops] == [("b.flac", "Band/LP/2-01 - t2.flac")]


def test_rename_component_rules():
    assert rename.clean_component("...hidden") == "hidden"
    long = "я" * 200  # 400 bytes
    assert len(rename.clean_component(long, ".flac").encode()) <= 255


def test_dupes_exact_tags_and_trash(make_track):
    make_track("A/L/01.flac", seed=440, TITLE="Song", ARTIST="A")
    make_track("A/L2/01.flac", seed=440, TITLE="Other title", ARTIST="Z", cover=PNG)  # same audio
    make_track("A/L3/01.mp3", seed=440, TITLE="Song (Remastered 2011)", ARTIST="A feat. B")  # same by tags
    make_track("A/L4/01.mp3", seed=880, seconds=40, TITLE="Song", ARTIST="A")  # different length
    ctx = ctx_for(make_track.root)
    groups = dupes.find(ctx)
    assert len(groups) == 1
    group = groups[0]
    assert {t.rel for t in group.tracks} == {"A/L/01.flac", "A/L2/01.flac", "A/L3/01.mp3"}
    assert {"exact", "tags"} <= group.reasons
    best = group.tracks[dupes.best_index(group)]
    assert best.rel == "A/L2/01.flac"  # lossless and has a cover
    ops = dupes.review(groups, auto=True)
    result = planmod.apply(ctx.lib, ops, "remove-duplicates")
    assert not result.errors
    trash = list((make_track.root / ".muztrash").rglob("*.*"))
    assert len(trash) == 2
    planmod.undo(ctx.lib, result.session)
    assert (make_track.root / "A/L/01.flac").is_file()


@needs_fpcalc
def test_dupes_acoustic_split(make_track):
    make_track("a.flac", seed=440, TITLE="Song", ARTIST="A")
    make_track("b.mp3", seed=440, TITLE="Song", ARTIST="A")
    make_track("c.mp3", seed=3000, TITLE="Song", ARTIST="A")  # same tags, other sound
    groups = dupes.find(ctx_for(make_track.root), acoustic=True)
    assert [sorted(t.rel for t in g.tracks) for g in groups] == [["a.flac", "b.mp3"]]


def test_acoustic_never_merges_unreadable(make_track, monkeypatch):
    make_track("a.flac", seed=440, TITLE="Song", ARTIST="A")
    make_track("b.mp3", seed=440, TITLE="Song", ARTIST="A")
    ctx = ctx_for(make_track.root)
    tracks = ctx.scan.tracks
    # b.mp3 cannot be fingerprinted (unsupported codec, broken file...): it must
    # stay out of the group instead of being paired with a.flac.
    monkeypatch.setattr(dupes, "fingerprint", lambda t: None if t.rel.endswith(".mp3") else [0x1234] * 100)
    assert dupes.split_acoustic(tracks) == []


def test_undo_restores_alias_layout_flac(make_track):
    p = make_track("a.flac", TITLE="t", LYRICS="one\ntwo", UNSYNCEDLYRICS="one\ntwo", TOTALTRACKS="12")
    writer = tagmod.TagWriter(p)
    assert writer.physical("LYRICS") == {"lyrics": ["one\ntwo"], "unsyncedlyrics": ["one\ntwo"]}
    before = {field: writer.physical(field) for field in ("LYRICS", "TRACKTOTAL")}

    ctx = ctx_for(make_track.root)
    ops = [
        planmod.TagEdit("a.flac", "LYRICS", ["one\ntwo", "one\ntwo"], ["one two"], "clean"),
        planmod.TagEdit("a.flac", "TRACKTOTAL", ["12"], ["13"], "clean"),
    ]
    result = planmod.apply(ctx.lib, ops, "clean")
    assert not result.errors
    assert result.session is not None

    undo = planmod.undo(ctx.lib, result.session)
    assert not undo.errors
    writer = tagmod.TagWriter(p)
    for field, layout in before.items():
        assert writer.physical(field) == layout


def test_undo_restores_languages_mp3(make_track):
    from mutagen.id3 import USLT
    from mutagen.mp3 import MP3

    p = make_track("a.mp3", TITLE="t")
    audio = MP3(p)
    audio.tags.add(USLT(encoding=3, lang="rus", desc="", text="текст"))
    audio.tags.add(USLT(encoding=3, lang="eng", desc="", text="text"))
    audio.save()

    ctx = ctx_for(make_track.root)
    writer = tagmod.TagWriter(p)
    layout = writer.physical("LYRICS")
    assert sorted(layout) == ["USLT:eng:", "USLT:rus:"]

    result = planmod.apply(ctx.lib, [planmod.TagEdit("a.mp3", "LYRICS", ["текст", "text"], ["текст"], "clean")], "clean")
    assert not result.errors
    assert result.session is not None
    planmod.undo(ctx.lib, result.session)
    assert tagmod.TagWriter(p).physical("LYRICS") == layout


def test_clean_lyrics_headers_and_repeated_copies():
    """The downloader's header block and 2-3 copies of the same text collapse to one."""
    from muz.actions.clean import clean_lyrics_values

    one = "[ar:A]\n[ti:T]\n[00:01.00]rise\n[00:05.00]fall"
    two = "[ar:A]\n[ti:T]\n[00:01.00]rise\n[00:05.00]fall\n[00:09.00]end"
    assert clean_lyrics_values([one, two]) == ["[00:01.00]rise\n[00:05.00]fall\n[00:09.00]end"]
    assert clean_lyrics_values([one]) == ["[00:01.00]rise\n[00:05.00]fall"]
    assert clean_lyrics_values([one, one]) == ["[00:01.00]rise\n[00:05.00]fall"]


def test_clean_lyrics_keeps_a_repeated_chorus():
    from muz.actions.clean import clean_lyrics_values

    chorus = "\n".join(["[00:01.00]la", "[00:02.00]la", "[00:03.00]la", "[00:04.00]la"])
    plain = "la\nla\nla\nla"
    assert clean_lyrics_values([chorus]) == [chorus]  # no header blocks, nothing to merge
    assert clean_lyrics_values([plain]) == [plain]


def test_clean_lyrics_prefers_timed_over_longer_plain():
    from muz.actions.clean import clean_lyrics_values

    timed = "[00:01.00]one\n[00:05.00]two"
    plain = "one\ntwo\nthree\nfour\nfive\nsix"
    assert clean_lyrics_values([plain, timed]) == [timed]


def test_clean_action_proposes_lyrics_cleanup(make_track):
    p = make_track("a.flac", TITLE="t", LYRICS="[ar:Someone]\n[ti:Song]\n[by:x]\n[00:01.00]hello")
    ctx = ctx_for(make_track.root)
    proposals = [pr for pr in clean.plan(ctx) if "Lyrics" in pr.title]
    assert len(proposals) == 1
    result = planmod.apply(ctx.lib, accept_all(proposals), "clean")
    assert not result.errors
    assert tagmod.read(p)[1]["LYRICS"] == ["[00:01.00]hello"]


def test_artists_drops_placeholder_names(make_track):
    make_track("a.flac", TITLE="t", ARTIST="A, null, B", ALBUMARTIST="A")
    proposals = artists.plan(ctx_for(make_track.root))
    assert proposals[0].suggested == ["A", "B"]


def test_undo_removes_new_txxx_field_mp3(make_track):
    """ARTISTS on MP3 lives in a TXXX frame; undo must delete a frame it created."""
    p = make_track("a.mp3", TITLE="t", ARTIST="X, Y")
    ctx = ctx_for(make_track.root)
    result = planmod.apply(ctx.lib, accept_all(artists.plan(ctx)), "split-artists")
    assert not result.errors
    assert tagmod.TagWriter(p).physical("ARTISTS") == {"TXXX:ARTISTS": ["X", "Y"]}
    assert result.session is not None
    planmod.undo(ctx.lib, result.session)
    assert tagmod.TagWriter(p).physical("ARTISTS") == {}


def test_convert_flac_to_mp3_keeps_tags_and_all_lyrics(make_track):
    src = make_track(
        "A/B/01.flac",
        TITLE="Bailando",
        ARTIST="Paradisio",
        ARTISTS=["Paradisio", "Guest"],
        ALBUM="Tarpeia",
        TRACKNUMBER="1",
        GENRE=["Eurodance", "Pop"],
        LYRICS=["[00:01.00]one", "[00:05.00]two"],
        cover=PNG,
    )
    ctx = ctx_for(make_track.root)
    result = planmod.apply(ctx.lib, accept_all(convert.plan(ctx, "mp3")), "convert-mp3", converter=convert.make_converter(ctx.rules))
    assert not result.errors

    dst = src.with_suffix(".mp3")
    info, tags, cover = tagmod.read(dst)
    assert cover and info.bitrate > 0
    assert tags["ARTISTS"] == ["Paradisio", "Guest"]
    assert tags["GENRE"] == ["Eurodance", "Pop"]
    # ID3 holds one lyric text per frame, so the values are joined, not dropped.
    assert tags["LYRICS"] == ["[00:01.00]one\n[00:05.00]two"]
    assert not src.exists()  # the original is in .muztrash


def test_convert_refuses_to_wrap_lossy_audio_in_flac(make_track):
    """MP3 -> FLAC would only make the file bigger, so the plan stays empty."""
    make_track("A/B/01.mp3", TITLE="t", ARTIST="a")
    ctx = ctx_for(make_track.root)
    assert convert.plan(ctx, "flac") == []


def test_convert_ignores_formats_muz_does_not_handle(make_track):
    """m4a and ogg are not muz's business: they are counted, never converted."""
    make_track("a.ogg")
    make_track("b.m4a", kind=".alac.m4a")
    make_track("c.mp3")
    assert convert.plan(ctx_for(make_track.root), "mp3") == []


def test_convert_turns_every_flac_into_mp3(make_track):
    make_track("A/L/01.flac", TITLE="t", ARTIST="a", seconds=6)
    make_track("A/L/02.flac", TITLE="u", ARTIST="a", seconds=6)
    ops = accept_all(convert.plan(ctx_for(make_track.root), "mp3"))
    assert sorted(o.rel for o in ops) == ["A/L/01.flac", "A/L/02.flac"]
    assert {o.fmt for o in ops} == {"mp3"}


def test_interactive_review(make_track, monkeypatch):
    from muz.ui import review as reviewmod

    make_track("a.flac", TITLE="t", ARTIST="A feat. B")
    make_track("b.flac", TITLE="t", ARTIST="C & D")
    make_track("c.flac", TITLE="t", ARTIST="E x F")
    proposals = artists.plan(ctx_for(make_track.root))
    answers = iter(["e", "A | B | Z", "s", "y"])
    monkeypatch.setattr(reviewmod, "ask", lambda prompt: next(answers))
    ops = reviewmod.review(proposals)
    assert [(o.rel, o.new) for o in ops] == [
        (proposals[0].files[0], ["A", "B", "Z"]),
        (proposals[2].files[0], proposals[2].suggested),
    ]


def test_interactive_dupes_choice(make_track, monkeypatch):
    make_track("a.flac", TITLE="Song", ARTIST="A")
    make_track("b.mp3", TITLE="Song", ARTIST="A")
    groups = dupes.find(ctx_for(make_track.root))
    answers = iter(["9", "2"])  # 9 is out of range and asked again
    monkeypatch.setattr(dupes, "ask", lambda prompt: next(answers))
    ops = dupes.review(groups, auto=False)
    kept = groups[0].tracks[1].rel
    assert [o.rel for o in ops] == [t.rel for t in groups[0].tracks if t.rel != kept]


def test_fetch_fills_only_missing(make_track, monkeypatch):
    from muz.actions import fetch
    from muz.providers.base import Found

    p = make_track("a.flac", TITLE="Song", ARTIST="A feat. B", GENRE="Rock")

    class Fake:
        name = "fake"

        def lookup(self, query, want):
            assert query.artist == "A" and query.title == "Song"
            return Found(tags={"GENRE": ["Pop"], "DATE": ["2020-01-01"]}, lyrics="[00:01.00]hi", source="fake")

    ctx = ctx_for(make_track.root)
    proposals = fetch.plan(ctx, Fake(), {"tags", "lyrics"})
    result = planmod.apply(ctx.lib, accept_all(proposals), "fetch")
    assert not result.errors
    tags = tagmod.read(p)[1]
    assert tags["GENRE"] == ["Rock"]  # not overwritten
    assert tags["DATE"] == ["2020-01-01"] and tags["LYRICS"] == ["[00:01.00]hi"]


def test_fetch_genres_trusts_only_confident_matches(make_track):
    from muz.actions import fetch
    from muz.providers.base import Found

    sure = make_track("X/sure.flac", TITLE="One", ARTIST="A")
    unsure = make_track("X/unsure.flac", TITLE="Two", ARTIST="B")

    class Fake:
        name = "fake"

        def lookup(self, query, want):
            assert want == {"genres"}
            if query.title == "One":
                return Found(tags={"GENRE": ["Rock"]}, source="fake", confidence="title+duration", matched="A - One")
            # Same title, different length: a re-release or a remix, not a fact.
            return Found(tags={"GENRE": ["Pop"]}, source="fake", confidence="title", matched="B - Two")

    ctx = ctx_for(make_track.root)
    report: dict = {}
    proposals = fetch.plan(ctx, Fake(), {"genres"}, report=report)
    result = planmod.apply(ctx.lib, accept_all(proposals), "fetch-genres")
    assert not result.errors
    assert tagmod.read(sure)[1]["GENRE"] == ["Rock"]
    assert "GENRE" not in tagmod.read(unsure)[1]
    assert [rel for rel, *_ in report["filled"]] == ["X/sure.flac"]
    assert [rel for rel, *_ in report["skipped"]] == ["X/unsure.flac"]


def test_fetch_report_markdown(tmp_path):
    from muz.actions import fetch

    out = tmp_path / "r" / "report.md"
    fetch.write_report(
        out,
        {"filled": [("X/a.flac", ["Rock"], "title+duration", "A - One (200s)")],
         "skipped": [("X/b.flac", "not found", "", "")]},
        {"genres"},
    )
    text = out.read_text(encoding="utf-8")
    assert "Filled: 1" in text and "Left alone: 1" in text
    assert "X/a.flac" in text and "not found" in text