# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which presses hold an act each guest may be told of by its files, kept as the record and what a
guest may see change, so App History's page for a guest reads them and never asks of every press.

A press is kept by its newest such act. That act is asked again when it or a file it names changes,
and only then are older ones looked through, so nothing here is counted and nothing can drift. What
changed is owed: settled by the write that changed it, or, where that was much, behind it a page per
write. A reader with anything owed asks the vault as if nothing were kept, so these are never late.

What a guest's own Hidden and other guests' collections hold back by name is few, and read as it is.
"""

from __future__ import annotations

import asyncio
import json
import weakref
from collections.abc import Sequence
from typing import Final

from sift.kernel import foreground
from sift.kernel.access import tables_held, visibility_refill
from sift.kernel.access.history_held_presses import in_pages
from sift.kernel.db import Connection, Database, after_boot, after_commit, before_commit
from sift.kernel.db_base import OperationalError
from sift.kernel.sql_splice import splice

#: The `user_id` of a press with an act that names no file: every guest's, and kept once.
EVERY_GUEST: Final = ""

# `act_id`, of the moment `at`: the newest act in sight (`sure` 1), or the one every newer act of the
# press was found out of sight down to, the rest still to be looked through (0).
# A press's `verb`, `queue` and `under` are one act's, and say of every act what the feed narrows on.
TABLES: Final = (
    """CREATE TABLE IF NOT EXISTS workbench_seen_presses (
  user_id  TEXT NOT NULL,
  press_id TEXT NOT NULL,
  act_id   TEXT NOT NULL,
  at       INTEGER NOT NULL,
  sure     INTEGER NOT NULL,
  verb     TEXT,
  queue    TEXT,
  under    TEXT,
  PRIMARY KEY (press_id, user_id)
) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS ix_workbench_seen_presses_user"
    " ON workbench_seen_presses(user_id, under, verb, queue)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_seen_presses_unsure"
    " ON workbench_seen_presses(user_id) WHERE sure = 0",
    """CREATE TABLE IF NOT EXISTS workbench_seen_owed (
  user_id TEXT NOT NULL,
  file_id TEXT NOT NULL,
  PRIMARY KEY (user_id, file_id)
) WITHOUT ROWID""",
    "CREATE TABLE IF NOT EXISTS workbench_seen_acts (act_id TEXT PRIMARY KEY) WITHOUT ROWID",
    # How far down the record a first count has come, while one runs.
    "CREATE TABLE IF NOT EXISTS workbench_seen_build (at INTEGER NOT NULL, act_id TEXT NOT NULL)",
)

#: Whether what is kept answers for the guest `:viewer`.
SEEN_ANSWERS: Final = splice(
    """(NOT EXISTS (SELECT 1 FROM workbench_seen_owed WHERE user_id = :viewer)
     AND NOT EXISTS (SELECT 1 FROM workbench_seen_acts)
     AND NOT EXISTS (SELECT 1 FROM workbench_seen_build)
     AND NOT EXISTS (SELECT 1 FROM workbench_seen_presses INDEXED BY ix_workbench_seen_presses_unsure
                      WHERE user_id IN ('{{EVERY}}', :viewer) AND sure = 0)
     AND NOT EXISTS (SELECT 1 FROM workbench_press_totals WHERE whole = 0))""",
    EVERY=EVERY_GUEST,
)

# Whether the act `d` names no file the guest `{{U}}` may not see, or, of an act on many files, one
# they may: what `history_events.NOTHING_HIDDEN` asks of files for a guest with Hidden shut.
_IN_SIGHT = """(CASE WHEN d.touched IS NULL THEN NOT EXISTS (
        SELECT 1 FROM workbench_decision_subjects f
         WHERE f.decision_id = d.id AND f.kind = 'asset'
           AND NOT EXISTS (SELECT 1 FROM viewer_assets v
                            WHERE v.user_id = {{U}} AND v.asset_id = f.subject_id AND v.concealed = 0))
      ELSE NOT EXISTS (SELECT 1 FROM workbench_decision_subjects f
                        WHERE f.decision_id = d.id AND f.kind = 'asset')
        OR EXISTS (SELECT 1 FROM workbench_decision_subjects f
                    CROSS JOIN viewer_assets v
                       ON v.user_id = {{U}} AND v.asset_id = f.subject_id AND v.concealed = 0
                    WHERE f.decision_id = d.id AND f.kind = 'asset') END
     AND (d.object_kind IS NOT 'asset'
          OR EXISTS (SELECT 1 FROM viewer_assets v
                      WHERE v.user_id = {{U}} AND v.asset_id = d.object_id AND v.concealed = 0)))"""

_ONCE = " ON CONFLICT DO NOTHING"


def _owe_act(act: str) -> str:
    return (
        "INSERT INTO workbench_seen_acts (act_id)"  # noqa: S608
        f" SELECT id FROM workbench_decisions WHERE id = {act}{_ONCE}"
    )


_NOT_BY_IT = (
    "UPDATE workbench_seen_presses SET sure = 0"
    " WHERE press_id = OLD.press_id AND act_id = OLD.id AND sure = 1"
)


def _owe_file(row: str) -> str:
    return (
        "INSERT INTO workbench_seen_owed (user_id, file_id)"  # noqa: S608
        f" SELECT id, {row}.asset_id FROM users WHERE id = {row}.user_id AND role <> 'admin'{_ONCE}"
    )


TRIGGERS: Final[dict[str, str]] = {
    name: f"CREATE TRIGGER {name} {when} BEGIN {body}; END"
    for name, when, body in (
        (
            "workbench_seen_labelled",
            "AFTER UPDATE OF press_id ON workbench_decisions",
            f"{_NOT_BY_IT}; {_owe_act('NEW.id')}",
        ),
        (
            "workbench_seen_act_changes",
            "AFTER UPDATE OF decided_at, touched, object_kind, object_id ON workbench_decisions"
            " WHEN OLD.decided_at <> NEW.decided_at OR (OLD.touched IS NULL) <> (NEW.touched IS NULL)"
            " OR OLD.object_kind IS NOT NEW.object_kind OR OLD.object_id IS NOT NEW.object_id",
            f"{_NOT_BY_IT}; {_owe_act('NEW.id')}",
        ),
        (
            "workbench_seen_act_said",
            "AFTER UPDATE OF verb, queue, under ON workbench_decisions",
            "UPDATE workbench_seen_presses SET verb = NEW.verb, queue = NEW.queue, under = NEW.under"
            " WHERE press_id = NEW.press_id",
        ),
        ("workbench_seen_act_goes", "AFTER DELETE ON workbench_decisions", _NOT_BY_IT),
        (
            "workbench_seen_file_named",
            "AFTER INSERT ON workbench_decision_subjects WHEN NEW.kind = 'asset'",
            _owe_act("NEW.decision_id"),
        ),
        (
            "workbench_seen_file_changes",
            "AFTER UPDATE ON workbench_decision_subjects"
            " WHEN OLD.kind = 'asset' OR NEW.kind = 'asset'",
            f"{_owe_act('OLD.decision_id')}; {_owe_act('NEW.decision_id')}",
        ),
        (
            "workbench_seen_file_unnamed",
            "AFTER DELETE ON workbench_decision_subjects WHEN OLD.kind = 'asset'",
            _owe_act("OLD.decision_id"),
        ),
        # A row put in place of another says nothing of the one it took: asked again whatever it is.
        ("workbench_seen_row_in", "AFTER INSERT ON viewer_assets", _owe_file("NEW")),
        (
            "workbench_seen_row_out",
            "AFTER DELETE ON viewer_assets WHEN OLD.concealed = 0",
            _owe_file("OLD"),
        ),
        (
            "workbench_seen_row_turns",
            "AFTER UPDATE OF concealed ON viewer_assets WHEN OLD.concealed <> NEW.concealed",
            _owe_file("NEW"),
        ),
        (
            "workbench_seen_user_goes",
            "AFTER DELETE ON users",
            "DELETE FROM workbench_seen_presses WHERE user_id = OLD.id;"
            " DELETE FROM workbench_seen_owed WHERE user_id = OLD.id",
        ),
    )
}

# --- acts asked again ---

_GUESTS = "SELECT id FROM users WHERE role <> 'admin'"
# The presses kept by one of the acts `:acts` that is no longer in sight: to be looked through.
_OUT_OF_SIGHT = splice(
    """UPDATE workbench_seen_presses SET sure = 0
 WHERE (press_id, user_id) IN (
       SELECT r.press_id, r.user_id FROM json_each(:acts) a
        CROSS JOIN workbench_decisions d ON d.id = a.value
        CROSS JOIN json_each(:users) u
        CROSS JOIN workbench_seen_presses r
           ON r.press_id = d.press_id AND r.user_id = u.value AND r.act_id = d.id
        WHERE r.sure = 1 AND NOT {{IN_SIGHT}})""",
    IN_SIGHT=splice(_IN_SIGHT, U="u.value"),
)
# The presses one of them keeps from here on: the newest in sight, where none newer keeps it.
_INTO_SIGHT = splice(
    """INSERT INTO workbench_seen_presses (user_id, press_id, act_id, at, sure, verb, queue, under)
SELECT u.value, d.press_id, d.id, d.decided_at, 1, d.verb, d.queue, d.under
  FROM json_each(:acts) a
 CROSS JOIN workbench_decisions d ON d.id = a.value
 CROSS JOIN json_each(:users) u
 WHERE d.press_id IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM workbench_seen_presses r
                    WHERE r.press_id = d.press_id AND r.user_id = '{{EVERY}}' AND u.value <> '{{EVERY}}')
   AND NOT EXISTS (SELECT 1 FROM workbench_seen_presses r
                    WHERE r.press_id = d.press_id AND r.user_id = u.value AND r.sure = 1
                      AND (r.at, r.act_id) >= (d.decided_at, d.id))
   AND {{IN_SIGHT}}
 ORDER BY d.decided_at DESC, d.id DESC
    ON CONFLICT DO UPDATE SET act_id = excluded.act_id, at = excluded.at, sure = 1,
       verb = excluded.verb, queue = excluded.queue, under = excluded.under
     WHERE (excluded.at, excluded.act_id) >= (at, act_id)""",
    EVERY=EVERY_GUEST,
    IN_SIGHT=splice(_IN_SIGHT, U="u.value"),
)
# A press every guest is told of is kept once.
_KEPT_ONCE = splice(
    """DELETE FROM workbench_seen_presses
 WHERE user_id <> '{{EVERY}}' AND press_id IN (
       SELECT r.press_id FROM json_each(:acts) a
        CROSS JOIN workbench_decisions d ON d.id = a.value
        CROSS JOIN workbench_seen_presses r
           ON r.press_id = d.press_id AND r.user_id = '{{EVERY}}')""",
    EVERY=EVERY_GUEST,
)
_NAMING = """
SELECT s.decision_id AS id FROM json_each(:files) f
 CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = f.value
UNION
SELECT o.id FROM json_each(:files) f
 CROSS JOIN workbench_decisions o INDEXED BY ix_workbench_object
    ON o.object_kind = 'asset' AND o.object_id = f.value
"""
_FILES = "SELECT user_id, file_id FROM workbench_seen_owed ORDER BY user_id, file_id LIMIT ?"
_FILES_PAID = (
    "DELETE FROM workbench_seen_owed"
    " WHERE user_id = :user AND file_id IN (SELECT value FROM json_each(:files))"
)
_ACTS = "SELECT act_id FROM workbench_seen_acts ORDER BY act_id LIMIT ?"
_ACTS_PAID = "DELETE FROM workbench_seen_acts WHERE act_id IN (SELECT value FROM json_each(?))"

# --- presses looked through ---

# The next presses to look through, each with its newest act in sight among the next `:acts` of it,
# and the act to go on from where there is none and there are more.
_LOOKED = splice(
    """WITH unsure AS MATERIALIZED (
  SELECT r.user_id AS user_id, r.press_id AS press_id, r.at AS at, r.act_id AS act_id,
         (SELECT json_array(x.decided_at, x.id) FROM workbench_decisions x
           WHERE x.press_id = r.press_id AND (x.decided_at, x.id) <= (r.at, r.act_id)
           ORDER BY x.decided_at DESC, x.id DESC LIMIT 1 OFFSET :acts) AS after
    FROM workbench_seen_presses r INDEXED BY ix_workbench_seen_presses_unsure
   WHERE r.sure = 0 LIMIT :presses
)
SELECT r.user_id AS user_id, r.press_id AS press_id, r.after AS after,
       (SELECT json_array(d.decided_at, d.id) FROM workbench_decisions d
         WHERE d.press_id = r.press_id AND (d.decided_at, d.id) <= (r.at, r.act_id)
           AND (d.decided_at, d.id) > (COALESCE(json_extract(r.after, '$[0]'), -1),
                                       COALESCE(json_extract(r.after, '$[1]'), ''))
           AND {{IN_SIGHT}}
         ORDER BY d.decided_at DESC, d.id DESC LIMIT 1) AS found
  FROM unsure r
""",
    IN_SIGHT=splice(_IN_SIGHT, U="r.user_id"),
)
_UNSURE = """
SELECT 1 FROM workbench_seen_presses INDEXED BY ix_workbench_seen_presses_unsure
 WHERE sure = 0 LIMIT ?
"""
_LOOKED_TO = """
UPDATE workbench_seen_presses SET sure = l.sure, at = l.at, act_id = l.act_id
  FROM (SELECT json_extract(value, '$[0]') AS user_id, json_extract(value, '$[1]') AS press_id,
               json_extract(value, '$[2]') AS sure, json_extract(value, '$[3]') AS at,
               json_extract(value, '$[4]') AS act_id FROM json_each(?)) l
 WHERE workbench_seen_presses.press_id = l.press_id AND workbench_seen_presses.user_id = l.user_id
"""
_NONE_IN_SIGHT = """
DELETE FROM workbench_seen_presses WHERE (press_id, user_id) IN (
       SELECT json_extract(value, '$[1]'), json_extract(value, '$[0]') FROM json_each(?))
"""
# Of the presses every guest was told of and is no more: looked through for each, from the top.
_EACH_ASKED = """
INSERT INTO workbench_seen_presses (user_id, press_id, act_id, at, sure, verb, queue, under)
SELECT g.id, d.press_id, d.id, d.decided_at, 0, d.verb, d.queue, d.under
  FROM json_each(?) p
 CROSS JOIN workbench_decisions d ON d.id = (
       SELECT x.id FROM workbench_decisions x WHERE x.press_id = p.value
        ORDER BY x.decided_at DESC, x.id DESC LIMIT 1)
 CROSS JOIN users g ON g.role <> 'admin'
 WHERE 1 ON CONFLICT DO NOTHING
"""
#: The acts looked through for each press a page is sized at.
ACTS_A_PRESS = 20

# --- the first count ---

_BUILDING = "SELECT at, act_id FROM workbench_seen_build"
_BUILD_PAGE = """
SELECT id, decided_at AS at FROM workbench_decisions
 WHERE (decided_at, id) <= (?, ?) ORDER BY decided_at DESC, id DESC LIMIT ?
"""
_BUILT = "DELETE FROM workbench_seen_build"
_BUILT_TO = "UPDATE workbench_seen_build SET at = ?, act_id = ?"

_OWED = """
SELECT (SELECT COUNT(*) FROM (SELECT 1 FROM workbench_seen_acts LIMIT ?)) AS acts,
       (SELECT COUNT(*) FROM (SELECT 1 FROM workbench_seen_owed LIMIT ?)) AS files,
       EXISTS (SELECT 1 FROM workbench_seen_presses INDEXED BY ix_workbench_seen_presses_unsure
                WHERE sure = 0) AS unsure
"""
ANY_OWED: Final = """
SELECT 1 WHERE EXISTS (SELECT 1 FROM workbench_seen_acts)
    OR EXISTS (SELECT 1 FROM workbench_seen_owed)
    OR EXISTS (SELECT 1 FROM workbench_seen_presses INDEXED BY ix_workbench_seen_presses_unsure
                WHERE sure = 0)
    OR EXISTS (SELECT 1 FROM workbench_seen_build)
"""


async def _asked_again(connection: Connection, users: Sequence[str], acts: Sequence[str]) -> None:
    """What is kept of these users' presses made right by these acts, whichever way they changed."""
    bound = {"users": json.dumps(list(users)), "acts": json.dumps(list(acts))}
    await connection.execute(_OUT_OF_SIGHT, bound)
    await connection.execute(_INTO_SIGHT, bound)


async def _asked_of_all(connection: Connection, acts: Sequence[str]) -> None:
    await _asked_again(connection, [EVERY_GUEST], acts)
    await connection.execute(_KEPT_ONCE, {"acts": json.dumps(list(acts))})
    guests = [str(row["id"]) for row in await connection.execute_fetchall(_GUESTS, ())]
    if guests:
        await _asked_again(connection, guests, acts)


async def _settle_acts(connection: Connection, limit: int) -> bool:
    acts = [str(row["act_id"]) for row in await connection.execute_fetchall(_ACTS, (limit,))]
    if acts:
        await _asked_of_all(connection, acts)
        await connection.execute(_ACTS_PAID, (json.dumps(acts),))
    return bool(acts)


async def _settle_files(connection: Connection, limit: int) -> bool:
    owed: dict[str, list[str]] = {}
    for row in await connection.execute_fetchall(_FILES, (limit,)):
        owed.setdefault(str(row["user_id"]), []).append(str(row["file_id"]))
    for user, files in owed.items():
        bound = {"files": json.dumps(files)}
        acts = [str(row["id"]) for row in await connection.execute_fetchall(_NAMING, bound)]
        if acts:
            await _asked_again(connection, [user], acts)
        await connection.execute(_FILES_PAID, {**bound, "user": user})
    return bool(owed)


async def _look_through(connection: Connection, limit: int) -> bool:
    """The next presses looked through: as many acts in all whether the presses are many or one."""
    presses = len(list(await connection.execute_fetchall(_UNSURE, (limit,))))
    if not presses:
        return False
    asked = {"presses": limit, "acts": limit * ACTS_A_PRESS // presses}
    moved: list[list[object]] = []
    none: list[list[str]] = []
    for row in await connection.execute_fetchall(_LOOKED, asked):
        kept = [str(row["user_id"]), str(row["press_id"])]
        to = row["found"] or row["after"]
        if to is None:
            none.append(kept)
        else:
            moved.append([*kept, int(row["found"] is not None), *json.loads(str(to))])
    if moved:
        await connection.execute(_LOOKED_TO, (json.dumps(moved),))
    if none:
        await connection.execute(_NONE_IN_SIGHT, (json.dumps(none),))
        every = [press for user, press in none if user == EVERY_GUEST]
        if every:
            await connection.execute(_EACH_ASKED, (json.dumps(every),))
    return True


async def _build(connection: Connection, limit: int) -> bool:
    """The next acts of a first count, newest first, so a press is kept by the first it finds."""
    building = list(await connection.execute_fetchall(_BUILDING, ()))
    if not building:
        return False
    at = (building[0]["at"], building[0]["act_id"])
    acts = list(await connection.execute_fetchall(_BUILD_PAGE, (*at, limit + 1)))
    if acts:
        await _asked_of_all(connection, [str(row["id"]) for row in acts])
    if len(acts) <= limit:
        await connection.execute(_BUILT)
    else:
        await connection.execute(_BUILT_TO, (acts[-1]["at"], acts[-1]["id"]))
    return True


async def settle_page(connection: Connection, limit: int) -> bool:
    """One page of what is owed, in this write; False when nothing was."""
    return (
        await _settle_acts(connection, limit)
        or await _settle_files(connection, limit)
        or await _look_through(connection, limit)
        or await _build(connection, limit)
    )


#: The most acts, files and presses a write settles itself: more are left to the pages behind it.
ACTS_NOW = 500
FILES_NOW = 50
PRESSES_NOW = 100

#: Off in a test that drives the pages itself, and where Hidden's own are.
RUN_PAGES = True
_RUNNING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()


def _pages_run() -> bool:
    return RUN_PAGES and visibility_refill.RUN_PAGES


async def settle(connection: Connection) -> None:
    """Before a write commits: what little it owed settled, or the pages for much of it started."""
    if not await tables_held.holds(connection, "workbench_seen_owed"):
        return
    try:
        (owed,) = await connection.execute_fetchall(_OWED, (ACTS_NOW + 1, FILES_NOW + 1))
        if not (owed["acts"] or owed["files"] or owed["unsure"]):
            return
        if owed["acts"] <= ACTS_NOW and owed["files"] <= FILES_NOW:
            await _settle_acts(connection, ACTS_NOW)
            await _settle_files(connection, FILES_NOW)
            # Twice: a press every guest is told of no longer is then looked through for each.
            if await _look_through(connection, PRESSES_NOW):
                await _look_through(connection, PRESSES_NOW)
            (owed,) = await connection.execute_fetchall(_OWED, (1, 1))
            if not (owed["acts"] or owed["files"] or owed["unsure"]):
                return
    except OperationalError:  # the table dropped since, as an older record's step does
        tables_held.forget(connection)
        return
    database = visibility_refill.database_of(connection)
    if database is None or not _pages_run():
        return
    running = _RUNNING.get(database)
    if running is None or running.done():
        after_commit(lambda: _start(database))


before_commit(settle)


def _start(database: Database) -> None:
    task = asyncio.get_running_loop().create_task(_behind(database), name="history.seen_pages")
    _RUNNING[database] = task
    database.stop_on_close(task)


async def _behind(database: Database) -> None:
    # Started by whichever write left it owed: a request's context would make every page its.
    foreground.in_the_background()
    await fill_owed(database)


async def fill_owed(database: Database) -> None:
    """Everything owed settled, a page per write in turn with Hidden's own."""
    await in_pages(database, ANY_OWED, settle_page)


# --- every start ---

_EMPTIED = (
    "DELETE FROM workbench_seen_presses",
    "DELETE FROM workbench_seen_owed",
    "DELETE FROM workbench_seen_acts",
    "DELETE FROM workbench_seen_build",
)
_TO_BUILD = """
INSERT INTO workbench_seen_build (at, act_id)
SELECT decided_at, id FROM workbench_decisions ORDER BY decided_at DESC, id DESC LIMIT 1
"""
_TRIGGERS_THERE = (
    "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
    " AND name IN (SELECT value FROM json_each(?))"
)
_NO_TRIGGER = "DROP TRIGGER IF EXISTS {{NAME}}"
#: The triggers dropped, for a test that takes the record back to an older shape.
SEEN_DROPS: Final = tuple(splice(_NO_TRIGGER, NAME=name) for name in TRIGGERS)


async def keep_true(connection: Connection) -> None:
    """The step and every start: the tables and triggers there. Where a trigger was missing or
    older the whole record is asked of again, behind the start; else a start reads nothing of it."""
    for statement in TABLES:
        await connection.execute(statement)
    there = {
        str(row["name"]): str(row["sql"])
        for row in await connection.execute_fetchall(_TRIGGERS_THERE, (json.dumps(list(TRIGGERS)),))
    }
    behind = [name for name, ddl in TRIGGERS.items() if there.get(name) != ddl]
    if not behind:
        return
    for name in behind:
        # nosemgrep: sift-no-string-built-sql (this module's own triggers)
        await connection.execute(splice(_NO_TRIGGER, NAME=name))
    for statement in _EMPTIED:
        await connection.execute(statement)
    for name in behind:
        await connection.execute(TRIGGERS[name])
    await connection.execute(_TO_BUILD)


async def any_owed(database: Database) -> bool:
    """Asked by the start: whether anything is still to be settled."""
    there = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'workbench_seen_build'"
    return (
        _pages_run()
        and bool(await database.fetch_all(there))
        and bool(await database.fetch_all(ANY_OWED))
    )


after_boot(fill_owed, any_owed)

#: Each press kept otherwise than the record asked whole gives it, and anything owed. Empty is the
#: only right answer.
DIFFERENCES: Final = splice(
    """
WITH who AS (SELECT '{{EVERY}}' AS id UNION ALL SELECT id FROM users WHERE role <> 'admin'),
seen AS (
  SELECT u.id AS user_id, p.press_id AS press_id,
         (SELECT d.id FROM workbench_decisions d WHERE d.press_id = p.press_id AND {{IN_SIGHT}}
           ORDER BY d.decided_at DESC, d.id DESC LIMIT 1) AS act_id
    FROM who u CROSS JOIN (SELECT DISTINCT press_id FROM workbench_decisions
                            WHERE press_id IS NOT NULL) p
), whole AS (
  SELECT s.user_id, s.press_id, s.act_id, d.decided_at, 1, d.verb, d.queue = 'ledger', d.under
    FROM seen s JOIN workbench_decisions d ON d.id = s.act_id
   WHERE s.user_id = '{{EVERY}}' OR NOT EXISTS (
         SELECT 1 FROM seen e WHERE e.press_id = s.press_id AND e.user_id = '{{EVERY}}'
                                AND e.act_id IS NOT NULL)
), kept AS (
  SELECT user_id, press_id, act_id, at, sure, verb, queue = 'ledger', under
    FROM workbench_seen_presses
)
SELECT 'missing' AS part, press_id AS thing FROM (SELECT * FROM whole EXCEPT SELECT * FROM kept)
UNION ALL SELECT 'extra', press_id FROM (SELECT * FROM kept EXCEPT SELECT * FROM whole)
UNION ALL SELECT 'file', file_id FROM workbench_seen_owed
UNION ALL SELECT 'act', act_id FROM workbench_seen_acts
UNION ALL SELECT 'build', act_id FROM workbench_seen_build
""",
    EVERY=EVERY_GUEST,
    IN_SIGHT=splice(_IN_SIGHT, U="u.id"),
)


async def seen_differences(database: Database) -> list[tuple[str, str]]:
    """Every row kept here that the record asked whole does not give, by part and thing. A walk of
    the whole record, for tests and checks."""
    return [(str(row["part"]), str(row["thing"])) for row in await database.fetch_all(DIFFERENCES)]
