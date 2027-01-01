# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

from sift.kernel.covers import CoverPictureRefused, CoverPictures, bytes_reader
from sift.kernel.db import Database, Row
from sift.kernel.http import read_capped
from sift.kernel.log import get_logger
from sift.kernel.wiring import Part
from sift.slices.download.sources.net import guarded_session
from sift.slices.download.sources.page_tags import tags

log = get_logger(__name__)

KEEP_FOR_SECONDS = 90 * 24 * 60 * 60

MAX_BYTES = 2 * 1024 * 1024

_SHARING_IMAGE = "og:image"

_HEAD_BYTES = 64 * 1024

_READ = "SELECT scope, stored_at, path FROM site_art WHERE scope = ?"


_LINK_USERNAME = """
UPDATE site_art SET username_id = (
  SELECT u.id FROM usernames u JOIN download_sites k ON k.site_id = u.site_id
   WHERE k.key = ? AND u.name = ? COLLATE NOCASE ORDER BY u.id LIMIT 1)
 WHERE scope = ? AND username_id IS NULL
"""
_READ_LINKED = """
SELECT a.scope, a.stored_at, a.path FROM site_art a
  JOIN usernames u ON u.id = a.username_id
  JOIN download_sites k ON k.site_id = u.site_id
 WHERE k.key = ? AND u.name = ? COLLATE NOCASE
 ORDER BY a.stored_at DESC LIMIT 1
"""
_CREATOR_SCOPES = """
SELECT u.name AS name FROM site_art a JOIN usernames u ON u.id = a.username_id
UNION SELECT p.name FROM site_art a JOIN usernames u ON u.id = a.username_id
  JOIN people p ON p.id = u.person_id
UNION SELECT substr(scope, instr(scope, ':') + 1) FROM site_art
 WHERE username_id IS NULL AND scope LIKE '%:%'
"""

_READ_BY_USERNAME = """
SELECT a.scope, a.stored_at, a.path FROM site_art a
  LEFT JOIN usernames u ON u.id = a.username_id
  LEFT JOIN people p ON p.id = u.person_id
 WHERE u.name = :name COLLATE NOCASE OR p.name = :name COLLATE NOCASE
    OR (a.username_id IS NULL AND a.scope LIKE '%:' || lower(:name))
 ORDER BY a.stored_at DESC LIMIT 1
"""
_WRITE = (
    "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)"
    " ON CONFLICT(scope) DO UPDATE SET path = excluded.path, stored_at = excluded.stored_at"
)
_DROP = "DELETE FROM site_art WHERE scope = ?"


@dataclass(frozen=True, slots=True)
class Art:
    path: Path
    stored_at: int


_FOLDER = "site-art"


class ArtStore:
    def __init__(self, database: Database, cache_dir: Path, pictures: CoverPictures) -> None:
        self._db = database
        self._cache = cache_dir
        self._pictures = pictures
        self._bringing = asyncio.Lock()

    def _at(self, stored: str) -> Path:
        as_path = Path(stored)
        return as_path if as_path.is_absolute() else self._cache / as_path

    async def known(self, scope: str) -> Art | None:
        row = await self._db.fetch_one(_READ, (scope,))
        if row is None and ":" in scope:
            key, name = scope.split(":", 1)
            row = await self._db.fetch_one(_READ_LINKED, (key, name))
        return None if row is None else await self._art_of(row)

    async def _art_of(self, row: Row) -> Art | None:
        stored = str(row["path"])
        if _kept_the_old_way(stored):
            return await self._through_the_door(str(row["scope"]), stored, int(row["stored_at"]))
        path = self._at(stored)
        if not await asyncio.to_thread(_is_there, path):
            return None
        return Art(path=path, stored_at=int(row["stored_at"]))

    async def _through_the_door(self, scope: str, stored: str, stored_at: int) -> Art | None:
        async with self._bringing:
            row = await self._db.fetch_one(_READ, (scope,))
            if row is None:
                return None
            if not _kept_the_old_way(str(row["path"])):
                return await self._art_of(row)
            blob = await asyncio.to_thread(_read_quietly, self._at(stored))
            kept = blob is not None and await self._write(scope, blob, stored_at=stored_at)
            if not kept:
                await self._db.execute(_DROP, (scope,))
                log.info("download.art_dropped_at_the_door", scope=scope)
                return None
            log.info("download.art_brought_through_the_door", scope=scope)
            again = await self._db.fetch_one(_READ, (scope,))
        return None if again is None else await self._art_of(again)

    async def creators_with_art(self) -> list[str]:
        rows = await self._db.fetch_all(_CREATOR_SCOPES)
        return [str(row["name"]) for row in rows if row["name"]]

    async def for_creator(self, username: str) -> Art | None:
        row = await self._db.fetch_one(_READ_BY_USERNAME, {"name": username})
        return None if row is None else await self._art_of(row)

    async def already_held(self, scope: str) -> bool:
        existing = await self.known(scope)
        return existing is not None and existing.stored_at > int(time.time()) - KEEP_FOR_SECONDS

    async def fill_if_empty(self, scope: str, page_url: str, *, proxy: str | None = None) -> None:
        if await self.already_held(scope):
            return
        try:
            await self._fetch(scope, page_url, proxy=proxy)
        except Exception as exc:
            log.info("download.art_not_fetched", scope=scope, detail=str(exc))

    async def _fetch(self, scope: str, page_url: str, *, proxy: str | None) -> None:
        async with guarded_session(proxy=proxy) as session:
            async with session.get(page_url) as response:
                if response.status != 200:
                    log.info("download.art_page_refused", scope=scope, status=response.status)
                    return
                head = (await read_capped(response.content, _HEAD_BYTES)).decode("utf-8", "replace")

            found = _first_picture(head, page_url)
            if found is None:
                log.info("download.art_not_declared", scope=scope)
                return

            async with session.get(found) as picture:
                if picture.status != 200:
                    log.info("download.art_refused", scope=scope, status=picture.status)
                    return
                blob = await read_capped(picture.content, MAX_BYTES + 1)

        await self._write(scope, blob)

    async def keep_bytes(self, scope: str, blob: bytes) -> bool:
        if await self.already_held(scope):
            return False
        return await self._write(scope, blob)

    async def _write(self, scope: str, blob: bytes, *, stored_at: int | None = None) -> bool:
        if not blob or len(blob) > MAX_BYTES:
            log.info("download.art_wrong_size", scope=scope, size=len(blob))
            return False
        try:
            made = await self._pictures.receive(bytes_reader(blob))
        except CoverPictureRefused:
            log.info("download.art_not_a_picture", scope=scope)
            return False
        kept_as = await self._pictures.kept_as(made)
        if kept_as is None:  # pragma: no cover
            return False
        before = await self._db.fetch_one(_READ, (scope,))
        when = int(time.time()) if stored_at is None else stored_at
        await self._db.execute(_WRITE, (scope, kept_as, when))
        if ":" in scope:
            key, name = scope.split(":", 1)
            await self._db.execute(_LINK_USERNAME, (key, name, scope))
        if before is not None and not _kept_the_old_way(str(before["path"])):
            await self._pictures.forget(Path(str(before["path"])).stem)
        log.info("download.art_fetched", scope=scope)
        return True


def _kept_the_old_way(stored: str) -> bool:
    as_path = Path(stored)
    return as_path.is_absolute() or as_path.parts[:1] == (_FOLDER,)


def _is_there(path: Path) -> bool:
    try:
        return path.stat().st_size > 0
    except OSError:
        return False


def _read_quietly(path: Path) -> bytes | None:
    try:
        with path.open("rb") as handle:
            return handle.read(MAX_BYTES + 1)
    except OSError:
        return None


def _first_picture(head: str, page_url: str) -> str | None:
    for tag in tags(head, frozenset({"meta"}), naming=(_SHARING_IMAGE,)):
        content = tag.attributes.get("content", "").strip()
        if tag.attributes.get("property", "").lower() == _SHARING_IMAGE and content:
            return str(urljoin(page_url, content))
    return None


__all__ = [
    "KEEP_FOR_SECONDS",
    "MAX_BYTES",
    "Art",
    "ArtStore",
    "CreatorPictures",
    "creator_scope",
    "creator_scope_for",
    "keeper",
]


def creator_scope(site_key: str, username: str) -> str:
    return f"{site_key}:{username.lower()}"


def creator_scope_for(*, site: str, username: str, address: str | None) -> str | None:
    from sift.kernel.site_icons import slug_for, slug_for_name
    from sift.slices.download.sources.registry import match_site

    if not username.strip():
        return None
    record = match_site(address) if address else None
    key = (
        record.key
        if record is not None
        else (slug_for(address) if address else None) or slug_for_name(site)
    )
    return creator_scope(key, username.strip()) if key else None


class CreatorPictures:
    def __init__(self, store: ArtStore) -> None:
        self._store = store

    async def keep(
        self,
        *,
        site: str,
        username: str,
        address: str | None,
        picture: Callable[[], Awaitable[bytes | None]],
    ) -> bool:
        scope = creator_scope_for(site=site, username=username, address=address)
        if scope is None or await self._store.already_held(scope):
            return False
        try:
            blob = await picture()
        except Exception as exc:
            log.info("download.art_not_fetched", scope=scope, detail=str(exc))
            return False
        if blob is None:
            return False
        return await self._store.keep_bytes(scope, blob)


def keeper(store: ArtStore) -> Callable[[str, str | None, str | None], Awaitable[None]]:
    from sift.slices.download.sources.registry import match_site

    async def keep(url: str, proxy: str | None, username: str | None = None) -> None:
        if not username:
            return
        record = match_site(url)
        if record is None or not record.profile_url or not record.username_is_a_person:
            return
        await store.fill_if_empty(
            creator_scope(record.key, username),
            record.profile_url.format(username=username),
            proxy=proxy,
        )

    return keep


SITE_ART: Part[ArtStore] = Part("site_art")
