# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
import weakref
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sift.kernel.access import visibility_owing
from sift.kernel.access import visibility_tables as vt
from sift.kernel.access.visibility_verdict import _FILE_SITES
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PRESS_MOST_PAGE, PagePacer
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger

log = get_logger("sift.kernel.access.visibility")

CREATE = """
CREATE TABLE IF NOT EXISTS visibility_hiding (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind      TEXT NOT NULL,
  object_id TEXT NOT NULL,
  asked     TEXT NOT NULL,
  PRIMARY KEY (user_id, kind, object_id)
) WITHOUT ROWID
"""
CLEAR = "DELETE FROM visibility_hiding"

_OF_ROW = (
    " FROM visibility_hiding WHERE user_id = <<ROW>>.user_id AND kind = '<<KIND>>'"
    " AND object_id = <<ROW>>.<<COLUMN>>"
)


STEP = "hide_"
CREATE_STEP = (
    "CREATE VIEW IF NOT EXISTS visibility_step_<<STEP>> (user_id, <<KIND>>_id)"
    " AS SELECT NULL, NULL WHERE 0"
)


def run(row: str, kind: str, column: str) -> str:
    return vt._filled(
        "INSERT INTO visibility_step_<<STEP>><<KIND>> (user_id, <<COLUMN>>)"
        " SELECT <<ROW>>.user_id, <<ROW>>.<<COLUMN>> WHERE <<ROW>>.hidden = 1 AND NOT <<PAGED>>",
        PAGED=paged(row, kind, column),
        STEP=STEP,
        KIND=kind,
        COLUMN=column,
        ROW=row,
    )


def paged(row: str, kind: str, column: str) -> str:
    return vt._filled("EXISTS (SELECT 1" + _OF_ROW + ")", ROW=row, KIND=kind, COLUMN=column)


def over(row: str, kind: str, column: str, when: str) -> str:
    return vt._filled(
        "DELETE" + _OF_ROW + " AND <<WHEN>>", ROW=row, KIND=kind, COLUMN=column, WHEN=when
    )


_ASK = (
    "INSERT INTO visibility_hiding (user_id, kind, object_id, asked) VALUES (?, ?, ?, ?)"
    " ON CONFLICT DO NOTHING"
)
_UNDER_WAY = "SELECT user_id, kind, object_id, asked FROM visibility_hiding"
_OF_USER = _UNDER_WAY + " WHERE user_id = ?"
_THIS_ONE = " WHERE user_id = :user AND kind = :kind AND object_id = :object AND asked = :asked"
_STILL_ASKED = "SELECT 1 FROM visibility_hiding" + _THIS_ONE  # noqa: S608
_DONE = "DELETE FROM visibility_hiding" + _THIS_ONE  # noqa: S608

REACH = {
    kind: members.format(user=":user", object=":object")
    for kind, members in {
        "root": vt._ONE_USER_IN_ROOT.replace("{root}", "{object}"),
        "folder": vt._ONE_USER_UNDER_FOLDER.replace("{folder}", "{object}"),
        **vt._MEMBERS_OF,
    }.items()
}
_FILED = "SELECT 1 FROM <<TABLE>> m WHERE m.asset_id = v.asset_id AND m.<<COLUMN>> = :object"
REACHES = {
    "root": "SELECT 1 FROM asset_locations l WHERE l.asset_id = v.asset_id AND +l.root_id = :object",
    "folder": "SELECT 1 FROM asset_locations l CROSS JOIN folder_ancestry an"
    " ON an.folder_id = l.folder_id AND an.ancestor_id = :object WHERE l.asset_id = v.asset_id",
    "site": "SELECT 1 FROM ("  # noqa: S608
    + _FILE_SITES.replace("p.asset_id", "v.asset_id")
    + ") up WHERE up.site_id = :object",
    **{
        kind: vt._filled(_FILED, TABLE=table, COLUMN=column)
        for kind, table, column in (
            ("tag", "asset_tags", "tag_id"),
            ("person", "asset_people", "person_id"),
            ("collection", "collection_items", "collection_id"),
            ("photo_set", "photo_set_items", "photo_set_id"),
            ("song", "song_files", "song_id"),
        )
    },
}

_LEFT = (
    "SELECT v.asset_id FROM (<<REACH>>) r CROSS JOIN viewer_assets v"
    " ON v.user_id = :user AND v.asset_id = r.asset_id WHERE v.concealed = 0 ORDER BY v.asset_id"
)
_PAGE = (
    "SELECT v.asset_id FROM json_each(:files) j CROSS JOIN viewer_assets v"
    " ON v.user_id = :user AND v.asset_id = j.value WHERE v.concealed = 0 AND EXISTS (<<REACHES>>)"
)
_LEFT_OF = {kind: vt._filled(_LEFT, REACH=reach) for kind, reach in REACH.items()}
_PAGE_OF = {kind: vt._filled(_PAGE, REACHES=reaches) for kind, reaches in REACHES.items()}
_THESE = "SELECT value FROM json_each(:files)"
_CONCEALED = (
    "UPDATE viewer_assets SET concealed = 1"
    " WHERE user_id = :user AND concealed = 0 AND asset_id IN (<<FILES>>)"
)


def _held_back(files: str, whole: str) -> tuple[str, ...]:
    owed = visibility_owing.lost("= :user", files, "true", still_theirs=True, taking=whole)
    return (*owed, vt._filled(_CONCEALED, FILES=files))


_HOLD_PAGE = _held_back(_THESE, ":whole")
_HOLD_WHOLE = {
    kind: _held_back(f"SELECT asset_id FROM ({reach})", visibility_owing.JUST_OWED)  # noqa: S608
    for kind, reach in REACH.items()
}
_LEAVE_THE_COVERS = "DELETE FROM default_cover_owed"
_OWE_THE_COVERS = {
    kind: f"INSERT INTO default_cover_owed (asset_id) SELECT asset_id FROM ({reach})"  # noqa: S608
    for kind, reach in REACH.items()
}

FIRST_FILES = 50
FIRST_COVERS = 5


@dataclass(frozen=True)
class _Hide:
    user: str
    kind: str
    thing: str
    asked: str

    @property
    def named(self) -> dict[str, object]:
        return {"user": self.user, "kind": self.kind, "object": self.thing, "asked": self.asked}


@asynccontextmanager
async def pressed(
    database: Database, user_id: str, kind: str, object_id: str, *, hidden: bool
) -> AsyncIterator[Connection]:
    async with database.write() as connection:
        if hidden:
            await connection.execute(_ASK, (user_id, kind, object_id, new_id()))
        yield connection
    if hidden:
        await finish_hides(database, user_id)


_RUNNING: weakref.WeakKeyDictionary[Database, dict[str, asyncio.Task[None]]] = (
    weakref.WeakKeyDictionary()
)


async def finish_hides(database: Database, user_id: str) -> None:
    running = _RUNNING.setdefault(database, {})
    while True:
        task = running.get(user_id)
        if task is None or task.done():
            task = asyncio.create_task(_run(database, user_id), name="visibility.hiding")
            running[user_id] = task
            task.add_done_callback(_ended)
            database.stop_on_close(task)
        await asyncio.shield(task)
        # nosemgrep: sift-no-string-built-sql
        if await database.fetch_one(_OF_USER, (user_id,)) is None:
            return


def _ended(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and (failure := task.exception()) is not None:
        log.warning("visibility.hide_stopped", error=repr(failure))


async def _run(database: Database, user_id: str) -> None:
    from sift.kernel.access import visibility_refill

    try:
        # nosemgrep: sift-no-string-built-sql
        for row in await database.fetch_all(_OF_USER, (user_id,)):
            async with visibility_refill.no_page_runs(database):
                await _finish(database, _Hide(*(str(value) for value in row)))
    finally:
        _RUNNING[database].pop(user_id, None)


async def _finish(database: Database, hide: _Hide) -> None:
    began = time.monotonic()
    # nosemgrep: sift-no-string-built-sql
    left = await database.fetch_all(_LEFT_OF[hide.kind], {"user": hide.user, "object": hide.thing})
    pacer, at, pages = PagePacer(FIRST_FILES, most=PRESS_MOST_PAGE, apart=True), 0, 0
    while at < len(left):
        files = [str(row[0]) for row in left[at : at + pacer.size]]
        async with database.write() as connection:
            page_began = time.monotonic()
            # nosemgrep: sift-no-string-built-sql
            if not await connection.execute_fetchall(_STILL_ASKED, hide.named):
                break
            await _hold_back(connection, hide, files, len(left))
        pacer.held((time.monotonic() - page_began) * 1000, carried=len(files))
        at, pages = at + len(files), pages + 1
    await _pick_covers(database, hide)
    ms = round((time.monotonic() - began) * 1000)
    log.info("visibility.hidden", kind=hide.kind, files=at, of=len(left), pages=pages, ms=ms)


async def _hold_back(connection: Connection, hide: _Hide, files: Sequence[str], whole: int) -> None:
    named = {**hide.named, "files": json.dumps(files), "whole": whole}
    # nosemgrep: sift-no-string-built-sql
    rows = await connection.execute_fetchall(_PAGE_OF[hide.kind], named)
    named["files"] = json.dumps([str(row[0]) for row in rows])
    for statement in (*_HOLD_PAGE, _LEAVE_THE_COVERS):
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(statement, named)


async def _pick_covers(database: Database, hide: _Hide) -> None:
    from sift.kernel.access import default_covers
    from sift.kernel.cache_stamp import bump_cache_stamp
    from sift.kernel.changes import About, announce

    due = await default_covers.due(database)
    pacer = PagePacer(FIRST_COVERS, most=PRESS_MOST_PAGE, apart=True)
    while True:
        page, due = due[: pacer.size], due[pacer.size :]
        async with database.write() as connection:
            began = time.monotonic()
            await default_covers.pick_these(connection, page)
            if not due:
                # nosemgrep: sift-no-string-built-sql
                await connection.execute(_DONE, hide.named)
                announce(await bump_cache_stamp(connection, hide.user), About.LIBRARY)
                return
        pacer.held((time.monotonic() - began) * 1000)


async def finish_at_start(connection: Connection) -> None:
    from sift.kernel.cache_stamp import bump_cache_stamp

    for row in list(await connection.execute_fetchall(_UNDER_WAY)):
        hide = _Hide(*(str(value) for value in row))
        for statement in (*_HOLD_WHOLE[hide.kind], _OWE_THE_COVERS[hide.kind], _DONE):
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(statement, hide.named)
        await bump_cache_stamp(connection, hide.user)
        log.info("visibility.hide_finished", kind=hide.kind)
