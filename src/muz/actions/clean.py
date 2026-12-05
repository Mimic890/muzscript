"""--clean: remove junk values (downloader links etc.), LRC headers and stray whitespace."""

from __future__ import annotations

import re
from collections import defaultdict

from muz.actions import Context
from muz.plan import TagEdit, Touch
from muz.ui.review import Proposal

# [ar:Artist], [ti:Title], [by:someone] ... but not [offset:], which shifts timing.
LRC_HEADER_RE = re.compile(r"^\[(?!offset\s*:)[a-zA-Z#][a-zA-Z0-9_#]*\s*:.*\]$", re.IGNORECASE)
LRC_TIMESTAMP_RE = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")
MULTILINE_FIELDS = {"LYRICS", "COMMENT", "DESCRIPTION"}
# Fields that carry lyrics; reading merges UNSYNCEDLYRICS into LYRICS, so this
# is mostly the one logical field, but clean handles all spellings.
LYRIC_FIELDS = ("LYRICS", "UNSYNCEDLYRICS", "SYNCEDLYRICS")


def strip_lrc_headers(text: str) -> str:
    lines = text.splitlines()
    i = 0
    while i < len(lines) and (not lines[i].strip() or LRC_HEADER_RE.match(lines[i].strip())):
        i += 1
    return "\n".join(lines[i:]).strip()


def split_copies(text: str) -> list[str]:
    """Split a tag that holds the same lyrics two or three times, one per copy.

    Copies are only detected where a header block ([ar:...], [ti:...]) starts
    again after real text: a chorus that repeats verbatim is not a second copy,
    a second header block is.
    """
    lines = text.splitlines()
    starts = [0]
    seen_text = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if LRC_HEADER_RE.match(stripped):
            if seen_text:
                starts.append(i)
                seen_text = False
            continue
        seen_text = True
    if len(starts) == 1:
        return [text]
    parts = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        chunk = "\n".join(lines[start:end]).strip()
        if chunk:
            parts.append(chunk)
    return parts


def _completeness(text: str) -> tuple[int, int]:
    """Timed lyrics beat plain ones; otherwise the longer text wins."""
    return (1 if LRC_TIMESTAMP_RE.search(text) else 0, len(text))


def clean_lyrics_values(values: list[str]) -> list[str]:
    """Strip header blocks and keep the single most complete copy."""
    copies: list[str] = []
    for value in values:
        for part in split_copies(value):
            part = strip_lrc_headers(part).strip()
            if part and part not in copies:
                copies.append(part)
    if len(copies) > 1:
        return [max(copies, key=_completeness)]
    return copies


def remove_junk(values: list[str], junk: list[str]) -> list[str]:
    low = [j.lower() for j in junk if j]
    return [v for v in values if not any(j in v.lower() for j in low)]


def tidy(values: list[str]) -> list[str]:
    out, seen = [], set()
    for v in values:
        v = re.sub(r"\s+", " ", v).strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def plan(ctx: Context) -> list[Proposal]:
    r = ctx.rules
    junk_groups: dict[tuple, list[str]] = defaultdict(list)
    lyrics_edits: list[TagEdit] = []
    tidy_edits: list[TagEdit] = []
    old_id3: list[str] = []

    for t in ctx.writable():
        # ID3v2.3 cannot hold multi-valued ARTISTS, so it is always rewritten as v2.4.
        if t.info.id3_version and t.info.id3_version < 4:
            old_id3.append(t.rel)
        for field in r.junk_fields:
            values = t.tags.get(field, [])
            cleaned = remove_junk(values, r.junk)
            if cleaned != values:
                junk_groups[(field, tuple(values), tuple(cleaned))].append(t.rel)
        if r.strip_lrc_headers:
            for field in LYRIC_FIELDS:
                lyrics = t.tags.get(field, [])
                if not lyrics:
                    continue
                cleaned = clean_lyrics_values(lyrics)
                if cleaned != lyrics:
                    lyrics_edits.append(TagEdit(t.rel, field, lyrics, cleaned, "lyrics"))
        for field, values in t.tags.items():
            if field in MULTILINE_FIELDS or field in r.junk_fields:
                continue
            cleaned = tidy(values)
            if cleaned != values:
                tidy_edits.append(TagEdit(t.rel, field, values, cleaned, "whitespace"))

    proposals = []
    for (field, old, new), files in sorted(junk_groups.items(), key=lambda kv: -len(kv[1])):

        def build(values, files=files, field=field, old=old):
            return [TagEdit(rel, field, list(old), list(values), "junk") for rel in files]

        proposals.append(
            Proposal(title=f"Junk in {field}", current=[(field, " | ".join(old))], suggested=list(new), files=files, build=build)
        )
    if lyrics_edits:
        proposals.append(
            Proposal(
                title="Lyrics: header lines and repeated copies",
                current=[("LYRICS", "[ar:...] [ti:...] [by:...] headers, sometimes 2-3 copies")],
                suggested=["one copy, headers removed"],
                files=[e.rel for e in lyrics_edits],
                build=lambda _values, edits=lyrics_edits: list(edits),
                editable=False,
            )
        )
    if tidy_edits:
        fields = sorted({e.field for e in tidy_edits})
        proposals.append(
            Proposal(
                title="Extra spaces, empty or repeated values",
                current=[("Fields", ", ".join(fields))],
                suggested=["trimmed values, duplicates removed"],
                files=sorted({e.rel for e in tidy_edits}),
                build=lambda _values, edits=tidy_edits: list(edits),
                editable=False,
            )
        )
    if old_id3:
        old_id3 = sorted(old_id3)
        proposals.append(
            Proposal(
                title="MP3 tags: ID3v2.3 → ID3v2.4",
                current=[("ID3", "v2.3, no multi-valued ARTISTS")],
                suggested=["v2.4"],
                files=old_id3,
                build=lambda _values, files=old_id3: [Touch(rel, "id3-upgrade") for rel in files],
                editable=False,
            )
        )
    return proposals

