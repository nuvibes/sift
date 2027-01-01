# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from dataclasses import dataclass

from sift.kernel.access import (
    by_user,
    ensure_site,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.download.service_ledger import DownloadLedger
from sift.slices.download.service_views import (
    DOWNLOAD,
)
from sift.slices.download.sources import cookie_health
from sift.slices.download.sources.sites import catalog as site_catalog


@dataclass(frozen=True, slots=True)
class ConnectionView:
    id: str
    site: str
    status: str | None
    updated_at: int | None
    expires_at: int | None = None
    expires_last: int | None = None
    last_used_at: int | None = None
    state: str = cookie_health.STATE_SAVED


@dataclass(frozen=True, slots=True)
class ConnectionSecret:
    connection_id: str
    secret_id: str | None
    site: str | None = None


_LIST_CONNECTIONS = """
SELECT sc.id, p.name AS site, sc.status, sc.updated_at,
       sc.expires_at, sc.expires_last, sc.last_used_at
  FROM site_connections sc
  JOIN sites p ON p.id = sc.site_id
 ORDER BY COALESCE(p.name_sort, p.name), p.id
"""

_CONNECTION_BY_SITE = """
SELECT sc.id, sc.secret_id, sc.status
  FROM site_connections sc
  JOIN sites p ON p.id = sc.site_id
 WHERE p.name = ? COLLATE NOCASE
"""

_CONNECTION_BY_ID = """
SELECT sc.id, sc.secret_id, p.name AS site
  FROM site_connections sc
  JOIN sites p ON p.id = sc.site_id
 WHERE sc.id = ?
"""

_SET_CONNECTION_STATUS = "UPDATE site_connections SET status = ?, updated_at = ? WHERE id = ?"

_CONNECTION_BY_SITE_ID = "SELECT id, secret_id FROM site_connections WHERE site_id = ?"

_CONNECTION_LINK = """
SELECT sc.secret_id, sc.site_id, p.name AS site
  FROM site_connections sc
  JOIN sites p ON p.id = sc.site_id
 WHERE sc.id = ?
"""

_INSERT_CONNECTION = (
    "INSERT INTO site_connections"
    " (id, site_id, secret_id, status, updated_at, expires_at, expires_last)"
    " VALUES (?, ?, ?, 'saved', ?, ?, ?)"
)

_UPDATE_CONNECTION = (
    "UPDATE site_connections"
    " SET secret_id = ?, status = 'saved', updated_at = ?, expires_at = ?, expires_last = ?"
    " WHERE id = ?"
)

_USED_NOW = "UPDATE site_connections SET last_used_at = ? WHERE secret_id = ?"

_DELETE_CONNECTION = "DELETE FROM site_connections WHERE id = ?"


class DownloadConnections(DownloadLedger):
    async def list_connections(self) -> list[ConnectionView]:
        now = int(time.time())
        rows = await self._db.fetch_all(_LIST_CONNECTIONS)
        return [
            ConnectionView(
                id=row["id"],
                site=row["site"],
                status=row["status"],
                updated_at=row["updated_at"],
                expires_at=row["expires_at"],
                expires_last=row["expires_last"],
                last_used_at=row["last_used_at"],
                state=cookie_health.state_of(row["status"], row["expires_last"], now),
            )
            for row in rows
        ]

    async def save_connection(
        self,
        *,
        site: str,
        cookie: str,
        master_key: bytes,
        by: str,
        expires_at: int | None = None,
        expires_last: int | None = None,
    ) -> str:
        known = site_catalog.by_site(site)
        named = known.site if known is not None else site.strip()
        site_id = await ensure_site(
            self._db,
            named,
            made=by_user(by),
            address=f"https://{known.hosts[0]}" if known is not None and known.hosts else None,
        )
        secret_id = await self._secrets.seal(cookie.encode("utf-8"), master_key)
        now = int(time.time())
        cookie_health.clear_for_site(site)
        await self._queue.unblock(job_type=DOWNLOAD)

        existing = await self._db.fetch_one(_CONNECTION_BY_SITE_ID, (site_id,))
        subject = Subject(kind="site", id=site_id, name=named)
        if existing is None:
            connection_id = new_id()
            async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
                await connection.execute(
                    _INSERT_CONNECTION,
                    (connection_id, site_id, secret_id, now, expires_at, expires_last),
                )
                await record_event(
                    connection,
                    actor=Actor.user(by),
                    verb="cookies_saved",
                    subject=subject,
                )
            return connection_id

        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            await connection.execute(
                _UPDATE_CONNECTION, (secret_id, now, expires_at, expires_last, existing["id"])
            )
            await record_event(
                connection,
                actor=Actor.user(by),
                verb="cookies_replaced",
                subject=subject,
            )
        if existing["secret_id"] is not None:
            await self._secrets.forget(str(existing["secret_id"]))
        return str(existing["id"])

    async def delete_connection(self, connection_id: str, *, by: str) -> bool:
        row = await self._db.fetch_one(_CONNECTION_LINK, (connection_id,))
        if row is None:
            return False
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            await connection.execute(_DELETE_CONNECTION, (connection_id,))
            await record_event(
                connection,
                actor=Actor.user(by),
                verb="cookies_forgotten",
                subject=Subject(kind="site", id=str(row["site_id"]), name=str(row["site"])),
            )
        if row["secret_id"] is not None:
            await self._secrets.forget(str(row["secret_id"]))
        return True

    async def connection_for_site(self, site: str) -> ConnectionSecret | None:
        row = await self._db.fetch_one(_CONNECTION_BY_SITE, (site,))
        if row is None:
            return None
        return ConnectionSecret(connection_id=row["id"], secret_id=row["secret_id"], site=site)

    async def connection_by_id(self, connection_id: str) -> ConnectionSecret | None:
        row = await self._db.fetch_one(_CONNECTION_BY_ID, (connection_id,))
        if row is None:
            return None
        return ConnectionSecret(
            connection_id=str(row["id"]),
            secret_id=row["secret_id"],
            site=str(row["site"]),
        )

    async def record_login_health(self, site: str, status: str) -> None:
        row = await self._db.fetch_one(_CONNECTION_BY_SITE, (site,))
        if row is None or row["status"] == status:
            return
        await self._say(
            _SET_CONNECTION_STATUS, (status, int(time.time()), row["id"]), About.SETTINGS
        )

    async def open_cookie(self, secret_id: str, master_key: bytes) -> str | None:
        plaintext = await self._secrets.open(secret_id, master_key)
        if plaintext is None:
            return None
        await self._say(_USED_NOW, (int(time.time()), secret_id), About.SETTINGS)
        return plaintext.decode("utf-8", "replace")
