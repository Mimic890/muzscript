"""--genres: split "Rock, Pop" / "Rap/Hip Hop" into separate GENRE values.

Three steps per track: split one value into several, map each part to its
canonical name (aliases also translate, "Поп" -> "Pop"), drop junk (chart names,
binary garbage from a broken downloader).
"""

from __future__ import annotations

import re
from collections import defaultdict

from muz.actions import Context
from muz.actions.split import normalize_list
from muz.plan import TagEdit
from muz.ui.review import Proposal

# Control characters mean the value is not a genre but part of some binary blob
# a downloader stuffed into the frame.
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def clean_genres(values: list[str], separators: list[str], aliases: dict, junk: list[str]) -> list[str]:
    split = normalize_list(values, separators, (), aliases)
    low_junk = {j.casefold() for j in junk if j}
    return [v for v in split if not CONTROL_RE.search(v) and v.casefold() not in low_junk]


def plan(ctx: Context) -> list[Proposal]:
    r = ctx.rules
    groups: dict[tuple, list] = defaultdict(list)
    for t in ctx.writable():
        current = t.tags.get("GENRE", [])
        if not current:
            continue
        new = clean_genres(current, r.genre_separators, r.genre_aliases, r.genre_junk)
        if new != current:
            groups[(tuple(current), tuple(new))].append(t)

    proposals = []
    for (current, new), tracks in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        files = [t.rel for t in tracks]

        def build(values, files=files, current=current):
            return [TagEdit(rel, "GENRE", list(current), list(values), "genres") for rel in files]

        proposals.append(
            Proposal(title="GENRE", current=[("GENRE", " | ".join(current))], suggested=list(new), files=files, build=build)
        )
    return proposals
