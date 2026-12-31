# SPDX-License-Identifier: AGPL-3.0-or-later
"""A hide of many files, written a page at a time by the press itself, so no other write waits out
the whole of it.

The press's own write flags the thing hidden and leaves its row here, which the triggers read as
"its files are paged" (`visibility_triggers._hiding_large`); every file decided from then on is
decided hidden. The pages then hold back the files still shown, and the press answers after the
last. A hide written any other way holds its files back in its one write. A stop between pages is
finished by the next start before anything is served (`finish_at_start`).
"""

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

#: The hides under way. `asked` tells a hide pressed again after a show from the one before it.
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


#: The steps that hold a thing's files back in the press that hides it, one a kind of thing.
STEP = "hide_"
CREATE_STEP = (
    "CREATE VIEW IF NOT EXISTS visibility_step_<<STEP>> (user_id, <<KIND>>_id)"
    " AS SELECT NULL, NULL WHERE 0"
)


def run(row: str, kind: str, column: str) -> str:
    """The step run for the state row `row`, unless it shows the thing or its press pages it."""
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
    """Whether the hide of the state row `row` is one its press pages."""
    return vt._filled("EXISTS (SELECT 1" + _OF_ROW + ")", ROW=row, KIND=kind, COLUMN=column)


def over(row: str, kind: str, column: str, when: str) -> str:
    """The hide under way of the state row `row` let go where `when` holds."""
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
_STILL_ASKED = "SELECT 1 FROM visibility_hiding" + _THIS_ONE  # noqa: S608 (module constants)
_DONE = "DELETE FROM visibility_hiding" + _THIS_ONE  # noqa: S608 (module constants)

#: Every file each kind of thing reaches, as its hide's trigger reads them.
REACH = {
    kind: members.format(user=":user", object=":object")
    for kind, members in {
        "root": vt._ONE_USER_IN_ROOT.replace("{root}", "{object}"),
        "folder": vt._ONE_USER_UNDER_FOLDER.replace("{folder}", "{object}"),
        **vt._MEMBERS_OF,
    }.items()
}
_FILED = "SELECT 1 FROM <<TABLE>> m WHERE m.asset_id = v.asset_id AND m.<<COLUMN>> = :object"
#: Whether the thing still reaches the file `v`, read from the file: one taken from it since the
#: files were read is not held back. The + keeps a library folder's every copy from being walked.
REACHES = {
    "root": "SELECT 1 FROM asset_locations l WHERE l.asset_id = v.asset_id AND +l.root_id = :object",
    "folder": "SELECT 1 FROM asset_locations l CROSS JOIN folder_ancestry an"
    " ON an.folder_id = l.folder_id AND an.ancestor_id = :object WHERE l.asset_id = v.asset_id",
    "site": "SELECT 1 FROM ("  # noqa: S608 (module constants)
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

# The files left to hold back, in the order their rows are kept in: a page then writes few pages of
# the file.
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
    """The statements that owe `files` to the User's counts and hold them back. `whole` is how many
    the hide holds back in all, which decides how the counts are read while any is owed."""
    owed = visibility_owing.lost("= :user", files, "true", still_theirs=True, taking=whole)
    return (*owed, vt._filled(_CONCEALED, FILES=files))


_HOLD_PAGE = _held_back(_THESE, ":whole")
_HOLD_WHOLE = {
    kind: _held_back(f"SELECT asset_id FROM ({reach})", visibility_owing.JUST_OWED)  # noqa: S608
    for kind, reach in REACH.items()
}
#: The picks a hide's pages could move are left to its end, so a thing of many files is walked once.
_LEAVE_THE_COVERS = "DELETE FROM default_cover_owed"
# At a start, every file of the thing: a stop may have come after the last of them was held back.
_OWE_THE_COVERS = {
    kind: f"INSERT INTO default_cover_owed (asset_id) SELECT asset_id FROM ({reach})"  # noqa: S608
    for kind, reach in REACH.items()
}

#: The first page of files and of covers: grown from there by what each held the writer for.
FIRST_FILES = 50
FIRST_COVERS = 5


@dataclass(frozen=True)
class _Hide:
    """One hide under way."""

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
    """The write of a press that hides a thing from a User, or shows it: every file it reaches is
    held back once this ends, those of a thing of many in pages of their own."""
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
    """Return once the User has no hide under way. The pages run in a task of their own: a press
    given up half way still ends hidden, and two presses of one User share the run."""
    running = _RUNNING.setdefault(database, {})
    while True:
        # Begun before anything is awaited, so a press given up here leaves its pages running.
        task = running.get(user_id)
        if task is None or task.done():
            task = asyncio.create_task(_run(database, user_id), name="visibility.hiding")
            running[user_id] = task
            task.add_done_callback(_ended)
            database.stop_on_close(task)
        await asyncio.shield(task)
        # Pressed after a run it joined had read the User's hides: once more.
        # nosemgrep: sift-no-string-built-sql (module constants)
        if await database.fetch_one(_OF_USER, (user_id,)) is None:
            return


def _ended(task: asyncio.Task[None]) -> None:
    # Taken up again by the User's next hide, or the next start.
    if not task.cancelled() and (failure := task.exception()) is not None:
        log.warning("visibility.hide_stopped", error=repr(failure))


async def _run(database: Database, user_id: str) -> None:
    from sift.kernel.access import visibility_refill

    try:
        # nosemgrep: sift-no-string-built-sql (module constants)
        for row in await database.fetch_all(_OF_USER, (user_id,)):
            # No page of the counts between these: each would add its own hold to the press.
            async with visibility_refill.no_page_runs(database):
                await _finish(database, _Hide(*(str(value) for value in row)))
    finally:
        _RUNNING[database].pop(user_id, None)


async def _finish(database: Database, hide: _Hide) -> None:
    began = time.monotonic()
    # nosemgrep: sift-no-string-built-sql (module constants)
    left = await database.fetch_all(_LEFT_OF[hide.kind], {"user": hide.user, "object": hide.thing})
    pacer, at, pages = PagePacer(FIRST_FILES, most=PRESS_MOST_PAGE, apart=True), 0, 0
    while at < len(left):
        files = [str(row[0]) for row in left[at : at + pacer.size]]
        async with database.write() as connection:
            page_began = time.monotonic()
            # Ended since by a show, a merge or the thing going, whose write decided its files.
            # nosemgrep: sift-no-string-built-sql (module constants)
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
    # nosemgrep: sift-no-string-built-sql (module constants)
    rows = await connection.execute_fetchall(_PAGE_OF[hide.kind], named)
    named["files"] = json.dumps([str(row[0]) for row in rows])
    for statement in (*_HOLD_PAGE, _LEAVE_THE_COVERS):
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(statement, named)


async def _pick_covers(database: Database, hide: _Hide) -> None:
    """The covers the pages moved picked again, and the hide over."""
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
                # nosemgrep: sift-no-string-built-sql (module constants)
                await connection.execute(_DONE, hide.named)
                # Again: a picture fetched before its file's page was given a lasting address.
                announce(await bump_cache_stamp(connection, hide.user), About.LIBRARY)
                return
        pacer.held((time.monotonic() - began) * 1000)


async def finish_at_start(connection: Connection) -> None:
    """Every hide a stop left under way finished, before anything is served: no other write waits
    on a start, so each is written whole."""
    from sift.kernel.cache_stamp import bump_cache_stamp

    for row in list(await connection.execute_fetchall(_UNDER_WAY)):
        hide = _Hide(*(str(value) for value in row))
        for statement in (*_HOLD_WHOLE[hide.kind], _OWE_THE_COVERS[hide.kind], _DONE):
            # nosemgrep: sift-no-string-built-sql (module constants)
            await connection.execute(statement, hide.named)
        await bump_cache_stamp(connection, hide.user)
        log.info("visibility.hide_finished", kind=hide.kind)
