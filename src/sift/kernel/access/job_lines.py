# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a task's row says it did, naming its files, folders and Photo Sets to whoever is reading.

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
from sift.kernel.access.sentences_things import heading, with_its_kind
from sift.kernel.access.viewer import Viewer
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Database, in_clause

#: The payload's key for all of this.
SAID: Final = "said"

#: The kinds whose name alone does not say what it names.
_KIND_SAID = frozenset({"photo_set", "site", "tag"})

#: The most things "Show which" keeps for one row.
MOST_KEPT: Final = 100

#: What a file deleted from Sift was called, off the line that recorded its delete.
_NAMED_WHEN_DELETED = (
    "SELECT s.subject_id AS id, s.name AS name FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id AND d.verb = 'deleted'"
    " WHERE s.kind = 'asset' AND s.name IS NOT NULL AND s.subject_id IN (?*)"
)
_SET_NAMED_WHEN_DELETED = _NAMED_WHEN_DELETED.replace("'asset'", "'photo_set'")


@dataclass(frozen=True, slots=True)
class Kept:
    """A file, a folder, a Photo Set, a person, a Site or a tag in a task's line; `otherwise` is
    said where it may not be named."""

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
            named |= await _when_deleted(database, "asset", _NAMED_WHEN_DELETED, gone)
    if folders:
        for key, one in (await access.visible_folders_of(viewer, folders)).items():
            if not one.concealed or viewer.show_hidden:
                named["folder", key] = thing("folder", key, one.name)
    named |= await _catalog_named(access, viewer, things)
    return named | await _sets_named(database, access, viewer, things)


async def _catalog_named(
    access: Repository, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], Piece]:
    """The people, Sites and tags among these that this reader may be shown."""
    wanted: dict[str, list[str]] = {}
    for kind, key in things:
        wanted.setdefault(kind, []).append(key)
    found: dict[tuple[str, str], str] = {}
    if people := wanted.get("person"):
        for key, person in (await access.visible_people(viewer, people)).items():
            found["person", key] = person.name
    if sites := wanted.get("site"):
        for key, site in (await access.visible_sites(viewer, sites)).items():
            found["site", key] = site.name
    if tags := wanted.get("tag"):
        for key, tag in (await access.visible_tags(viewer, tags)).items():
            found["tag", key] = tag.name
    return {(kind, key): thing(kind, key, name) for (kind, key), name in found.items()}


async def _sets_named(
    database: Database, access: Repository, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], Piece]:
    """The Photo Sets among these, as `_named` names the rest."""
    sets = sorted({key for kind, key in things if kind == "photo_set"})
    if not sets:
        return {}
    shown = await access.photo_set_names(viewer, sets)
    named = {("photo_set", key): thing("photo_set", key, name) for key, name in shown.items()}
    if viewer.is_admin:
        there = await subjects_present(database, {"photo_set": sets})
        gone = [one for one in sets if ("photo_set", one) not in there]
        named |= await _when_deleted(database, "photo_set", _SET_NAMED_WHEN_DELETED, gone)
    return named


async def _when_deleted(
    database: Database, kind: str, statement: str, gone: Sequence[str]
) -> dict[tuple[str, str], Piece]:
    """What each of these was called when it was deleted, with nowhere to go."""
    if not gone:
        return {}
    asked, values = in_clause(statement, gone)
    rows = await database.fetch_all(asked, values)
    return {(kind, str(row["id"])): Piece(str(row["name"])) for row in rows}


def _line(runs: object, named: Mapping[tuple[str, str], Piece]) -> Line:
    return said(
        *(one if isinstance(one, str) else _thing_said(one, named) for one in _listed(runs))
    )


def _thing_said(one: Sequence[Any], named: Mapping[tuple[str, str], Piece]) -> Line:
    """One thing of a line: by its name, a Photo Set's with its kind before it, or as a count."""
    kind = str(one[0])
    piece = named.get((kind, str(one[1])))
    if piece is None:
        return said(str(one[2]))
    return with_its_kind(kind, piece) if kind in _KIND_SAID else said(piece)


def _which(each: Mapping[str, Any], named: Mapping[tuple[str, str], Piece]) -> tuple[Group, ...]:
    """What "Show which" opens to; what this reader may not be shown leaves its count as well."""
    among = _among(each)
    shown = tuple(named[one] for one in among if one in named)
    if not shown:
        return ()
    total = int(each["which"].get("total") or 0) - (len(among) - len(shown))
    words = heading(among[0][0], len(shown), total, newest=False)
    return (Group(kind=FAILED, words=words, things=shown),)
