# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final

from sift.kernel.access.held_places import gone_file_held
from sift.kernel.access.history_actors import _names_of
from sift.kernel.access.history_events import gone_files_told, gone_things_told, subjects_present
from sift.kernel.access.repository import Repository
from sift.kernel.access.sentences_failed import FAILED
from sift.kernel.access.sentences_ledger import Group
from sift.kernel.access.sentences_pieces import USERS_PANE, Line, Piece, said, thing
from sift.kernel.access.sentences_things import heading, with_its_kind
from sift.kernel.access.viewer import Viewer
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Database, in_clause
from sift.kernel.sql_splice import splice

SAID: Final = "said"

_KIND_SAID = frozenset({"collection", "login", "photo_set", "site", "song", "tag"})

MOST_KEPT: Final = 100

_COUNTING = "counting"

_NAMED_WHEN_DELETED = (
    "SELECT s.subject_id AS id, s.name AS name FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id AND d.verb = 'deleted'"
    " WHERE s.kind = 'asset' AND s.name IS NOT NULL AND s.subject_id IN (?*)"
)
_THING_NAMED_WHEN_DELETED = {
    kind: _NAMED_WHEN_DELETED.replace("'asset'", f"'{kind}'")
    for kind in ("photo_set", "person", "site")
}


_FOLDER_NAMED_WHEN_DELETED = (
    "SELECT s.subject_id AS file, d.object_id AS id, d.object_name AS name"
    " FROM workbench_decision_subjects s"
    " JOIN workbench_decisions d ON d.id = s.decision_id AND d.verb = 'deleted'"
    " WHERE s.kind = 'asset' AND d.object_kind = 'folder' AND d.object_name IS NOT NULL"
    " AND s.subject_id IN (?*)"
)
_FILES_AT: Final = 3


@dataclass(frozen=True, slots=True)
class Kept:
    kind: str
    id: str
    otherwise: str
    files: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class Counted:
    count: int
    one: str
    many: str
    held: Mapping[str, int] = field(default_factory=dict)
    ids: Sequence[str] = ()


Run = str | Kept | Counted

Named = Mapping[tuple[str, str], Piece]

_COUNTED = "#"

_NOTHING: Final[Line] = (Piece(""),)


def plain(line: Sequence[Run]) -> str:
    return "".join(map(_plain, line))


def _plain(one: Run) -> str:
    if isinstance(one, str):
        return one
    return one.otherwise if isinstance(one, Kept) else _numbered(one.count, one.one, one.many)


def _numbered(count: int, one: str, many: str) -> str:
    return (one if count == 1 else many).replace("{n}", f"{count:,}")


def _stored(one: Run) -> str | list[Any]:
    if isinstance(one, str):
        return one
    if isinstance(one, Kept):
        return [one.kind, one.id, one.otherwise, *([list(one.files)] if one.files else [])]
    return [_COUNTED, one.count, one.one, one.many, dict(one.held), list(one.ids)]


def kept(
    *,
    title: Sequence[Run] = (),
    note: Sequence[Run] = (),
    error: Sequence[Run] = (),
    which: tuple[str, Sequence[str]] = ("asset", ()),
    total: int = 0,
    counting: str = "",
) -> dict[str, Any]:
    lines: dict[str, Any] = {
        part: [_stored(one) for one in line]
        for part, line in (("title", title), ("note", note), ("error", error))
        if any(not isinstance(one, str) for one in line)
    }
    if counting:
        lines[_COUNTING] = counting
    kind, ids = which
    if ids:
        listed = {"kind": kind, "ids": list(ids[:MOST_KEPT]), "total": max(total, len(ids))}
        return {SAID: {**lines, "which": listed}}
    return {SAID: lines} if lines else {}


@dataclass(frozen=True, slots=True)
class RowLines:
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
    held = {
        key: one[SAID]
        for key, one in payloads.items()
        if one is not None and isinstance(one.get(SAID), dict)
    }
    if database is None or access is None or not held:
        return {}
    things = [one for each in held.values() for one in _things(each)]
    named, held_now = await _named(database, access, viewer, things)
    named = {**await _folders_when_deleted(database, viewer, held.values()), **named}
    shut = None if viewer.show_hidden else viewer.id
    return {key: _row(each, named, held_now, shut) for key, each in held.items()}


def _row(
    each: Mapping[str, Any], named: Named, held_now: frozenset[str], shut: str | None
) -> RowLines:
    title, note, error = (
        _line(each.get(part), named, held_now, shut) for part in ("title", "note", "error")
    )
    return RowLines(
        title=title or said(str(each.get(_COUNTING) or "")),
        note=note or (_NOTHING if each.get("note") else ()),
        error=error or (_NOTHING if each.get("error") else ()),
        which=_which(each, named),
    )


_HELD_AMONG = splice(
    """
SELECT u.id AS id, COUNT(*) AS n
  FROM users u CROSS JOIN json_each(:files) f
 WHERE COALESCE((SELECT v.concealed FROM viewer_assets v
                  WHERE v.user_id = u.id AND v.asset_id = f.value), {{GONE_HELD}}) = 1
 GROUP BY u.id
""",
    GONE_HELD=gone_file_held("f.value").replace(":viewer", "u.id"),
)


async def held_among(database: Database, files: Sequence[str]) -> dict[str, int]:
    if not files:
        return {}
    # nosemgrep: sift-no-string-built-sql
    rows = await database.fetch_all(_HELD_AMONG, {"files": json.dumps(sorted(set(files)))})
    return {str(row["id"]): int(row["n"]) for row in rows}


def _listed(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _things(each: Mapping[str, Any]) -> list[tuple[str, str]]:
    return [
        thing for part in ("title", "note", "error") for thing in _named_in(each.get(part))
    ] + _among(each)


def _named_in(runs: object) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for one in _listed(runs):
        if isinstance(one, list) and one[0] == _COUNTED:
            found += [("asset", str(key)) for key in one[5]]
        elif isinstance(one, list):
            found.append((str(one[0]), str(one[1])))
    return found


def _among(each: Mapping[str, Any]) -> list[tuple[str, str]]:
    listed = each.get("which")
    if not isinstance(listed, dict):
        return []
    return [(str(listed.get("kind")), str(one)) for one in _listed(listed.get("ids"))]


async def _named(
    database: Database, access: Repository, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> tuple[Named, frozenset[str]]:
    files = sorted({key for kind, key in things if kind == "asset"})
    folders = sorted({key for kind, key in things if kind == "folder"})
    named: dict[tuple[str, str], Piece] = {}
    held: frozenset[str] = frozenset()
    if files:
        standing = await access.standing_of(viewer, files)
        shown = [one for one, concealed in standing.items() if not concealed or viewer.show_hidden]
        for key, name in (await names_for_assets(database, shown)).items():
            named["asset", key] = thing("asset", key, name)
        if viewer.is_admin:
            gone = await gone_files_told(database, viewer, files)
            named |= await _when_deleted(database, "asset", _NAMED_WHEN_DELETED, gone)
            held = frozenset(files).difference(shown, gone)
    if folders:
        for key, one in (await access.visible_folders_of(viewer, folders)).items():
            if not one.concealed or viewer.show_hidden:
                named["folder", key] = thing("folder", key, one.name)
    named |= await _catalog_named(access, viewer, things)
    named |= await _sets_named(access, viewer, things)
    named |= await _guests_named(database, viewer, things)
    return named | await _things_when_deleted(database, viewer, things), held


async def _catalog_named(
    access: Repository, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], Piece]:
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
    found.update(await _read_one_by_one(access, viewer, wanted))
    return {(kind, key): thing(kind, key, name) for (kind, key), name in found.items()}


async def _read_one_by_one(
    access: Repository, viewer: Viewer, wanted: dict[str, list[str]]
) -> dict[tuple[str, str], str]:
    found: dict[tuple[str, str], str] = {}
    for key in dict.fromkeys(wanted.get("collection", ())):
        collection = await access.visible_collection(viewer, key)
        if collection is not None and not collection.locked and collection.guest_owner is None:
            found["collection", key] = collection.name
    for key in dict.fromkeys(wanted.get("song", ())):
        song = await access.visible_song(viewer, key)
        if song is not None and not song.locked:
            found["song", key] = song.name
    return found


async def _sets_named(
    access: Repository, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], Piece]:
    sets = sorted({key for kind, key in things if kind == "photo_set"})
    if not sets:
        return {}
    shown = await access.photo_set_names(viewer, sets)
    return {("photo_set", key): thing("photo_set", key, name) for key, name in shown.items()}


async def _guests_named(
    database: Database, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], Piece]:
    guests = [key for kind, key in things if kind == "login"]
    if not guests or not viewer.is_admin:
        return {}
    named = await _names_of(database, guests)
    return {
        ("login", key): thing("login", key, name, href=USERS_PANE["login"])
        for key, name in named.items()
    }


async def _things_when_deleted(
    database: Database, viewer: Viewer, things: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], Piece]:
    if not viewer.is_admin:
        return {}
    named: dict[tuple[str, str], Piece] = {}
    for kind, statement in _THING_NAMED_WHEN_DELETED.items():
        if wanted := sorted({key for one, key in things if one == kind}):
            there = await subjects_present(database, {kind: wanted})
            gone = [one for one in wanted if (kind, one) not in there]
            told = await gone_things_told(database, viewer, kind, gone)
            named |= await _when_deleted(database, kind, statement, told)
    return named


async def _folders_when_deleted(
    database: Database, viewer: Viewer, rows: Iterable[Mapping[str, Any]]
) -> dict[tuple[str, str], Piece]:
    asked: dict[str, str] = {}
    for each in rows if viewer.is_admin else ():
        runs = [one for one in _listed(each.get("title")) if isinstance(one, list)]
        counted = [one for one in runs if one[0] == _COUNTED]
        if not viewer.show_hidden and any(
            int(one[4].get(viewer.id, 0)) >= int(one[1]) for one in counted
        ):
            continue
        for one in runs:
            if one[0] == "folder" and len(one) > _FILES_AT:
                asked |= {str(file): str(one[1]) for file in one[_FILES_AT]}
    if not asked:
        return {}
    statement, values = in_clause(_FOLDER_NAMED_WHEN_DELETED, sorted(asked))
    return {
        ("folder", str(row["id"])): Piece(str(row["name"]).rpartition("/")[2])
        for row in await database.fetch_all(statement, values)
        if asked[str(row["file"])] == str(row["id"])
    }


async def _when_deleted(
    database: Database, kind: str, statement: str, gone: Sequence[str]
) -> dict[tuple[str, str], Piece]:
    if not gone:
        return {}
    asked, values = in_clause(statement, gone)
    rows = await database.fetch_all(asked, values)
    return {(kind, str(row["id"])): Piece(str(row["name"])) for row in rows}


def _line(runs: object, named: Named, held_now: frozenset[str], shut: str | None) -> Line:
    parts: list[str | Line] = []
    for one in _listed(runs):
        if isinstance(one, str):
            parts.append(one)
        elif one[0] == _COUNTED:
            words = _count_said(one, named, held_now, shut)
            parts.append(words if parts and any(parts) else _unspaced(words))
        else:
            parts.append(_thing_said(one, named))
    return said(*parts)


def _count_said(
    one: Sequence[Any], named: Named, held_now: frozenset[str], shut: str | None
) -> Line:
    _, count, single, many, held, ids = one
    if shut is not None:
        count -= int(held.get(shut, 0)) + sum(key in held_now for key in ids)
    if count <= 0:
        return ()
    piece = named.get(("asset", str(ids[0]))) if one[1] == 1 and ids else None
    if piece is not None and "{n} file" in single:
        before, _, after = single.partition("{n} file")
        return said(before, piece, after)
    return said(_numbered(count, single, many))


def _unspaced(line: Line) -> Line:
    return (replace(line[0], text=line[0].text.lstrip()), *line[1:]) if line else line


def _key(one: Sequence[Any]) -> tuple[str, str]:
    return str(one[0]), str(one[1])


def _thing_said(one: Sequence[Any], named: Named) -> Line:
    kind = str(one[0])
    piece = named.get(_key(one))
    if piece is None:
        return said(str(one[2]))
    return with_its_kind(kind, piece) if kind in _KIND_SAID else said(piece)


def _which(each: Mapping[str, Any], named: Named) -> tuple[Group, ...]:
    among = _among(each)
    shown = tuple(named[one] for one in among if one in named)
    if not shown:
        return ()
    total = int(each["which"].get("total") or 0) - (len(among) - len(shown))
    words = heading(among[0][0], len(shown), total, newest=False)
    return (Group(kind=FAILED, words=words, things=shown),)
