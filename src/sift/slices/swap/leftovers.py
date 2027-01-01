# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from sift.kernel import lanes
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.long_paths import stat_whole
from sift.kernel.vocabulary import VIA_SWAP, Subject
from sift.slices.swap.handshake import PASTED_FIELD, SwapRefused
from sift.slices.swap.store import LiveJob, SessionStore

log = get_logger(__name__)

UNDO_CALLS_OFF = "the undo of a Swap is removing this task's file"

JOINED_TOKENS_KEPT = 64

JOINED_BEFORE = (
    "You already used this token, and that Swap has ended. Ask the other person for a new one."
)


class JoinedTokens:
    def __init__(self) -> None:
        self._kept: dict[bytes, None] = {}

    @staticmethod
    def digest(secret: bytes) -> bytes:
        return hashlib.sha256(b"sift-swap-joined" + secret).digest()

    def add(self, secret: bytes) -> None:
        self._kept[self.digest(secret)] = None
        while len(self._kept) > JOINED_TOKENS_KEPT:
            self._kept.pop(next(iter(self._kept)))

    def __contains__(self, secret: object) -> bool:
        return isinstance(secret, bytes) and self.digest(secret) in self._kept

    def __len__(self) -> int:
        return len(self._kept)

    def refuse_again(self, secret: bytes) -> None:
        if secret in self:
            log.info("swap.token_of_an_ended_swap")
            raise SwapRefused(JOINED_BEFORE, field=PASTED_FIELD)


async def release_files(
    store: SessionStore, jobs: Any, asset_ids: Sequence[str], kept: dict[str, list[LiveJob]]
) -> int:
    cancel = getattr(jobs, "cancel", None)
    if cancel is None:
        return 0
    called_off = 0
    for job in await store.live_jobs_on(asset_ids):
        with contextlib.suppress(Exception):
            if await cancel(job.id, why=UNDO_CALLS_OFF):
                called_off += 1
                kept.setdefault(job.asset_id, []).append(job)
    if called_off:
        log.info("swap.undo_called_off", jobs=called_off)
    return called_off


async def queue_again(
    jobs: Any, kept: dict[str, list[LiveJob]], stayed: Sequence[str], asked: Sequence[str]
) -> int:
    again = 0
    staying = set(stayed)
    for asset_id in dict.fromkeys([*asked, *stayed]):
        for job in kept.pop(asset_id, []):
            if asset_id not in staying:
                continue
            try:
                await jobs.enqueue(
                    job.type,
                    job.payload,
                    priority=job.priority,
                    max_attempts=job.max_attempts,
                    dedupe=True,
                )
                again += 1
            except Exception as error:
                log.warning("swap.undo_requeue_failed", job=job.type, error=type(error).__name__)
    if again:
        log.info("swap.undo_queued_again", jobs=again)
    return again


async def clear_staged(
    store: SessionStore,
    session_id: str,
    is_ours: Callable[[str | None], bool],
    remove: Callable[[Path], None],
) -> int:
    cleared = 0
    for manifest in await store.manifests_of(session_id):
        if await asyncio.to_thread(is_ours, manifest.staged_path):
            await asyncio.to_thread(remove, Path(str(manifest.staged_path)))
        await store.drop_manifest(session_id, manifest.file_key)
        cleared += 1
    return cleared


_INTEND = (
    "INSERT INTO swap_landings (session_id, file_key, folder_id, name, identity, size, started_at)"
    " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(session_id, file_key) DO UPDATE SET"
    " folder_id = excluded.folder_id, name = excluded.name, identity = excluded.identity,"
    " size = excluded.size, started_at = excluded.started_at"
)
_FINISH = "DELETE FROM swap_landings WHERE session_id = ? AND file_key = ?"
_LEFT = (
    "SELECT l.session_id, l.file_key, l.folder_id, l.name, l.identity, l.size, s.peer_device"
    " FROM swap_landings l JOIN swap_sessions s ON s.id = l.session_id"
    " WHERE s.state IN ('done', 'ended', 'failed') ORDER BY l.session_id, l.file_key"
)
_IN_FOLDER = (
    "SELECT l.asset_id AS asset_id, l.filename AS filename, l.rel_path AS rel_path,"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " r.abs_path AS abs_path FROM asset_locations l"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " JOIN library_roots r ON r.id = l.root_id"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE l.folder_id = ? AND l.archive_rel_path IS NULL ORDER BY l.filename"
)


def identity_of(path: Path) -> tuple[str, int]:
    from sift.kernel.content.hashing import _identity_settled

    size = stat_whole(path).st_size
    return _identity_settled(path, size), size


async def intend(
    database: Database, session_id: str, file_key: str, folder_id: str, landing: Path
) -> None:
    identity, size = await asyncio.to_thread(identity_of, landing)
    await database.execute(
        _INTEND,
        (session_id, file_key, folder_id, landing.name, identity, size, int(time.time())),
    )


async def finish_on(connection: Connection, session_id: str, file_key: str) -> None:
    await connection.execute(_FINISH, (session_id, file_key))


def _named(filename: str, name: str) -> bool:
    stem, suffix = os.path.splitext(name)
    return (
        filename == name
        or re.fullmatch(rf"{re.escape(stem)}-\d+{re.escape(suffix)}", filename) is not None
    )


def _proved(path: Path, identity: str, size: int) -> bool:
    from sift.kernel.content.hashing import FileStillChanging

    try:
        return identity_of(path) == (identity, size)
    except (OSError, FileStillChanging):
        return False


async def repair_landings(database: Database) -> int:
    claimed = 0
    for left in await database.fetch_all(_LEFT, ()):
        session_id, key = str(left["session_id"]), str(left["file_key"])
        found: str | None = None
        unanswered = False
        for one in await database.fetch_all(_IN_FOLDER, (str(left["folder_id"]),)):
            if not _named(str(one["filename"]), str(left["name"])):
                continue
            path = Path(str(one["abs_path"])) / str(one["rel_path"])
            proved = partial(_proved, path, str(left["identity"]), int(left["size"]))
            try:
                if await lanes.read(path, proved):
                    found = str(one["asset_id"])
                    break
            except lanes.StoppedAnswering:
                unanswered = True
        if unanswered and found is None:
            continue
        async with telling(database, EVERY_ADMIN, About.LIBRARY) as connection:
            if found is not None:
                await record_event(
                    connection,
                    actor=Actor.sift(VIA_SWAP),
                    verb="added",
                    subject=Subject(kind="asset", id=found),
                    payload=json.dumps({"device": left["peer_device"], "session": session_id[-8:]}),
                )
                claimed += 1
            await connection.execute(_FINISH, (session_id, key))
        log.info("swap.landing_repaired", swap=session_id[-8:], claimed=found is not None)
    return claimed
