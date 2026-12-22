# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a task's row says it did, naming its files and folders to whoever is reading.

A task's payload keeps the line as words and ids (`kept`), never a name: payloads travel in backups.
Each name is looked up as the row is read. A file the reader may not be shown is said as a count,
and one deleted since goes by the name its History line kept, with nowhere to go.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sift.kernel.access.history_events import subjects_present
from sift.kernel.access.repository import Repository
from sift.kernel.access.sentences_failed import FAILED
from sift.kernel.access.sentences_ledger import Group
from sift.kernel.access.sentences_pieces import Line, Piece, said, thing
from sift.kernel.access.sentences_things import heading
from sift.kernel.access.viewer import Viewer
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Database, in_clause

#: The payload's key for all of this.
SAID: Final = "said"

#: The most things "Show which" keeps for one row.
MOST_KEPT: Final = 100

#: What a file deleted from Sift was called, off the line that recorded its delete.
_NAMED_WHEN_DELETED = (
    "SELECT s.subject_id AS id, s.name AS name FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id AND d.verb = 'deleted'"
    " WHERE s.kind = 'asset' AND s.name IS NOT NULL AND s.subject_id IN (?*)"
)


@dataclass(frozen=True, slots=True)
class Kept:
    """A file or a folder in a task's line; `otherwise` is said where it may not be named."""

    kind: str
    id: str
    otherwise: str


#: One run of a task's line: words, or a thing.
Run = str | Kept


def plain(line: Sequence[Run]) -> str:
    """The line with nothing named, as the row's own columns keep it."""
    return "".join(one if isinstance(one, str) else one.otherwise for one in line)


def kept(
    *,
    title: Sequence[Run] = (),
    note: Sequence[Run] = (),
    error: Sequence[Run] = (),
    which: tuple[str, Sequence[str]] = ("asset", ()),
    total: int = 0,
) -> dict[str, Any]:
    """What a task adds to its payload: each line that names something, and the kind and ids of
    what "Show which" opens to, of `total` in all. Nothing where there is none of it."""
    lines = {
        part: [one if isinstance(one, str) else [one.kind, one.id, one.otherwise] for one in line]
        for part, line in (("title", title), ("note", note), ("error", error))
        if any(isinstance(one, Kept) for one in line)
    }
    kind, ids = which
    if ids:
        listed = {"kind": kind, "ids": list(ids[:MOST_KEPT]), "total": max(total, len(ids))}
        return {SAID: {**lines, "which": listed}}
    return {SAID: lines} if lines else {}


@dataclass(frozen=True, slots=True)
class RowLines:
    """One row's lines for one reader; an empty one is said by the row's own columns."""

    title: Line = ()
    note: Line = ()
    error: Line = ()
    which: tuple[Group, ...] = ()


async def lines_for(
    database: Database | None,
    access: Repository | None,
    viewer: Viewer,
    payloads: Mapping[str, Mapping[str, Any] | None],
) -> dict[str, RowLines]:
    """The lines of each of these rows that kept any, by row."""
    held = {
        key: one[SAID]
        for key, one in payloads.items()
        if one is not None and isinstance(one.get(SAID), dict)
    }
    if database is None or access is None or not held:
        return {}
    things = [one for each in held.values() for one in _things(each)]
    named = await _named(database, access, viewer, things)
    return {
        key: RowLines(
            title=_line(each.get("title"), named),
            note=_line(each.get("note"), named),
            error=_line(each.get("error"), named),
            which=_which(each, named),
        )
        for key, each in held.items()
    }


def _listed(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _things(each: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Every thing one row names, by kind and id."""
    return [
        (str(one[0]), str(one[1]))
        for part in ("title", "note", "error")
        for one in _listed(each.get(part))
        if isinstance(one, list)
    ] + _among(each)


def _among(each: Mapping[str, Any]) -> list[tuple[str, str]]:
    listed = each.get("which")
    if not isinstance(listed, dict):
        return []
    return [(str(listed.get("kind")), str(one)) for one in _listed(listed.get("ids"))]


async def _named(
    database: Database, access: Repository, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], Piece]:
    """Each of these things this reader may be shown, linked, or by name alone once it is gone."""
    files = sorted({key for kind, key in things if kind == "asset"})
    folders = sorted({key for kind, key in things if kind == "folder"})
    named: dict[tuple[str, str], Piece] = {}
    if files:
        standing = await access.standing_of(viewer, files)
        shown = [one for one, concealed in standing.items() if not concealed or viewer.show_hidden]
        for key, name in (await names_for_assets(database, shown)).items():
            named["asset", key] = thing("asset", key, name)
        if viewer.is_admin:
            there = await subjects_present(database, {"asset": files})
            gone = [one for one in files if ("asset", one) not in there]
            if gone:
                asked, values = in_clause(_NAMED_WHEN_DELETED, gone)
                for row in await database.fetch_all(asked, values):
                    named["asset", str(row["id"])] = Piece(str(row["name"]))
    if folders:
        for key, one in (await access.visible_folders_of(viewer, folders)).items():
            if not one.concealed or viewer.show_hidden:
                named["folder", key] = thing("folder", key, one.name)
    return named


def _line(runs: object, named: Mapping[tuple[str, str], Piece]) -> Line:
    return said(
        *(
            one if isinstance(one, str) else named.get((str(one[0]), str(one[1])), str(one[2]))
            for one in _listed(runs)
        )
    )


def _which(each: Mapping[str, Any], named: Mapping[tuple[str, str], Piece]) -> tuple[Group, ...]:
    """What "Show which" opens to; what this reader may not be shown leaves its count as well."""
    among = _among(each)
    shown = tuple(named[one] for one in among if one in named)
    if not shown:
        return ()
    total = int(each["which"].get("total") or 0) - (len(among) - len(shown))
    words = heading(among[0][0], len(shown), total, newest=False)
    return (Group(kind=FAILED, words=words, things=shown),)
