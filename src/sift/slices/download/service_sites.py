# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from sift.kernel.access.sites import site_for_key_on, site_names_for_keys_on
from sift.kernel.db import Connection
from sift.kernel.jobs import UNLOCK_WAIT
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.sorting import sort_key
from sift.kernel.vocabulary import VIA_DOWNLOAD, Subject
from sift.slices.download.art import creator_scope
from sift.slices.download.service_views import (
    _TERMINAL_LEDGER_STATES,
    SiteCount,
)
from sift.slices.download.sources.hosts import source_host
from sift.slices.download.sources.normalize import without_signature
from sift.slices.download.sources.registry import classify, match_site, site_key
from sift.slices.download.sources.sites import catalog as site_catalog

_SITE_ROW_BY_NAME = "SELECT id, name FROM sites WHERE name = ? COLLATE NOCASE"

_HOSTS_WAITING = """
SELECT lower(CASE WHEN instr(d.url, '://') = 0 THEN ''
         ELSE substr(substr(d.url, instr(d.url, '://') + 3), 1,
              instr(replace(replace(substr(d.url, instr(d.url, '://') + 3), '?', '/'), '#', '/')
                    || '/', '/') - 1)
       END) AS host,
       COUNT(*) AS n
  FROM jobs j
  JOIN downloads d ON d.job_id = j.id
 WHERE j.state = 'blocked'
   AND d.hidden_at IS NULL
   AND (j.error IS NULL OR substr(j.error, 1, ?) <> ?)
 GROUP BY 1
"""


@dataclass(frozen=True, slots=True)
class SiteWaiting:
    key: str
    name: str
    downloads: int


async def sites_waiting_on(connection: Connection) -> list[SiteWaiting]:
    rows = await connection.execute_fetchall(_HOSTS_WAITING, (len(UNLOCK_WAIT), UNLOCK_WAIT))
    held: dict[str, int] = {}
    known: dict[str, str] = {}
    for row in rows:
        address = f"https://{row['host']}/"
        key, name = site_key(address), _site_named(str(row["host"]))
        if key is None or name is None:
            continue
        known[key] = name
        held[key] = held.get(key, 0) + int(row["n"])
    called = await site_names_for_keys_on(connection, sorted(held))
    waiting = [SiteWaiting(key, called.get(key, known[key]), many) for key, many in held.items()]
    return sorted(waiting, key=lambda one: (-one.downloads, sort_key(one.name)))


def _flag(chosen: bool | None) -> int | None:
    return None if chosen is None else int(chosen)


def _choice(stored: object) -> bool | None:
    if stored == 1:
        return True
    if stored == 0:
        return False
    return None


def _shown_url(url: str | None) -> str | None:
    if not url:
        return None
    shortened = without_signature(str(url))
    return shortened if shortened != url else None


def _site_of(url: str | None) -> str | None:
    if not url:
        return None
    record = match_site(str(url))
    return record.key if record is not None else None


def site_home_of(url: str | None) -> str | None:
    if not url:
        return None
    record = site_catalog.match(str(url))
    if record is not None and record.hosts:
        return f"https://{record.hosts[0]}"
    host = source_host(str(url)).removeprefix("www.")
    return f"https://{host}" if "." in host else None


def _by_site(by_host: Mapping[str, int]) -> list[SiteCount]:
    sites: dict[str, int] = {}
    for host, many in by_host.items():
        name = _site_named(host)
        if name:
            sites[name] = sites.get(name, 0) + many
    return [
        SiteCount(name=name, count=many)
        for name, many in sorted(sites.items(), key=lambda one: sort_key(one[0]))
    ]


def site_name_of(url: str | None) -> str | None:
    if not url:
        return None
    record = match_site(str(url))
    return record.site if record is not None else classify(str(url)).site


@lru_cache(maxsize=4096)
def _site_named(host: str) -> str | None:
    if not host:
        return None
    return site_name_of(f"https://{host}/")


def _creator_scope_of(url: str | None, username: str | None) -> str | None:
    if not url or not username:
        return None
    record = match_site(str(url))
    if record is None or record.profile_url is None or not record.username_is_a_person:
        return None
    return creator_scope(record.key, username)


def _subject_of(row: Any) -> Subject:
    if row["asset_id"] is not None:
        return Subject(kind="asset", id=str(row["asset_id"]), name=row["filename"])
    name = row["filename"] or _shown_url(row["url"]) or row["url"]
    return Subject(kind="download", id=str(row["id"]), name=None if name is None else str(name))


async def _record_outcome(
    connection: Connection,
    *,
    row: Any,
    landed: str | None = None,
    name: str | None = None,
    code: str | None = None,
) -> None:
    filed = await _site_filed_on(connection, row["url"], site_name_of(row["url"]))
    site_id, site_name = filed if filed is not None else (None, None)
    site = (Subject(kind="site", id=site_id, name=site_name),) if site_id and site_name else ()
    if landed is not None:
        about: Subject = Subject(kind="asset", id=landed, name=name or row["filename"])
        payload = {"site": _site_of(row["url"]), "url": _shown_url(row["url"])}
        verb = "downloaded"
    else:
        shown = name or row["filename"] or _shown_url(row["url"]) or row["url"]
        about = Subject(
            kind="download", id=str(row["id"]), name=None if shown is None else str(shown)
        )
        payload = {"code": code}
        verb = "download_failed"
    asked_by = _requested_by(row) if landed is not None else None
    await record_event(
        connection,
        actor=Actor.sift(VIA_DOWNLOAD) if asked_by is None else Actor.user(asked_by),
        verb=verb,
        subject=(about, *site),
        object=None if site_id is None else Object(kind="site", id=site_id, name=site_name),
        payload=json.dumps(payload),
    )


async def _site_filed_on(
    connection: Connection, url: str | None, name: str | None
) -> tuple[str, str] | None:
    key = site_key(str(url)) if url else None
    if key is not None:
        filed = await site_for_key_on(connection, key)
        if filed is not None:
            return filed
    if name:
        found = list(await connection.execute_fetchall(_SITE_ROW_BY_NAME, (name,)))
        if found:
            return str(found[0]["id"]), str(found[0]["name"])
    return None


def _requested_by(row: Any) -> str | None:
    value = row["requested_by"]
    return None if value is None else str(value)


def _display_status(ledger_state: str, job_state: str | None) -> str:
    if job_state == "blocked":
        return "blocked"
    if job_state == "paused":
        return "paused"
    if job_state == "failed" and ledger_state not in _TERMINAL_LEDGER_STATES:
        return "failed"
    return ledger_state
