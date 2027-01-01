# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from sift.kernel import site_icons
from sift.kernel.access.catalog.made import Made, _clean_username
from sift.kernel.access.catalog.people import link_username_to_person
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor as LedgerActor
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.ledger import record_event
from sift.kernel.sorting import sort_key
from sift.kernel.text import clean_stored_text, clean_token_text
from sift.kernel.vocabulary import Subject as LedgerSubject

_INSERT_SITE = (
    "INSERT INTO sites"
    " (id, name, name_sort, created_at, created_by_kind, created_by_via, created_by_user_id)"
    " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(name) DO NOTHING RETURNING id"
)
_SELECT_SITE = "SELECT id FROM sites WHERE name = ?"

_INSERT_SITE_ADDRESS = (
    "INSERT INTO site_links (id, site_id, url, label, created_at) VALUES (?, ?, ?, NULL, ?)"
    " ON CONFLICT(site_id, url) DO NOTHING"
)

_INSERT_SITE_ALIAS = (
    "INSERT INTO site_aliases (id, site_id, alias, alias_sort, added_at) VALUES (?, ?, ?, ?, ?)"
    " ON CONFLICT(site_id, alias COLLATE NOCASE) DO NOTHING"
)


async def add_site_alias_on(connection: Connection, *, site_id: str, alias: str) -> bool:
    cleaned = clean_token_text(alias).strip()
    if not cleaned:
        return False
    cursor = await connection.execute(
        _INSERT_SITE_ALIAS, (new_id(), site_id, cleaned, sort_key(cleaned), int(time.time()))
    )
    return bool(cursor.rowcount)


def site_home(address: str | None) -> str | None:
    if not address:
        return None
    cleaned = address.strip()
    try:
        parts = urlsplit(cleaned if "//" in cleaned else f"https://{cleaned}")
        host = (parts.hostname or "").lower()
    # quirk: Python's urlsplit raises on an unclosed bracket, which it reads as a broken IPv6 address
    except ValueError:
        return None
    scheme = (parts.scheme or "https").lower()
    if scheme not in {"http", "https"} or "." not in host.strip("."):
        return None
    return f"{scheme}://{host}"


_INSERT_USERNAME = """
INSERT INTO usernames (id, site_id, name, name_sort, display_name, url, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(site_id, name) DO UPDATE SET
  display_name = COALESCE(usernames.display_name, excluded.display_name),
  url          = COALESCE(usernames.url, excluded.url)
"""
_SELECT_USERNAME = "SELECT id FROM usernames WHERE site_id = ? AND name = ?"

_SELECT_USERNAME_BY_NUMBER = "SELECT id, name FROM usernames WHERE site_id = ? AND number = ?"

_SET_USERNAME_NUMBER = "UPDATE usernames SET number = ? WHERE id = ? AND number IS NULL"

_RENAME_USERNAME = "UPDATE usernames SET name = ?, name_sort = ? WHERE id = ?"

_LINK_ASSET_USERNAME = (
    "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at, box_id)"
    " VALUES (?, ?, ?, ?, ?) "
    "ON CONFLICT(asset_id, username_id) DO NOTHING"
)


async def _ensure_site(
    connection: Connection, name: str, *, made: Made, address: str | None = None
) -> str:
    cleaned = clean_token_text(name).strip()
    home = site_home(address)
    now = int(time.time())
    made_now = await (
        await connection.execute(
            _INSERT_SITE,
            (
                new_id(),
                cleaned,
                sort_key(cleaned),
                now,
                made.kind,
                made.via,
                made.user_id,
            ),
        )
    ).fetchone()
    if made_now is not None:
        if home is not None:
            await connection.execute(_INSERT_SITE_ADDRESS, (new_id(), made_now["id"], home, now))
        return str(made_now["id"])
    row = await (await connection.execute(_SELECT_SITE, (cleaned,))).fetchone()
    return str(row["id"])  # type: ignore[index]


_SITE_ADDRESSES = """
SELECT s.id AS id, s.name AS name, l.url AS url FROM site_links l JOIN sites s ON s.id = l.site_id
ORDER BY 1, l.id
"""


async def site_on_host(connection: Connection, address: str) -> str | None:
    host = site_icons.host_of(address)
    if not host:
        return None
    for row in await connection.execute_fetchall(_SITE_ADDRESSES):
        held = str(row["url"] or "")
        if not site_icons.is_a_sites_own(held) or site_icons.is_a_label(str(row["name"])):
            continue
        own = site_icons.host_of(held)
        if own and (host == own or host.endswith("." + own)):
            return str(row["name"])
    return None


async def site_for_address(connection: Connection, address: str) -> str | None:
    return site_icons.name_for(address) or await site_on_host(connection, address)


async def site_for(db: Database, address: str) -> str | None:
    async with db.read() as connection:
        return await site_for_address(connection, address)


_SELECT_FILED_USERNAME = """
SELECT s.id AS site_id, s.name AS site, u.id AS username_id, u.name AS username
FROM sites s LEFT JOIN usernames u ON u.id = (
  SELECT one.id FROM usernames one WHERE one.site_id = s.id AND one.name = ? COLLATE NOCASE
    AND EXISTS (SELECT 1 FROM asset_usernames au WHERE au.username_id = one.id)
  ORDER BY one.id LIMIT 1)
WHERE s.name = ? COLLATE NOCASE ORDER BY s.id LIMIT 1
"""


@dataclass(frozen=True, slots=True)
class FiledAt:
    site_id: str | None
    username_id: str | None
    site: str = ""
    username: str = ""


async def filed_username(db: Database, *, site: str, name: str) -> FiledAt:
    cleaned_site = clean_token_text(site).strip()
    cleaned_name = _clean_username(name)
    if not cleaned_site:
        return FiledAt(site_id=None, username_id=None)
    async with db.read() as connection:
        row = await (
            await connection.execute(_SELECT_FILED_USERNAME, (cleaned_name, cleaned_site))
        ).fetchone()
    if row is None:
        return FiledAt(site_id=None, username_id=None)
    if not cleaned_name or row["username_id"] is None:
        return FiledAt(site_id=str(row["site_id"]), username_id=None, site=str(row["site"]))
    return FiledAt(
        site_id=str(row["site_id"]),
        username_id=str(row["username_id"]),
        site=str(row["site"]),
        username=str(row["username"]),
    )


async def ensure_site(db: Database, name: str, *, made: Made, address: str | None = None) -> str:
    async with telling(db, EVERY_ADMIN, About.LIBRARY) as connection:
        return await _ensure_site(connection, name, made=made, address=address)


async def seed_site_username(
    db: Database,
    *,
    site: str,
    name: str,
    display_name: str | None = None,
    url: str | None = None,
    number: str | None = None,
    made: Made,
    site_address: str | None = None,
) -> tuple[str, str]:
    async with telling(db, EVERY_ADMIN, About.LIBRARY) as connection:
        return await _seed_username_on(
            connection,
            site=site,
            name=name,
            display_name=display_name,
            url=url,
            number=number,
            made=made,
            site_address=site_address,
        )


async def _seed_username_on(
    connection: Connection,
    *,
    site: str,
    name: str,
    display_name: str | None = None,
    url: str | None = None,
    number: str | None = None,
    made: Made,
    site_address: str | None = None,
    record: bool = True,
) -> tuple[str, str]:
    clean_name = _clean_username(name)
    clean_display = clean_stored_text(display_name).strip() or None if display_name else None
    now = int(time.time())

    site_id = await _ensure_site(connection, site, made=made, address=site_address)
    if number:
        known = await (
            await connection.execute(_SELECT_USERNAME_BY_NUMBER, (site_id, number))
        ).fetchone()
        if known is not None:
            username_id = str(known["id"])
            if str(known["name"]) != clean_name:
                await connection.execute(
                    _RENAME_USERNAME, (clean_name, sort_key(clean_name), username_id)
                )
            return site_id, username_id
    was_there = await (await connection.execute(_SELECT_USERNAME, (site_id, clean_name))).fetchone()
    await connection.execute(
        _INSERT_USERNAME,
        (new_id(), site_id, clean_name, sort_key(clean_name), clean_display, url, now),
    )
    username_row = await (
        await connection.execute(_SELECT_USERNAME, (site_id, clean_name))
    ).fetchone()
    username_id = str(username_row["id"])  # type: ignore[index]
    if was_there is None and record:
        await _record_arrival(
            connection, username_id=username_id, name=clean_name, site_id=site_id, made=made
        )
    if number:
        await connection.execute(_SET_USERNAME_NUMBER, (number, username_id))
    return site_id, username_id


def _actor_of(made: Made) -> LedgerActor | None:
    if made.kind == "user":
        return LedgerActor.user(made.user_id) if made.user_id else None
    return LedgerActor.sift(made.via)


async def _record_arrival(
    connection: Connection, *, username_id: str, name: str, site_id: str, made: Made
) -> None:
    actor = _actor_of(made)
    if actor is None:
        return
    await record_event(
        connection,
        actor=actor,
        verb="added",
        subject=LedgerSubject(kind="username", id=username_id, name=name),
        object=LedgerObject(kind="site", id=site_id),
    )


async def link_username_to_asset(
    db: Database, *, asset_id: str, username_id: str, source: str | None = None
) -> None:
    async with telling(db, EVERY_ADMIN, About.LIBRARY) as connection:
        await connection.execute(
            _LINK_ASSET_USERNAME, (asset_id, username_id, source, int(time.time()), None)
        )


UNATTRIBUTED = ""


async def link_asset_to_site(
    db: Database,
    *,
    asset_id: str,
    site: str,
    source: str | None = None,
    made: Made,
    site_address: str | None = None,
    box_id: str | None = None,
) -> str:
    async with telling(db, EVERY_ADMIN, About.LIBRARY) as connection:
        return await file_assets_under_site_on(
            connection,
            asset_ids=[asset_id],
            site=site,
            source=source,
            made=made,
            site_address=site_address,
            box_id=box_id,
        )


_SELECT_USERNAME_FOLDED = (
    "SELECT name FROM usernames WHERE site_id = ? AND name = ? COLLATE NOCASE ORDER BY id LIMIT 1"
)


async def file_asset_under_username(
    db: Database,
    *,
    asset_id: str,
    site: str,
    name: str,
    url: str | None = None,
    source: str | None = None,
    made: Made,
    person_id: str | None = None,
    box_id: str | None = None,
) -> bool:
    clean = _clean_username(name)
    async with telling(db, EVERY_ADMIN, About.LIBRARY) as connection:
        site_id = await _ensure_site(connection, site, made=made, address=url)
        held = await (
            await connection.execute(_SELECT_USERNAME_FOLDED, (site_id, clean))
        ).fetchone()
        _, username_id = await _seed_username_on(
            connection,
            site=site,
            name=str(held["name"]) if held is not None else clean,
            url=url or None,
            made=made,
            site_address=url,
        )
        filed = await link_username_to_asset_on(
            connection, asset_id=asset_id, username_id=username_id, source=source, box_id=box_id
        )
        if person_id:
            await link_username_to_person(connection, username_id=username_id, person_id=person_id)
    return filed


async def seed_site_username_on(
    connection: Connection,
    *,
    site: str,
    name: str,
    number: str | None = None,
    made: Made,
) -> tuple[str, str]:
    return await _seed_username_on(
        connection,
        site=site,
        name=name,
        number=number,
        made=made,
    )


async def file_assets_under_site_on(
    connection: Connection,
    *,
    asset_ids: Sequence[str],
    site: str,
    source: str | None = None,
    made: Made,
    site_address: str | None = None,
    landed: list[tuple[str, str]] | None = None,
    box_id: str | None = None,
) -> str:
    now = int(time.time())
    site_id = await _ensure_site(connection, site, made=made, address=site_address)
    await connection.execute(
        _INSERT_USERNAME,
        (new_id(), site_id, UNATTRIBUTED, sort_key(UNATTRIBUTED), None, None, now),
    )
    row = await (await connection.execute(_SELECT_USERNAME, (site_id, UNATTRIBUTED))).fetchone()
    username_id = str(row["id"])  # type: ignore[index]
    for asset_id in asset_ids:
        cursor = await connection.execute(
            _LINK_ASSET_USERNAME, (asset_id, username_id, source, now, box_id)
        )
        if landed is not None and cursor.rowcount > 0:
            landed.append((asset_id, username_id))
    return site_id


async def link_username_to_asset_on(
    connection: Connection,
    *,
    asset_id: str,
    username_id: str,
    source: str | None = None,
    box_id: str | None = None,
) -> bool:
    cursor = await connection.execute(
        _LINK_ASSET_USERNAME, (asset_id, username_id, source, int(time.time()), box_id)
    )
    return bool(cursor.rowcount)
