# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.catalog import (
    Made,
    by_sift,
    link_username_to_asset_on,
    link_username_to_person,
    seed_site_username_on,
    site_home,
)
from sift.kernel.db import Connection, Database, Row
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, Reversal, record_event
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.site_icons import name_for
from sift.kernel.urls import is_a_creator_store, is_a_reference_page, username_in
from sift.kernel.vocabulary import VIA_UPDATE, Subject

log = get_logger(__name__)

HERS = 0.8

ASK_FROM = 0.5

QUEUE = "studios"

BOX_FILING = "stash_box"

CREATE_CREATOR_STUDIOS = """
CREATE TABLE IF NOT EXISTS creator_studios (
  name        TEXT PRIMARY KEY COLLATE NOCASE,
  username_id TEXT REFERENCES usernames(id) ON DELETE CASCADE,
  decided_at  INTEGER NOT NULL
)
"""


class Verdict(StrEnum):
    USERNAME = "username"
    SITE = "site"
    ASK = "ask"


@dataclass(frozen=True, slots=True)
class Home:
    site: str
    handle: str
    url: str


@dataclass(frozen=True, slots=True)
class Reading:
    verdict: Verdict
    home: Home | None
    scenes: int
    credited: int
    others: int
    store: bool


def fold(name: str) -> str:
    return " ".join(re.findall(r"[0-9a-z]+", name.casefold().replace("'", "")))


def _homes(
    name: str, aliases: Sequence[str], links: Sequence[str]
) -> tuple[Home | None, Home | None]:
    own = fold(name)
    names = {fold(one) for one in (name, *aliases)} - {""}
    stores: list[Home] = []
    pages: list[Home] = []
    for url in links:
        site = name_for(url)
        handle = username_in(url)
        if not site or not handle or fold(site) == own or is_a_reference_page(url):
            continue
        (stores if is_a_creator_store(url) else pages).append(Home(site, handle, url))
    store = next((one for one in stores if fold(one.handle) in names), None)
    return store or (stores[0] if stores else None), pages[0] if pages else None


def read_studio(
    name: str, aliases: Sequence[str], links: Sequence[str], credits: Sequence[Sequence[str]]
) -> Reading:
    names = {fold(one) for one in (name, *aliases)} - {""}
    scenes = len(credits)
    credited = sum(1 for scene in credits if names & {fold(one) for one in scene})
    others = len({fold(one) for scene in credits for one in scene} - names - {""})
    store, page = _homes(name, aliases, links)
    share = credited / scenes if scenes else 0.0
    if store is not None and credited and share >= HERS:
        verdict, home = Verdict.USERNAME, store
    elif store is not None and credited:
        verdict, home = Verdict.ASK, store
    elif store is None and page is not None and scenes and share >= ASK_FROM:
        verdict, home = Verdict.ASK, page
    else:
        verdict, home = Verdict.SITE, None
    return Reading(
        verdict=verdict,
        home=home,
        scenes=scenes,
        credited=credited,
        others=others,
        store=home is not None and home is store,
    )


_BOX_SITES = (
    "SELECT id, name FROM sites WHERE created_by_kind = 'box' OR created_by_via = 'stash'"
    " ORDER BY name"
)
_SITE = "SELECT id, name FROM sites WHERE id = ?"
_ALIASES = "SELECT alias FROM site_aliases WHERE site_id = ? ORDER BY id"
_LINKS = "SELECT url FROM site_links WHERE site_id = ? ORDER BY id"
_NAMELESS = "SELECT id FROM usernames WHERE site_id = ? AND name = '' ORDER BY id LIMIT 1"
_SCENES = """
SELECT link.asset_id AS asset_id, m.payload AS payload FROM asset_usernames link
  JOIN asset_stash_box_matches m ON m.asset_id = link.asset_id AND m.state = 'applied'
 WHERE link.username_id = ? AND link.source = 'stash_box'
"""
_FILINGS = (
    "SELECT asset_id, source, decided_at, post_id, box_id FROM asset_usernames"
    " WHERE username_id = ? AND source = 'stash_box' ORDER BY asset_id"
)
_ANSWERED = "SELECT username_id FROM creator_studios WHERE name = ?"


@dataclass(frozen=True, slots=True)
class Signs:
    site_id: str
    name: str
    nameless_id: str | None
    files: int
    reading: Reading


def _credits(payload: str, names: set[str]) -> list[str] | None:
    try:
        records: Any = json.loads(payload)
    except ValueError:
        return None
    record = records[0] if isinstance(records, list) and records else {}
    fields = record.get("fields") if isinstance(record, dict) else None
    if not isinstance(fields, dict) or fold(str(fields.get("site") or "")) not in names:
        return None
    people = fields.get("people")
    return [str(one) for one in people if str(one).strip()] if isinstance(people, list) else []


async def signs_of(connection: Connection, site_id: str) -> Signs | None:
    site = await (await connection.execute(_SITE, (site_id,))).fetchone()
    if site is None:
        return None
    return await _signs(connection, site_id, str(site["name"]))


async def _signs(connection: Connection, site_id: str, name: str) -> Signs:
    aliases = [str(row[0]) for row in await connection.execute_fetchall(_ALIASES, (site_id,))]
    links = [str(row[0]) for row in await connection.execute_fetchall(_LINKS, (site_id,))]
    nameless = await (await connection.execute(_NAMELESS, (site_id,))).fetchone()
    nameless_id = None if nameless is None else str(nameless["id"])
    by_file: dict[str, list[str]] = {}
    files: set[str] = set()
    if nameless_id is not None and await table_exists(connection, "asset_stash_box_matches"):
        names = {fold(one) for one in (name, *aliases)} - {""}
        for row in await connection.execute_fetchall(_SCENES, (nameless_id,)):
            asset_id = str(row["asset_id"])
            files.add(asset_id)
            credited = _credits(str(row["payload"]), names)
            if credited is not None:
                by_file.setdefault(asset_id, []).extend(credited)
    credits = list(by_file.values())
    return Signs(
        site_id=site_id,
        name=name,
        nameless_id=nameless_id,
        files=len(files),
        reading=read_studio(name, aliases, links, credits),
    )


async def box_sites(connection: Connection) -> list[Signs]:
    rows = await connection.execute_fetchall(_BOX_SITES)
    return [await _signs(connection, str(row["id"]), str(row["name"])) for row in rows]


async def answered(connection: Connection, name: str) -> bool:
    return await (await connection.execute(_ANSWERED, (name,))).fetchone() is not None


_SITE_COLUMNS = (
    "id",
    "name",
    "kind",
    "cover_asset_id",
    "notes",
    "parent_id",
    "cover_at_ms",
    "name_sort",
    "cover_upload_id",
    "created_by_box_id",
    "created_at",
    "created_by_kind",
    "created_by_user_id",
    "created_by_via",
    "keep_local",
    "cover_frame",
    "keep_from_swaps",
    "cover_cleared_at",
    "cover_by_default",
    "drawn_by_pack",
    "edited_at",
)
_SITE_ROW = (
    "SELECT id, name, kind, cover_asset_id, notes, parent_id, cover_at_ms, name_sort, "
    "cover_upload_id, created_by_box_id, created_at, created_by_kind, created_by_user_id, "
    "created_by_via, keep_local, cover_frame, keep_from_swaps, cover_cleared_at, "
    "cover_by_default, drawn_by_pack, edited_at FROM sites WHERE id = ?"
)
_PUT_SITE_BACK = (
    "INSERT INTO sites (id, name, kind, cover_asset_id, notes, parent_id, cover_at_ms, "
    "name_sort, cover_upload_id, created_by_box_id, created_at, created_by_kind, "
    "created_by_user_id, created_by_via, keep_local, cover_frame, keep_from_swaps, "
    "cover_cleared_at, cover_by_default, drawn_by_pack, edited_at) VALUES (?, ?, ?, ?, ?, "
    "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING"
)
_ALIAS_ROWS = (
    "SELECT id, alias, alias_sort, added_at, merged_from FROM site_aliases WHERE site_id = ?"
)
_LINK_ROWS = "SELECT id, url, label, created_at FROM site_links WHERE site_id = ?"
_BOX_LINK_ROWS = (
    "SELECT box_id, remote_id, payload, fetched_at FROM site_stash_box_links WHERE site_id = ?"
)
_NAMELESS_ROW = "SELECT id, created_at FROM usernames WHERE id = ?"
_PUT_ALIAS_BACK = (
    "INSERT INTO site_aliases (id, site_id, alias, alias_sort, added_at, merged_from)"
    " VALUES (?, ?, ?, ?, ?, ?)"
    " ON CONFLICT DO NOTHING"
)
_PUT_LINK_BACK = (
    "INSERT INTO site_links (id, site_id, url, label, created_at) VALUES (?, ?, ?, ?, ?)"
    " ON CONFLICT DO NOTHING"
)
_PUT_BOX_LINK_BACK = (
    "INSERT INTO site_stash_box_links (site_id, box_id, remote_id, payload, fetched_at)"
    " VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING"
)
_PUT_NAMELESS_BACK = (
    "INSERT INTO usernames (id, site_id, name, name_sort, created_at) VALUES (?, ?, '', '', ?)"
    " ON CONFLICT DO NOTHING"
)
_PUT_FILING_BACK = (
    "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at, post_id, box_id)"
    " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(asset_id, username_id) DO NOTHING"
)
_TAKE_FILING = "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?"
_TAKE_BOX_FILINGS = "DELETE FROM asset_usernames WHERE username_id = ? AND source = 'stash_box'"
_DELETE_USERNAME = "DELETE FROM usernames WHERE id = ?"
_KEEP_EDITED_AT = "UPDATE sites SET edited_at = ? WHERE id = ?"
_DELETE_SITE = "DELETE FROM sites WHERE id = ?"
_SITE_NAMED = "SELECT id FROM sites WHERE name = ?"
_USERNAME_FOLDED = (
    "SELECT id, name FROM usernames WHERE site_id = ? AND name = ? COLLATE NOCASE"
    " ORDER BY id LIMIT 1"
)
_SET_URL = "UPDATE usernames SET url = ? WHERE id = ? AND (url IS NULL OR url = '')"
_ADD_HOME = (
    "INSERT INTO site_links (id, site_id, url, created_at) VALUES (?, ?, ?, ?)"
    " ON CONFLICT DO NOTHING"
)
_PERSON_NAMED = "SELECT id FROM people WHERE name = ? COLLATE NOCASE LIMIT 2"
_UNLINK_PERSON = "UPDATE usernames SET person_id = NULL WHERE id = ? AND person_id = ?"
_REMEMBER = (
    "INSERT INTO creator_studios (name, username_id, decided_at) VALUES (?, ?, ?)"
    " ON CONFLICT(name) DO UPDATE SET username_id = excluded.username_id,"
    " decided_at = excluded.decided_at"
)
_FORGET = "DELETE FROM creator_studios WHERE name = ?"
_HOLDS_FILES = "SELECT 1 FROM asset_usernames WHERE username_id = ? LIMIT 1"
_HOLDS_USERNAMES = "SELECT 1 FROM usernames WHERE site_id = ? LIMIT 1"

_ELSE_ON_IT: tuple[tuple[str, str], ...] = (
    ("usernames", "SELECT 1 FROM usernames WHERE site_id = ? AND name <> '' LIMIT 1"),
    ("sites", "SELECT 1 FROM sites WHERE parent_id = ? LIMIT 1"),
    ("site_tags", "SELECT 1 FROM site_tags WHERE site_id = ? LIMIT 1"),
    ("site_connections", "SELECT 1 FROM site_connections WHERE site_id = ? LIMIT 1"),
    (
        "site_user_state",
        "SELECT 1 FROM site_user_state WHERE site_id = ?"
        " AND (favorite <> 0 OR rating IS NOT NULL OR hidden <> 0 OR pinned <> 0) LIMIT 1",
    ),
    ("download_sites", "SELECT 1 FROM download_sites WHERE site_id = ? LIMIT 1"),
    ("downloads", "SELECT 1 FROM downloads WHERE site_id = ? LIMIT 1"),
    ("people_links", "SELECT 1 FROM people_links WHERE site_id = ? LIMIT 1"),
    ("watermark_reads", "SELECT 1 FROM watermark_reads WHERE site_id = ? LIMIT 1"),
    (
        "acl_grants",
        "SELECT 1 FROM acl_grants WHERE object_type = 'site' AND object_id = ? LIMIT 1",
    ),
)


async def _else_on_it(connection: Connection, site_id: str, nameless_id: str) -> bool:
    if await (await connection.execute(_HOLDS_FILES, (nameless_id,))).fetchone() is not None:
        return True
    for table, statement in _ELSE_ON_IT:
        if not await table_exists(connection, table):
            continue
        if await (await connection.execute(statement, (site_id,))).fetchone() is not None:
            return True
    return False


@dataclass(frozen=True, slots=True)
class Turned:
    site_id: str
    site_name: str
    username_id: str
    handle: str
    host: str
    files: int
    site_gone: bool
    receipt_id: str


def _said(name: str, home: Home, files: int, gone: bool) -> tuple[str, str]:
    counted = "1 file" if files == 1 else f"{files:,} files"
    title = f"{name} is a username on {home.site}, not a Site"
    detail = (
        f"{counted} moved to {home.handle} on {home.site}."
        + (f" The Site {name} was deleted." if gone else f" The Site {name} keeps the rest.")
        + " Undo restores the Site with the files."
    )
    return title, detail


async def _site_as_it_was(
    connection: Connection, site_id: str, nameless_id: str, site_row: Any
) -> dict[str, object]:
    nameless_row = await (await connection.execute(_NAMELESS_ROW, (nameless_id,))).fetchone()
    return {
        "site": None if site_row is None else [site_row[column] for column in _SITE_COLUMNS],
        "aliases": [
            list(row) for row in await connection.execute_fetchall(_ALIAS_ROWS, (site_id,))
        ],
        "links": [list(row) for row in await connection.execute_fetchall(_LINK_ROWS, (site_id,))],
        "box_links": [
            list(row) for row in await connection.execute_fetchall(_BOX_LINK_ROWS, (site_id,))
        ],
        "nameless_created_at": None if nameless_row is None else nameless_row["created_at"],
    }


async def _username_at_home(
    connection: Connection, home: Home, made: Made
) -> tuple[Row | None, Row | None, str, str]:
    host_was = await (await connection.execute(_SITE_NAMED, (home.site,))).fetchone()
    held = (
        None
        if host_was is None
        else await (
            await connection.execute(_USERNAME_FOLDED, (str(host_was["id"]), home.handle))
        ).fetchone()
    )
    host_id, username_id = await seed_site_username_on(
        connection,
        site=home.site,
        name=str(held["name"]) if held is not None else home.handle,
        made=made,
    )
    await connection.execute(_SET_URL, (home.url, username_id))
    address = site_home(home.url)
    if host_was is None and address is not None:
        await connection.execute(_ADD_HOME, (new_id(), host_id, address, int(time.time())))
    return host_was, held, host_id, username_id


async def _move_filings(connection: Connection, filings: list[Row], username_id: str) -> list[str]:
    moved: list[str] = []
    for row in filings:
        if await link_username_to_asset_on(
            connection,
            asset_id=str(row["asset_id"]),
            username_id=username_id,
            source=BOX_FILING,
            box_id=None if row["box_id"] is None else str(row["box_id"]),
        ):
            moved.append(str(row["asset_id"]))
    return moved


async def turn_into_username(
    connection: Connection, signs: Signs, *, made: Made, actor: Actor
) -> Turned | None:
    home = signs.reading.home
    if home is None or signs.nameless_id is None:
        return None
    nameless_id = signs.nameless_id
    filings = list(await connection.execute_fetchall(_FILINGS, (nameless_id,)))
    if not filings:
        return None
    site_row = await (await connection.execute(_SITE_ROW, (signs.site_id,))).fetchone()
    await gone_from_hidden.keep(connection, "site", signs.site_id)
    host_was, held, host_id, username_id = await _username_at_home(connection, home, made)
    moved = await _move_filings(connection, filings, username_id)
    await connection.execute(_TAKE_BOX_FILINGS, (nameless_id,))
    person = list(await connection.execute_fetchall(_PERSON_NAMED, (signs.name,)))
    linked = None
    if len(person) == 1 and await link_username_to_person(
        connection, username_id=username_id, person_id=str(person[0]["id"])
    ):
        linked = str(person[0]["id"])
    gone = not await _else_on_it(connection, signs.site_id, nameless_id)
    payload: dict[str, object] = {
        "kind": "turned",
        "site_id": signs.site_id,
        "site_name": signs.name,
        "nameless_id": nameless_id,
        "filings": [
            [str(row["asset_id"]), row["source"], row["decided_at"], row["post_id"], row["box_id"]]
            for row in filings
        ],
        "username_id": username_id,
        "username_made": held is None,
        "host_id": host_id,
        "host_made": host_was is None,
        "moved": moved,
        "person_linked": linked,
    }
    if gone:
        payload.update(await _site_as_it_was(connection, signs.site_id, nameless_id, site_row))
        await connection.execute(_DELETE_USERNAME, (nameless_id,))
        await connection.execute(_DELETE_SITE, (signs.site_id,))
    await connection.execute(_REMEMBER, (signs.name, username_id, int(time.time())))
    title, detail = _said(signs.name, home, len(filings), gone)
    receipt_id = await record_event(
        connection,
        actor=actor,
        verb="moved",
        subject=[
            Subject(kind="site", id=signs.site_id, name=signs.name),
            Subject(kind="username", id=username_id, name=home.handle),
        ],
        object=Object(kind="site", id=host_id, name=home.site),
        payload=json.dumps(payload),
        receipt=Reversal(queue=QUEUE, title=title, detail=detail),
    )
    return Turned(
        site_id=signs.site_id,
        site_name=signs.name,
        username_id=username_id,
        handle=home.handle,
        host=home.site,
        files=len(filings),
        site_gone=gone,
        receipt_id=receipt_id,
    )


async def keep_as_site(connection: Connection, signs: Signs, *, actor: Actor) -> str:
    await connection.execute(_REMEMBER, (signs.name, None, int(time.time())))
    return await record_event(
        connection,
        actor=actor,
        verb="decided",
        subject=Subject(kind="site", id=signs.site_id, name=signs.name),
        payload=json.dumps({"kind": "kept", "site_name": signs.name}),
        receipt=Reversal(
            queue=QUEUE,
            title=f"{signs.name} stays a Site",
            detail="Undo asks about the Site again.",
        ),
    )


def _read(payload: str) -> dict[str, Any]:
    try:
        recorded: Any = json.loads(payload)
    except ValueError:
        return {}
    return recorded if isinstance(recorded, dict) else {}


async def put_back(connection: Connection, payload: str) -> bool:
    recorded = _read(payload)
    name = str(recorded.get("site_name") or "")
    if not name:
        return False
    await connection.execute(_FORGET, (name,))
    if recorded.get("kind") == "kept":
        return True
    if recorded.get("kind") != "turned":
        return False
    site_id = str(recorded.get("site_id") or "")
    site = recorded.get("site")
    if isinstance(site, list) and len(site) == len(_SITE_COLUMNS):
        await connection.execute(_PUT_SITE_BACK, tuple(site))
        await gone_from_hidden.forget(connection, "site", str(site[0]))
    again = await (await connection.execute(_SITE_NAMED, (name,))).fetchone()
    if again is None:
        return False
    site_id = str(again["id"])
    await _site_put_back(connection, recorded, site, site_id)
    nameless_id = str(recorded.get("nameless_id") or "")
    created = recorded.get("nameless_created_at") or int(time.time())
    await connection.execute(_PUT_NAMELESS_BACK, (nameless_id, site_id, created))
    held = await (await connection.execute(_NAMELESS, (site_id,))).fetchone()
    nameless_id = nameless_id if held is None else str(held["id"])
    for asset_id, source, decided_at, post_id, *box in recorded.get("filings") or []:
        await connection.execute(
            _PUT_FILING_BACK,
            (asset_id, nameless_id, source, decided_at, post_id, box[0] if box else None),
        )
    username_id = str(recorded.get("username_id") or "")
    for asset_id in recorded.get("moved") or []:
        await connection.execute(_TAKE_FILING, (asset_id, username_id))
    if recorded.get("person_linked"):
        await connection.execute(_UNLINK_PERSON, (username_id, recorded["person_linked"]))
    await _let_go_of_what_the_move_made(connection, recorded, username_id)
    return True


async def _site_put_back(
    connection: Connection, recorded: dict[str, Any], site: object, site_id: str
) -> None:
    for row in recorded.get("aliases") or []:
        came_from = row[4] if len(row) > 4 else None
        await connection.execute(
            _PUT_ALIAS_BACK, (row[0], site_id, row[1], row[2], row[3], came_from)
        )
    for row in recorded.get("links") or []:
        await connection.execute(_PUT_LINK_BACK, (row[0], site_id, row[1], row[2], row[3]))
    for row in recorded.get("box_links") or []:
        await connection.execute(_PUT_BOX_LINK_BACK, (site_id, row[0], row[1], row[2], row[3]))
    if isinstance(site, list) and len(site) == len(_SITE_COLUMNS) and str(site[0]) == site_id:
        await connection.execute(_KEEP_EDITED_AT, (site[_SITE_COLUMNS.index("edited_at")], site_id))


async def _let_go_of_what_the_move_made(
    connection: Connection, recorded: dict[str, Any], username_id: str
) -> None:
    if (
        recorded.get("username_made")
        and await (await connection.execute(_HOLDS_FILES, (username_id,))).fetchone() is None
    ):
        await connection.execute(_DELETE_USERNAME, (username_id,))
        host_id = str(recorded.get("host_id") or "")
        if (
            recorded.get("host_made")
            and await (await connection.execute(_HOLDS_USERNAMES, (host_id,))).fetchone() is None
        ):
            await connection.execute(_DELETE_SITE, (host_id,))


_ACCOUNT_FOR = """
SELECT s.name AS site, u.name AS handle, COALESCE(u.url, '') AS url
  FROM creator_studios c JOIN usernames u ON u.id = c.username_id JOIN sites s ON s.id = u.site_id
 WHERE c.name = ?
"""


async def account_for(database: Database, studio: str) -> dict[str, str] | None:
    if not studio.strip():
        return None
    row = await database.fetch_one(_ACCOUNT_FOR, (studio.strip(),))
    if row is None:
        return None
    return {"site": str(row["site"]), "handle": str(row["handle"]), "url": str(row["url"])}


async def repair(connection: Connection) -> dict[str, int]:
    await connection.execute(CREATE_CREATOR_STUDIOS)
    counts = {"moved": 0, "files": 0, "kept": 0, "asked": 0, "removed": 0}
    if not await table_exists(connection, "workbench_decisions"):
        log.info("creator_studios.repaired", **counts)
        return counts
    for signs in await box_sites(connection):
        verdict = signs.reading.verdict
        if verdict is Verdict.USERNAME:
            turned = await turn_into_username(
                connection, signs, made=by_sift(VIA_UPDATE), actor=Actor.sift(VIA_UPDATE)
            )
            if turned is not None:  # pragma: no branch
                counts["moved"] += 1
                counts["files"] += turned.files
                counts["removed"] += int(turned.site_gone)
                continue
        counts["asked" if verdict is Verdict.ASK else "kept"] += 1
    log.info("creator_studios.repaired", **counts)
    return counts
