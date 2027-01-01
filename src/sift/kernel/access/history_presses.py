# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from typing import Final

from sift.kernel import presses
from sift.kernel.access import sentences as say
from sift.kernel.access.history_actors import _names_of, _Who
from sift.kernel.access.history_events import (
    _FOLD_KEY,
    _SETTING_KEY,
    FEED_FOLD_GAP,
    FEED_SITTING_GAP,
    FEED_UNDER_GAP,
    LedgerEvent,
    presses_of_asset,
)
from sift.kernel.access.history_line import Actor, Event, by_of
from sift.kernel.access.history_press_totals import (
    OWE_EVERY_PRESS,
    OWE_WHERE_IT_WAS,
    RESUM,
    ROLLUP_TRIGGERS,
    TOTAL_ALL,
    TOTALS_TABLES,
    TOTALS_TRIGGERS,
)
from sift.kernel.access.sentences import SIFT, Piece
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Connection, Database, point_read
from sift.kernel.sql_splice import splice

PRESS_SLACK = 60


@dataclass(frozen=True, slots=True)
class Press:
    id: str
    user_id: str
    passes: tuple[str, ...]
    began: int
    ended: int
    again: bool = False


READS_DETAILS: Final = frozenset({"details", "probe"})

_READ_BEFORE = """
SELECT json_extract(r.value, '$[0]') AS label
  FROM json_each(:reads) r
 WHERE NOT EXISTS (
   SELECT 1 FROM json_each(r.value, '$[1]') f
    WHERE NOT EXISTS (SELECT 1 FROM derivatives v
                       WHERE v.asset_id = f.value
                         AND v.created_at < json_extract(r.value, '$[2]') - :slack)
      AND NOT EXISTS (
        SELECT 1 FROM workbench_decision_subjects s
         CROSS JOIN workbench_decisions d ON d.id = s.decision_id
         WHERE s.kind = 'asset' AND s.subject_id = f.value
           AND d.verb = 'pressed' AND d.decided_at < json_extract(r.value, '$[2]')
           AND EXISTS (SELECT 1 FROM json_each(d.payload, '$.passes') p
                        WHERE p.value IN ('details', 'probe'))))
"""


async def read_before(
    database: Database, reads: Mapping[str, tuple[Sequence[str], int]]
) -> frozenset[str]:
    asked = [[label, list(files), at] for label, (files, at) in reads.items() if files]
    if not asked:
        return frozenset()
    rows = await database.fetch_all(
        _READ_BEFORE, {"reads": json.dumps(asked), "slack": PRESS_SLACK}
    )
    return frozenset(str(row["label"]) for row in rows)


async def told_again(
    database: Database, lines: Sequence[tuple[LedgerEvent, Sequence[str]]]
) -> list[LedgerEvent]:
    reads: dict[str, tuple[Sequence[str], int]] = {}
    for event, files in lines:
        press = press_of(event) if event.verb == presses.VERB else None
        if press is not None and not READS_DETAILS.isdisjoint(press.passes):
            reads[event.id] = (files, press.began)
    again = await read_before(database, reads)
    return [
        replace(one, payload=json.dumps({**say.payload_of(one.payload), "again": True}))
        if one.id in again
        else one
        for one, _files in lines
    ]


def press_of(event: LedgerEvent) -> Press | None:
    payload = say.payload_of(event.payload)
    passes = payload.get(presses.PASSES)
    began = payload.get(presses.BEGAN)
    if event.actor_id is None or not isinstance(passes, list):
        return None
    named = tuple(one for one in passes if isinstance(one, str))
    if not named:
        return None
    return Press(
        id=event.id,
        user_id=event.actor_id,
        passes=named,
        began=min(began, event.at) if isinstance(began, int) else event.at,
        ended=event.at,
    )


@dataclass(frozen=True, slots=True)
class Pressers:
    presses: Sequence[Press] = ()
    who: _Who | None = None
    claimed: set[str] = field(default_factory=set)

    def of(self, said_by: str, at: int | None) -> tuple[Actor, str | None] | None:
        if at is None or self.who is None:
            return None
        passes = passes_said_by(said_by)
        found: Press | None = None
        for press in self.presses:
            if passes.isdisjoint(press.passes):
                continue
            if not press.began - PRESS_SLACK <= at <= press.ended + PRESS_SLACK:
                continue
            if found is None or press.ended > found.ended:
                found = press
        if found is None:
            return None
        self.claimed.add(found.id)
        return self.who.of(found.user_id)

    def of_verdict(self, product: str, at: int | None) -> tuple[Actor, str | None] | None:
        said_by = verdict_said_by(product)
        return None if said_by is None else self.of(said_by, at)


NOBODY_PRESSED = Pressers()


async def pressers_of(
    database: Database, viewer: Viewer, asset_id: str, *, present: set[str]
) -> Pressers:
    if not {"workbench_decisions", "workbench_decision_subjects"} <= present:
        return NOBODY_PRESSED
    found = [press_of(one) for one in await presses_of_asset(database, viewer, asset_id)]
    pressed = [one for one in found if one is not None]
    if not pressed:
        return NOBODY_PRESSED
    again = await read_before(
        database,
        {
            one.id: ([asset_id], one.began)
            for one in pressed
            if not READS_DETAILS.isdisjoint(one.passes)
        },
    )
    pressed = [replace(one, again=one.id in again) for one in pressed]
    names = await _names_of(database, [one.user_id for one in pressed])
    return Pressers(presses=pressed, who=_Who(viewer=viewer, names=names))


def press_lines(pressers: Pressers, file: Piece) -> list[Event]:
    if pressers.who is None:
        return []
    left = sorted(
        (one for one in pressers.presses if one.id not in pressers.claimed),
        key=lambda one: (one.ended, one.id),
    )
    runs: list[list[Press]] = []
    for press in left:
        last = runs[-1][-1] if runs else None
        if (
            last is not None
            and (last.user_id, last.passes) == (press.user_id, press.passes)
            and press.ended - last.ended <= FEED_FOLD_GAP
        ):
            runs[-1].append(press)
        else:
            runs.append([press])
    lines: list[Event] = []
    for run in runs:
        newest = run[-1]
        actor, name = pressers.who.of(newest.user_id)
        lines.append(
            Event(
                at=newest.ended,
                actor=actor,
                actor_name=name,
                kind="pressed",
                pieces=say.pressed_here(
                    by_of(actor, name) or SIFT,
                    newest.passes,
                    file,
                    len(run),
                    again=all(one.again for one in run),
                ),
            )
        )
    return lines


def by_pressed(pressed: tuple[Actor, str | None] | None) -> tuple[Actor, str | None, str | None]:
    if pressed is None:
        return Actor.SIFT, SIFT, None
    actor, name = pressed
    return actor, name, by_of(actor, name)


_LEFT_OUT = point_read(
    "history.left_out",
    "SELECT product, transient, at FROM file_verdicts WHERE asset_id = ?",
)


SAID_ON_A_FILE: Mapping[str, tuple[str, ...]] = {
    "thumbnails": ("history.derivatives", "history.left_out"),
    "previews": ("history.derivatives", "history.left_out"),
    "sprites": ("history.derivatives", "history.left_out"),
    "thumbnail": ("history.derivatives", "history.left_out"),
    "preview": ("history.derivatives", "history.left_out"),
    "sprite": ("history.derivatives", "history.left_out"),
    "loop_thumbnail": ("history.derivatives",),
    "remux": ("history.derivatives",),
    "fingerprints": ("ledger:scanned", "history.left_out"),
    "fingerprint_file": ("ledger:scanned", "history.left_out"),
    "fingerprint_stash_box": ("ledger:scanned", "history.left_out"),
    "music": ("history.music_fingerprint",),
    "audio_fingerprint": ("history.music_fingerprint",),
    "music_lookup": ("history.music_lookup", "ledger:song_named"),
    "faces": ("ledger:face_run", "history.face_scan", "history.left_out"),
    "face_scan": ("ledger:face_run", "history.face_scan", "history.left_out"),
    "meaning": ("history.indexed", "history.left_out"),
    "semantic_describe": ("history.indexed", "history.left_out"),
    "semantic_describe_beside": ("history.indexed", "history.left_out"),
    "watermarks": ("history.watermark_scan", "history.watermark_read", "history.left_out"),
    "watermark_read": ("history.watermark_scan", "history.watermark_read", "history.left_out"),
    "details": ("history.details_read", "history.left_out"),
    "probe": ("history.details_read", "history.left_out"),
    "stash_box_scan": ("history.enriched", "history.asked", "history.asked_waiting"),
}


@cache
def passes_said_by(said_by: str) -> frozenset[str]:
    return frozenset(name for name, sources in SAID_ON_A_FILE.items() if said_by in sources)


def verdict_said_by(product: str) -> str | None:
    return next((one for one in SAID_ON_A_FILE.get(product, ()) if one != _LEFT_OUT.name), None)


_FOLD_GAP = (
    f"CASE WHEN under IS NOT NULL THEN {FEED_UNDER_GAP}"
    f" WHEN {_SETTING_KEY} IS NOT NULL THEN {FEED_SITTING_GAP} ELSE {FEED_FOLD_GAP} END"
)

_PRESS_SPELLED: Final = (
    ("fold_key", f"fold_key TEXT GENERATED ALWAYS AS ({_FOLD_KEY}) VIRTUAL"),
    ("fold_gap", f"fold_gap INTEGER GENERATED ALWAYS AS ({_FOLD_GAP}) VIRTUAL"),
    ("opens", "opens INTEGER NOT NULL DEFAULT 1"),
    ("closes", "closes INTEGER NOT NULL DEFAULT 1"),
    ("press_id", "press_id TEXT"),
)

PRESS_COLUMNS_MADE: Final = ",\n  ".join(spelled for _column, spelled in _PRESS_SPELLED)
PRESS_COLUMNS: Final = tuple(
    (column, f"ALTER TABLE workbench_decisions ADD COLUMN {spelled}")
    for column, spelled in _PRESS_SPELLED
)

PRESS_INDEXES: Final = (
    "CREATE INDEX IF NOT EXISTS ix_workbench_fold ON workbench_decisions(fold_key, decided_at, id)",
    "CREATE INDEX IF NOT EXISTS ix_workbench_openings"
    " ON workbench_decisions(fold_key, decided_at, id) WHERE opens = 1",
    "CREATE INDEX IF NOT EXISTS ix_workbench_closings"
    " ON workbench_decisions(decided_at DESC, id DESC, press_id, verb, queue, under)"
    " WHERE closes = 1",
    "CREATE INDEX IF NOT EXISTS ix_workbench_closing_keys"
    " ON workbench_decisions(fold_key, decided_at, id) WHERE closes = 1",
    "CREATE INDEX IF NOT EXISTS ix_workbench_press ON workbench_decisions(press_id, decided_at, id)",
)

DROP_CLOSINGS: Final = "DROP INDEX IF EXISTS ix_workbench_closings"

_MARKED = """
UPDATE workbench_decisions
   SET opens = NOT EXISTS (
         SELECT 1 FROM workbench_decisions p
          WHERE p.fold_key IS workbench_decisions.fold_key
            AND p.decided_at >= workbench_decisions.decided_at - workbench_decisions.fold_gap
            AND (p.decided_at, p.id) < (workbench_decisions.decided_at, workbench_decisions.id)),
       closes = NOT EXISTS (
         SELECT 1 FROM workbench_decisions n
          WHERE n.fold_key IS workbench_decisions.fold_key
            AND n.decided_at <= workbench_decisions.decided_at + workbench_decisions.fold_gap
            AND (n.decided_at, n.id) > (workbench_decisions.decided_at, workbench_decisions.id))"""

_BEFORE = """(SELECT p.id FROM workbench_decisions p
          WHERE p.fold_key IS {{ROW}}.fold_key AND p.id <> {{SELF}}.id
            AND (p.decided_at, p.id) < ({{ROW}}.decided_at, {{ROW}}.id)
          ORDER BY p.decided_at DESC, p.id DESC LIMIT 1)"""
_AFTER = """(SELECT n.id FROM workbench_decisions n
          WHERE n.fold_key IS {{ROW}}.fold_key AND n.id <> {{SELF}}.id
            AND (n.decided_at, n.id) > ({{ROW}}.decided_at, {{ROW}}.id)
          ORDER BY n.decided_at, n.id LIMIT 1)"""

_LABEL_OF = "(SELECT q.press_id FROM workbench_decisions q WHERE q.id = {{ACT}})"
_OPENS_OF = "(SELECT q.opens FROM workbench_decisions q WHERE q.id = {{ACT}})"
_PLACE_OF = "(SELECT q.decided_at, q.id FROM workbench_decisions q WHERE q.id = {{ACT}})"

_FRESH = "(SELECT lower(hex(randomblob(16))))"

_JOINED = """UPDATE workbench_decisions
   SET press_id = CASE WHEN opens = 0 THEN {{LABEL_BEFORE}}
                       WHEN {{OPENS_AFTER}} = 0 THEN {{LABEL_AFTER}}
                       ELSE {{FRESH}} END
 WHERE id = {{SELF}}"""

_LARGER = """(SELECT COUNT(*) FROM workbench_decisions c WHERE c.press_id = {{A}})
         >= (SELECT COUNT(*) FROM workbench_decisions c WHERE c.press_id = {{B}})"""
_MERGED = """UPDATE workbench_decisions
   SET press_id = CASE WHEN {{LARGER}} THEN {{A}} ELSE {{B}} END
 WHERE press_id = (SELECT CASE WHEN {{A}} IS NOT {{B}} AND {{OPENS_AFTER}} = 0
                               THEN CASE WHEN {{LARGER}} THEN {{B}} ELSE {{A}} END END)""".replace(
    "{{LARGER}}", _LARGER
)

_SPLIT = """UPDATE workbench_decisions SET press_id = {{FRESH}}
 WHERE press_id = {{LABEL_AFTER}} AND (decided_at, id) >= {{PLACE_AFTER}}
   AND {{OPENS_AFTER}} = 1 AND {{LABEL_BEFORE}} = {{LABEL_AFTER}}"""


def _labelled(template: str, before: str, after: str, own: str = "NULL") -> str:
    pieces = {
        "LABEL_BEFORE": splice(_LABEL_OF, ACT=before),
        "LABEL_AFTER": splice(_LABEL_OF, ACT=after),
        "OPENS_AFTER": splice(_OPENS_OF, ACT=after),
        "PLACE_AFTER": splice(_PLACE_OF, ACT=after),
        "A": splice(_LABEL_OF, ACT=own),
        "B": splice(_LABEL_OF, ACT=after),
        "FRESH": _FRESH,
        "SELF": own,
    }
    return splice(template, **{k: v for k, v in pieces.items() if "{{" + k + "}}" in template})


_PLACED_BY = (
    "id, queue, title, payload, decided_at, verb, actor_kind, actor_id, object_kind, object_id,"
    " under"
)

_NEW_BEFORE = splice(_BEFORE, ROW="NEW", SELF="NEW")
_NEW_AFTER = splice(_AFTER, ROW="NEW", SELF="NEW")
_WAS_BEFORE = splice(_BEFORE, ROW="OLD", SELF="NEW")
_WAS_AFTER = splice(_AFTER, ROW="OLD", SELF="NEW")
_OLD_BEFORE = splice(_BEFORE, ROW="OLD", SELF="OLD")
_OLD_AFTER = splice(_AFTER, ROW="OLD", SELF="OLD")
_JOINS = (
    _labelled(_JOINED, _NEW_BEFORE, _NEW_AFTER, "NEW.id")
    + "; "
    + _labelled(_MERGED, _NEW_BEFORE, _NEW_AFTER, "NEW.id")
)

_LEFT = splice(RESUM, L="OLD.press_id")

PRESS_TRIGGERS: Final = (
    (
        "workbench_press_arrives",
        splice(
            "CREATE TRIGGER IF NOT EXISTS workbench_press_arrives AFTER INSERT ON workbench_decisions"
            " BEGIN {{MARKED}} WHERE id = NEW.id OR id = {{BEFORE}} OR id = {{AFTER}}; {{JOINS}}; END",
            MARKED=_MARKED,
            BEFORE=_NEW_BEFORE,
            AFTER=_NEW_AFTER,
            JOINS=_JOINS,
        ),
    ),
    (
        "workbench_press_moves",
        splice(
            f"CREATE TRIGGER IF NOT EXISTS workbench_press_moves AFTER UPDATE OF {_PLACED_BY}"
            " ON workbench_decisions"
            " WHEN OLD.fold_key IS NOT NEW.fold_key OR OLD.decided_at IS NOT NEW.decided_at"
            " OR OLD.id IS NOT NEW.id"
            " BEGIN {{MARKED}} WHERE id = NEW.id OR id = {{BEFORE}} OR id = {{AFTER}}"
            " OR id = {{WAS_BEFORE}} OR id = {{WAS_AFTER}}; {{SPLIT}}; {{PARTED}}; {{JOINS}};"
            " {{TOTALS}}; END",
            MARKED=_MARKED,
            BEFORE=_NEW_BEFORE,
            AFTER=_NEW_AFTER,
            WAS_BEFORE=_WAS_BEFORE,
            WAS_AFTER=_WAS_AFTER,
            SPLIT=_labelled(_SPLIT, _WAS_BEFORE, _WAS_AFTER),
            PARTED=_labelled(_SPLIT, _NEW_BEFORE, "NEW.id"),
            JOINS=_JOINS,
            TOTALS=OWE_WHERE_IT_WAS,
        ),
    ),
    (
        "workbench_press_goes",
        splice(
            "CREATE TRIGGER IF NOT EXISTS workbench_press_goes AFTER DELETE ON workbench_decisions"
            " BEGIN {{MARKED}} WHERE id = {{BEFORE}} OR id = {{AFTER}}; {{SPLIT}}; {{TOTALS}}; END",
            MARKED=_MARKED,
            BEFORE=_OLD_BEFORE,
            AFTER=_OLD_AFTER,
            SPLIT=_labelled(_SPLIT, _OLD_BEFORE, _OLD_AFTER),
            TOTALS=_LEFT,
        ),
    ),
)

_MARK_ALL = """
UPDATE workbench_decisions SET opens = e.opens, closes = e.closes
  FROM (SELECT id,
               CASE WHEN decided_at - LAG(decided_at) OVER w <= fold_gap THEN 0 ELSE 1 END AS opens,
               CASE WHEN LEAD(decided_at - fold_gap) OVER w <= decided_at THEN 0 ELSE 1 END AS closes
          FROM workbench_decisions
        WINDOW w AS (PARTITION BY fold_key ORDER BY decided_at, id)) AS e
 WHERE workbench_decisions.id = e.id
   AND (workbench_decisions.opens <> e.opens OR workbench_decisions.closes <> e.closes)
"""

_LABEL_ALL = """
UPDATE workbench_decisions SET press_id = e.label
  FROM (SELECT id, FIRST_VALUE(id) OVER (PARTITION BY fold_key, n ORDER BY decided_at, id) AS label
          FROM (SELECT id, fold_key, decided_at,
                       SUM(opens) OVER (PARTITION BY fold_key ORDER BY decided_at, id) AS n
                  FROM workbench_decisions)) AS e
 WHERE workbench_decisions.id = e.id AND workbench_decisions.press_id IS NOT e.label
"""

PRESS_DIFFERENCES = """
SELECT id FROM (SELECT id, opens, press_id,
                       LAG(press_id) OVER (PARTITION BY fold_key ORDER BY decided_at, id) AS was
                  FROM workbench_decisions)
 WHERE press_id IS NULL OR (opens = 0 AND press_id IS NOT was)
UNION ALL
SELECT press_id FROM workbench_decisions WHERE opens = 1 GROUP BY press_id HAVING COUNT(*) > 1
"""

_UNTRIGGERED: Final = {
    name: f"DROP TRIGGER IF EXISTS {name}"
    for name, _ddl in (*PRESS_TRIGGERS, *TOTALS_TRIGGERS, *ROLLUP_TRIGGERS)
}

# quirk: SQLite refuses to drop a column that a trigger or an index names
_UNKEYED: Final = (
    *_UNTRIGGERED.values(),
    "DROP INDEX IF EXISTS ix_workbench_fold",
    "DROP INDEX IF EXISTS ix_workbench_openings",
    "DROP INDEX IF EXISTS ix_workbench_closing_keys",
    "ALTER TABLE workbench_decisions DROP COLUMN fold_key",
    "ALTER TABLE workbench_decisions DROP COLUMN fold_gap",
)

_KEY_MOVES: Final = splice(
    "SELECT 1 FROM workbench_decisions"
    " WHERE fold_key IS NOT ({{KEY}}) OR fold_gap IS NOT ({{GAP}}) LIMIT 1",
    KEY=_FOLD_KEY,
    GAP=_FOLD_GAP,
)

_KEYED_FROM: Final = (
    "verb",
    "queue",
    "actor_kind",
    "actor_id",
    "object_kind",
    "object_id",
    "title",
    "under",
)


async def keep_presses(connection: Connection) -> None:
    columns = {
        str(row["name"])
        for row in await connection.execute_fetchall(
            "SELECT name FROM pragma_table_xinfo('workbench_decisions')", ()
        )
    }
    if not set(_KEYED_FROM) <= columns:  # pragma: no cover
        return
    table = await connection.execute_fetchall(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'workbench_decisions'", ()
    )
    defined = " ".join(str(row["sql"]) for row in table)
    if "fold_key" in columns and not (_FOLD_KEY in defined and _FOLD_GAP in defined):
        moves = bool(await connection.execute_fetchall(_KEY_MOVES, ()))
        for statement in _UNKEYED:
            await connection.execute(statement)
        columns -= {"fold_key", "fold_gap"}
        if not moves:
            await _keyed_again(connection)
            columns |= {"fold_key", "fold_gap"}
    added = False
    for column, ddl in PRESS_COLUMNS:
        if column not in columns:
            await connection.execute(ddl)
            added = True
    for index in PRESS_INDEXES:
        await connection.execute(index)
    await _keep_the_triggers(connection, added=added)


async def _keyed_again(connection: Connection) -> None:
    for column, ddl in PRESS_COLUMNS:
        if column in ("fold_key", "fold_gap"):
            await connection.execute(ddl)
    for index in PRESS_INDEXES:
        await connection.execute(index)
    for _name, ddl in (*PRESS_TRIGGERS, *TOTALS_TRIGGERS, *ROLLUP_TRIGGERS):
        await connection.execute(ddl)


async def _keep_the_triggers(connection: Connection, *, added: bool) -> None:
    totalled = {str(row["name"]) for row in await connection.execute_fetchall(_TOTALS_KEPT, ())}
    for ddl in TOTALS_TABLES:
        await connection.execute(ddl)
    present = {
        str(row["name"]): str(row["sql"])
        for row in await connection.execute_fetchall(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
            " AND tbl_name IN ('workbench_decisions', 'workbench_decision_subjects',"
            " 'workbench_press_objects', 'workbench_press_subjects')",
            (),
        )
    }
    added |= await _made_again(connection, PRESS_TRIGGERS, present)
    if added:
        for name, _ddl in TOTALS_TRIGGERS:
            await connection.execute(_UNTRIGGERED[name])
        await connection.execute(_MARK_ALL)
        await connection.execute(_LABEL_ALL)
        present = {}
    remade = await _made_again(connection, TOTALS_TRIGGERS, present)
    rolled = await _made_again(connection, ROLLUP_TRIGGERS, present)
    if added or remade or not _TOTALLED.issubset(totalled):
        for name, _ddl in ROLLUP_TRIGGERS:
            await connection.execute(_UNTRIGGERED[name])
        for statement in TOTAL_ALL:
            await connection.execute(statement)
        for _name, ddl in ROLLUP_TRIGGERS:
            await connection.execute(ddl)
    elif rolled or "workbench_press_totals" not in totalled:
        await connection.execute("DELETE FROM workbench_press_totals")
        await connection.execute(OWE_EVERY_PRESS)


_TOTALS_KEPT = (
    "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('workbench_press_objects',"
    " 'workbench_press_subjects', 'workbench_totals_owed', 'workbench_press_totals')"
)
_TOTALLED = frozenset(
    ("workbench_press_objects", "workbench_press_subjects", "workbench_totals_owed")
)


async def _made_again(
    connection: Connection, triggers: Sequence[tuple[str, str]], present: Mapping[str, str]
) -> bool:
    made = False
    for name, ddl in triggers:
        # quirk: SQLite keeps the text of a CREATE without its IF NOT EXISTS
        if present.get(name) != ddl.replace(" IF NOT EXISTS", "", 1):
            await connection.execute(_UNTRIGGERED[name])
            await connection.execute(ddl)
            made = True
    return made
