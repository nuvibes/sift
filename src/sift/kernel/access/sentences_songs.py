# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.access.sentences_downloads import A_FILE
from sift.kernel.access.sentences_ledger import (
    A_THING,
    BROUGHT_OVER,
    Said,
    brought_over,
)
from sift.kernel.access.sentences_pieces import (
    NOT_NAMED,
    Line,
    Part,
    Piece,
    files,
    listed,
    many,
    said,
)
from sift.kernel.text import non_empty_str
from sift.kernel.vocabulary import BOXES_RECORDED, DEPARTURES_KEPT

SONG_FROM_ACOUSTID = " from AcoustID"

SONG_FROM_SAME_MUSIC = ", from the same music as "

SONG_FROM_SWAP = " from a Swap"


def departures_kept(by: str, payload: Mapping[str, object]) -> Line | None:
    kept = payload.get(DEPARTURES_KEPT)
    if not isinstance(kept, int) or isinstance(kept, bool) or kept < 1:
        return None
    return said(
        by,
        f" kept the dates of the {files(kept)} deleted before the update, for Insights",
    )


def boxes_recorded(by: str, payload: Mapping[str, object]) -> Line | None:
    boxed = payload.get(BOXES_RECORDED)
    if not isinstance(boxed, int) or isinstance(boxed, bool) or boxed < 1:
        return None
    return said(by, f" recorded which stash-box added the People, Tags and Sites on {files(boxed)}")


def songs_moved(by: str, payload: Mapping[str, object], count: int | None) -> Line | None:
    credited = payload.get("credited")
    if isinstance(credited, int) and not isinstance(credited, bool) and credited >= 1:
        return said(
            by,
            f" added the artists AcoustID named to {many(credited)}"
            f" {'Song' if credited == 1 else 'Songs'}",
        )
    made = payload.get("songs")
    if not isinstance(made, int) or isinstance(made, bool) or made < 1:
        return None
    on = files(count) if count is not None else "files"
    return said(
        by, f" created {many(made)} {'Song' if made == 1 else 'Songs'} from the Songs named on {on}"
    )


def _named(song: str | None) -> str:
    return f" named the Song {song}" if song else " named a Song"


def _song_line(
    by: str,
    song: str | None,
    file: Part,
    origin: Part,
    source: object = None,
    device: object = None,
) -> Line:
    act = said(by, _named(song), " on ", file if file else A_FILE)
    if source == "swap":
        named = non_empty_str(device)
        return said(act, SONG_FROM_SWAP, f" with device {named}" if named else "")
    if source == "acoustid":
        return said(act, SONG_FROM_ACOUSTID)
    if source == "shared":
        return said(act, SONG_FROM_SAME_MUSIC, origin if origin is not None else "another file")
    if origin is None:
        return said(act, " from the download page")
    return said(act, " from ", origin, "'s page")


def merged_line(
    by: str,
    *,
    others: Sequence[Piece],
    here: Piece | None,
    into: Piece | None,
    brought: Mapping[str, object] | None,
    kind: str | None,
    files_brought: object = None,
) -> Said:
    who = listed([(one,) for one in others]) or said(A_THING.get(kind or "", NOT_NAMED))
    if here is not None and into is None:
        line = said(by, " merged ", who, " into ", here)
        if not brought:
            return Said(line)
        members = brought_over(brought, kind, here.text)
        if not members:
            return Said(said(line, ", and nothing came over"))
        return Said(line, folded=(BROUGHT_OVER, members))
    target: Part = into if into is not None else NOT_NAMED
    return Said(
        said(
            by,
            " merged ",
            here if here is not None else who,
            " into ",
            target,
            _bringing(files_brought),
        )
    )


def _bringing(count: object) -> str | None:
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return None
    return f", bringing {files(count)}"


def as_then(line: Line, name: str, page: Piece) -> Line:
    return said(line, ", when ", page, f" was called {name}")
