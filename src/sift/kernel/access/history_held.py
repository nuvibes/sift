# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an admin's Hidden holds back from the presses on a page of App History, found from what is
held back and never by asking the vault of every act: a press's stored totals less these are the
line the walk of its acts gives, so a line costs the acts held back from it and not the press.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from sift.kernel.access.held_places import (
    ANY_HELD,
    PATH_QUEUES,
    UNPLACED_HELD,
    gone_file_said,
    placeless_file_said,
)
from sift.kernel.access.history_events import NOTHING_HIDDEN
from sift.kernel.access.kept_counts import said_in_hidden
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice

# A file with no row of an admin's has no place, and those are kept: held as one that went would be.
# While a filing of theirs may have one still to reach, Hidden is not walked at all (`files_to_walk`).
_IN_NO_PLACE = splice(
    """SELECT p.asset_id AS id FROM placeless_assets p
   WHERE NOT EXISTS (SELECT 1 FROM viewer_assets r
                      WHERE r.user_id = :viewer AND r.asset_id = p.asset_id)
     AND NOT {{GONE_SAID}}""",
    GONE_SAID=placeless_file_said("p.asset_id"),
)
_HIDDEN_ASSETS = splice(
    """
hidden_assets AS MATERIALIZED (
  SELECT v.asset_id AS id FROM viewer_assets v
   WHERE :reveal = 0 AND v.user_id = :viewer AND v.concealed = 1
  UNION
  {{IN_NO_PLACE}}
  UNION
  SELECT went.thing_id FROM gone_from_hidden went
   WHERE :reveal = 0 AND went.user_id = :viewer AND went.kind = 'asset' AND went.held = 1
     AND NOT EXISTS (SELECT 1 FROM assets there WHERE there.id = went.thing_id)
)""",
    IN_NO_PLACE=_IN_NO_PLACE,
)

# The things but files an admin's Hidden holds, and whether a folder is in it.
_HIDDEN_THINGS = splice(
    """
hidden_named AS MATERIALIZED (
  SELECT 'person' AS kind, person_id AS id, 0 AS held FROM person_user_state
   WHERE :reveal = 0 AND user_id = :viewer AND hidden = 1
  UNION SELECT 'tag', tag_id, 0 FROM tag_user_state
   WHERE :reveal = 0 AND user_id = :viewer AND hidden = 1
  UNION SELECT 'collection', collection_id, 0 FROM collection_user_state
   WHERE :reveal = 0 AND user_id = :viewer AND hidden = 1
  UNION SELECT 'site', site_id, 0 FROM site_user_state
   WHERE :reveal = 0 AND user_id = :viewer AND hidden = 1
  UNION SELECT 'photo_set', photo_set_id, 0 FROM photo_set_user_state
   WHERE :reveal = 0 AND user_id = :viewer AND hidden = 1
  UNION SELECT 'song', song_id, 0 FROM song_user_state
   WHERE :reveal = 0 AND user_id = :viewer AND hidden = 1
  UNION SELECT kind, object_id, 0 FROM {{KEPT}}
   WHERE :reveal = 0 AND user_id = :viewer
     AND kind IN ('person', 'tag', 'collection', 'site', 'photo_set', 'song')
     AND permitted <= concealed
  UNION SELECT 'folder', an.folder_id, 0 FROM folder_user_state s
   JOIN folder_ancestry an ON an.ancestor_id = s.folder_id
   WHERE :reveal = 0 AND s.user_id = :viewer AND s.hidden = 1
  UNION SELECT 'folder', f.id, 0 FROM root_user_state s JOIN folders f ON f.root_id = s.root_id
   WHERE :reveal = 0 AND s.user_id = :viewer AND s.hidden = 1
  UNION SELECT went.kind, went.thing_id, 2 FROM gone_from_hidden went
   WHERE :reveal = 0 AND went.user_id = :viewer AND went.kind <> 'asset' AND went.held = 1
),
folders_held AS MATERIALIZED (SELECT 1 AS held WHERE :reveal = 0 AND {{ANY_HELD}})""",
    ANY_HELD=ANY_HELD,
    KEPT=said_in_hidden(),
)

# What an admin's Hidden holds: files in it, with no row of theirs, or held by it as they went, and
# people, tags, collections, Sites, Photo Sets, songs and folders in it, or held by it as they went
# (`gone_from_hidden`). `held_back` is every act
# that names one of these as a subject or as its object, or did before a merge (`merged_lines`), and, while a folder is in it, every act
# that says one by its path alone (`held_places.UNPLACED_HELD`): a superset of the acts the vault
# fails, so whoever reads it asks the vault again of what it holds and of nothing else. The objects
# are sought by name: where most acts were done with nothing, the statistics say a scan is as good.
# `actors` steps the index by its first column, so a queue's acts are sought and never scanned.
_UNPLACED = splice(
    """actors AS (
  SELECT (SELECT MIN(actor_id) FROM workbench_decisions) AS id FROM folders_held
  UNION ALL
  SELECT (SELECT MIN(d.actor_id) FROM workbench_decisions d WHERE d.actor_id > actors.id)
    FROM actors WHERE actors.id IS NOT NULL
),
unplaced AS (
  SELECT d.id AS id FROM actors a
   CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_actor_queue
      ON d.actor_id IS a.id AND d.queue IN {{PATH_QUEUES}}
  UNION
  SELECT s.decision_id FROM folders_held
   CROSS JOIN workbench_decision_subjects s ON s.kind = 'folder'
   WHERE NOT EXISTS (SELECT 1 FROM folders gone WHERE gone.id = s.subject_id)
  UNION
  SELECT d.id FROM folders_held
   CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object ON d.object_kind = 'folder'
   WHERE NOT EXISTS (SELECT 1 FROM folders gone WHERE gone.id = d.object_id)
)""",
    PATH_QUEUES=PATH_QUEUES,
)
# The acts named by path alone, and those of a file with no row, whichever read asks.
_BY_NO_ROW = splice(
    """SELECT s.decision_id AS id, 1 AS file FROM hidden_assets h
     CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = h.id
    UNION ALL
    SELECT d.id, 2 FROM hidden_assets h
     CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
        ON d.object_kind = 'asset' AND d.object_id = h.id
    UNION ALL
    SELECT was.decision_id, h.held FROM hidden_named h
     CROSS JOIN merged_lines was ON was.kind = h.kind AND was.thing_id = h.id
     WHERE h.held = 2
    UNION ALL
    SELECT d.id, 0 FROM unplaced u CROSS JOIN workbench_decisions d ON d.id = u.id
     WHERE {{UNPLACED_HELD}}""",
    UNPLACED_HELD=UNPLACED_HELD,
)
HELD_BACK = splice(
    """
{{HIDDEN_ASSETS}},
{{HIDDEN_THINGS}},
{{UNPLACED}},
held_back AS MATERIALIZED (
  SELECT id, MAX(file) AS file FROM (
    {{BY_NO_ROW}}
    UNION ALL
    SELECT s.decision_id, h.held FROM hidden_named h
     CROSS JOIN workbench_decision_subjects s ON s.kind = h.kind AND s.subject_id = h.id
    UNION ALL
    SELECT d.id, h.held FROM hidden_named h
     CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
        ON d.object_kind = h.kind AND d.object_id = h.id
  ) GROUP BY id
)""",
    HIDDEN_ASSETS=_HIDDEN_ASSETS,
    HIDDEN_THINGS=_HIDDEN_THINGS,
    UNPLACED=_UNPLACED,
    BY_NO_ROW=_BY_NO_ROW,
)

# The presses with an act done with or about one of the things `{{THINGS}}` holds, and of those the ones
# every act of which is (`off`), told from two sums.
_NAMED_IN = """named_in AS MATERIALIZED (
  SELECT 0 AS about, h.kind AS kind, h.id AS id, o.press_id AS press_id, o.acts AS acts
    FROM {{THINGS}} h
   CROSS JOIN workbench_press_objects o INDEXED BY ix_workbench_press_objects_thing
      ON o.object_kind = h.kind AND o.object_id = h.id AND o.object_kind <> 'asset'
  UNION ALL
  SELECT 1, h.kind, h.id, s.press_id, s.acts FROM {{THINGS}} h
   CROSS JOIN workbench_press_subjects s INDEXED BY ix_workbench_press_subjects_thing
      ON s.kind = h.kind AND s.subject_id = h.id AND s.kind <> 'asset'
),
off AS MATERIALIZED (
  SELECT n.press_id AS press_id
    FROM (SELECT press_id, SUM(CASE WHEN about = 0 THEN acts ELSE 0 END) AS done_with,
                 MAX(CASE WHEN about = 1 THEN acts ELSE 0 END) AS named
            FROM named_in GROUP BY press_id) n
   CROSS JOIN workbench_press_totals w ON w.press_id = n.press_id
   WHERE n.done_with >= w.acts OR n.named >= w.acts
)"""

# The same but for the files counted in by press (`history_held_presses`), the hidden things found
# in the presses' own totals: an act is sought only of a press partly theirs.
HELD_BACK_UNCOUNTED = splice(
    """
hidden_assets AS MATERIALIZED (
  {{IN_NO_PLACE}}
),
{{HIDDEN_THINGS}},
{{UNPLACED}},
{{NAMED_IN}},
partly AS MATERIALIZED (
  SELECT DISTINCT about, kind, id FROM named_in WHERE press_id NOT IN (SELECT press_id FROM off)
),
held_back AS MATERIALIZED (
  SELECT id, MAX(file) AS file FROM (
    {{BY_NO_ROW}}
    UNION ALL
    SELECT s.decision_id, 0 FROM partly h
     CROSS JOIN workbench_decision_subjects s ON s.kind = h.kind AND s.subject_id = h.id
     WHERE h.about = 1
    UNION ALL
    SELECT d.id, 0 FROM partly h
     CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
        ON d.object_kind = h.kind AND d.object_id = h.id
     WHERE h.about = 0
  ) GROUP BY id
)""",
    IN_NO_PLACE=_IN_NO_PLACE,
    HIDDEN_THINGS=_HIDDEN_THINGS,
    UNPLACED=_UNPLACED,
    NAMED_IN=splice(_NAMED_IN, THINGS="hidden_named"),
    BY_NO_ROW=_BY_NO_ROW,
)

# The presses a guest may not be told of whole for something but a file: what their Hidden holds by
# name or by path, and the collections of other guests.
PRESSES_NAMED = splice(
    """
{{HIDDEN_THINGS}},
{{UNPLACED}},
kept_from_guest AS MATERIALIZED (
  SELECT kind, id, held FROM hidden_named
  UNION SELECT 'collection', c.id, 0 FROM users o CROSS JOIN collections c ON c.owner_id = o.id
   WHERE :admin = 0 AND o.role <> 'admin' AND o.id <> :viewer
),
{{NAMED_IN}},
presses_named AS MATERIALIZED (
  SELECT press_id FROM named_in
  UNION
  SELECT d.press_id FROM unplaced u CROSS JOIN workbench_decisions d ON d.id = u.id
  UNION
  SELECT d.press_id FROM kept_from_guest h
   CROSS JOIN merged_lines was ON was.kind = h.kind AND was.thing_id = h.id
   CROSS JOIN workbench_decisions d ON d.id = was.decision_id
   WHERE h.held = 2
)""",
    HIDDEN_THINGS=_HIDDEN_THINGS,
    UNPLACED=_UNPLACED,
    NAMED_IN=splice(_NAMED_IN, THINGS="kept_from_guest"),
)

# Whether the vault fails the act `d` for certain, from its row `h` of `held_back` alone: it names a
# thing held as it went, or was done with a file in Hidden, or is about one where it is no press on
# many files, which one file in sight is enough to show (`NOTHING_HIDDEN`). Any other is asked.
HELD_SURELY = "(h.file = 2 OR (h.file = 1 AND d.touched IS NULL))"

# Whether the file `{{FILE}}` is one `hidden_assets` holds, asked of that file alone.
_FILE_HELD = """(NOT EXISTS (SELECT 1 FROM viewer_assets v
                    WHERE v.user_id = :viewer AND v.asset_id = {{FILE}}
                      AND (:reveal = 1 OR v.concealed = 0))
     AND NOT {{GONE}})"""


def _file_held(file: str) -> str:
    return splice(_FILE_HELD, FILE=file, GONE=gone_file_said(file))


def _held(kind: str, thing: str) -> str:
    """Whether a named thing may be one the vault holds, a folder no longer there included."""
    return splice(
        """CASE {{KIND}} WHEN 'asset' THEN {{FILE_HELD}}
       ELSE {{KIND}} || ':' || {{THING}} IN (SELECT kind || ':' || id FROM hidden_named)
         OR ({{KIND}} = 'folder' AND EXISTS (SELECT 1 FROM folders_held)
             AND NOT EXISTS (SELECT 1 FROM folders f WHERE f.id = {{THING}})) END""",
        KIND=kind,
        THING=thing,
        FILE_HELD=_file_held(thing),
    )


# The presses whose closing `t` the vault may fail, asked of each closing: with more files in Hidden
# than presses, a walk of the closings costs less than one of the acts `held_back` finds. A closing
# not here passes: it names one file at most, nothing it names is held, and nothing its press was
# done with is. Read from indexes alone, so no act's row is read for a press in sight.
_MAYBE_HELD = """
{{HIDDEN_THINGS}},
maybe_held AS MATERIALIZED (
  SELECT t.id AS id, t.press_id AS press_id
    FROM workbench_decisions t INDEXED BY ix_workbench_closings
   WHERE t.closes = 1 AND {{KEPT}}
     AND ((t.queue IN {{PATH_QUEUES}} AND EXISTS (SELECT 1 FROM folders_held))
       OR EXISTS (SELECT 1 FROM merged_lines was WHERE was.decision_id = t.id)
       OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                   WHERE s.decision_id = t.id AND s.kind = 'asset' LIMIT 1 OFFSET 1)
       OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                   WHERE s.decision_id = t.id AND s.kind = 'asset' AND {{FILE_HELD}})
       OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                   WHERE s.decision_id = t.id AND s.kind <> 'asset' AND {{SUBJECT_HELD}})
       OR EXISTS (SELECT 1 FROM workbench_press_objects o
                   WHERE o.press_id = t.press_id AND o.object_kind IS NOT NULL
                     AND {{OBJECT_HELD}}))
)"""


def maybe_held(kept: str) -> str:
    """`maybe_held` and what it reads, of the closings `t` the narrowing `kept` keeps."""
    return splice(
        _MAYBE_HELD,
        HIDDEN_THINGS=_HIDDEN_THINGS,
        KEPT=kept,
        PATH_QUEUES=PATH_QUEUES,
        FILE_HELD=_file_held("s.subject_id"),
        SUBJECT_HELD=_held("s.kind", "s.subject_id"),
        OBJECT_HELD=_held("o.object_kind", "o.object_id"),
    )


# False only for an act the vault fails for certain, by a file in Hidden it is about: most of what a
# large Hidden holds, told apart before the vault is asked.
FILES_ALLOW = """(NOT EXISTS (SELECT 1 FROM workbench_decision_subjects f
                    CROSS JOIN viewer_assets fv
                       ON fv.user_id = :viewer AND fv.asset_id = f.subject_id AND fv.concealed = 1
                    WHERE :reveal = 0 AND f.decision_id = d.id AND f.kind = 'asset')
     OR d.touched IS NOT NULL)"""

_STANDS = "(d.queue <> :ledger AND d.reversed_at IS NULL)"


# The acts of the presses `:presses` the vault holds back from this admin, summed per press (part 0),
# per thing done with (1) and per thing about (2), each beside its stored row; then the files a press
# names that are in this admin's Hidden, which no line lists even where an act naming them is shown
# (3), found from the acts that name them, all of which are in `near`. Part 0 carries its acts' ids.
def _withheld_by(near: str) -> str:
    return splice(
        """
WITH lines AS MATERIALIZED (SELECT value AS press_id FROM json_each(:presses)),
{{NEAR}},
held AS MATERIALIZED (
  SELECT d.id AS id, d.press_id AS press_id, d.decided_at AS at, d.object_kind AS object_kind,
         d.object_id AS object_id, d.object_name AS object_name,
         d.actor_id IS NULL AS untold, {{STANDS}} AS standing
    FROM near n CROSS JOIN workbench_decisions d ON d.id = n.id
   WHERE n.surely OR NOT (1 = 1 {{NOTHING_HIDDEN}})
)
SELECT 0 AS part, press_id, NULL AS kind, NULL AS thing, COUNT(*) AS acts, SUM(untold) AS untold,
       SUM(standing) AS standing, json_group_array(id) AS name, NULL AS at, NULL AS latest,
       NULL AS kept_acts, NULL AS kept_name, NULL AS kept_at, NULL AS kept_latest
  FROM held GROUP BY press_id
UNION ALL
SELECT 1, g.press_id, g.kind, g.thing, g.acts, 0, 0, g.name, NULL, NULL,
       o.acts, o.name, NULL, NULL
  FROM (SELECT press_id, object_kind AS kind, object_id AS thing, COUNT(*) AS acts,
               MAX(object_name) AS name
          FROM held WHERE object_kind IS NOT NULL AND object_id IS NOT NULL
         GROUP BY press_id, object_kind, object_id) g
  CROSS JOIN workbench_press_objects o
    ON o.press_id = g.press_id AND o.object_kind = g.kind AND o.object_id = g.thing
UNION ALL
SELECT 2, g.press_id, g.kind, g.thing, g.acts, 0, 0, g.name, g.at, g.latest,
       p.acts, p.name, p.at, p.latest
  FROM (SELECT h.press_id AS press_id, s.kind AS kind, s.subject_id AS thing, COUNT(*) AS acts,
               MAX(s.name) AS name, MAX(h.at) AS at, MAX(h.id) AS latest
          FROM held h CROSS JOIN workbench_decision_subjects s ON s.decision_id = h.id
         GROUP BY h.press_id, s.kind, s.subject_id) g
  CROSS JOIN workbench_press_subjects p
    ON p.press_id = g.press_id AND p.kind = g.kind AND p.subject_id = g.thing
UNION ALL
SELECT DISTINCT 3, n.press_id, 'asset', s.subject_id, 0, 0, 0,
       NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM near n CROSS JOIN workbench_decision_subjects s ON s.decision_id = n.id AND s.kind = 'asset'
 WHERE {{FILE_HELD}}
""",
        NEAR=near,
        STANDS=_STANDS,
        NOTHING_HIDDEN=NOTHING_HIDDEN,
        FILE_HELD=_file_held("s.subject_id"),
    )


# The acts held back near these presses, found from what is held back.
_WITHHELD = _withheld_by(
    splice(
        """{{HELD_BACK}},
near AS MATERIALIZED (
  SELECT d.id AS id, d.press_id AS press_id, {{HELD_SURELY}} AS surely
    FROM held_back h CROSS JOIN workbench_decisions d ON d.id = h.id
   WHERE d.press_id IN (SELECT press_id FROM lines)
)""",
        HELD_BACK=HELD_BACK,
        HELD_SURELY=HELD_SURELY,
    )
)
# The same acts as the page's own read found them, so what is held back is sought once a page.
_WITHHELD_NEAR = _withheld_by("""near AS MATERIALIZED (
  SELECT d.id AS id, d.press_id AS press_id, json_extract(e.value, '$[1]') AS surely
    FROM json_each(:near) e CROSS JOIN workbench_decisions d ON d.id = json_extract(e.value, '$[0]')
   WHERE d.press_id IN (SELECT press_id FROM lines)
)""")
# The same acts, each act of these presses asked: a press on many files with one of them held is
# among them though the vault passes it, since no line lists that file.
_WITHHELD_AMONG = _withheld_by(
    splice(
        """near AS MATERIALIZED (
  SELECT d.id AS id, d.press_id AS press_id, d.touched IS NULL AS surely
    FROM lines l CROSS JOIN workbench_decisions d ON d.press_id = l.press_id
   WHERE NOT ({{FILES_ALLOW}} {{NOTHING_HIDDEN}})
      OR (d.touched IS NOT NULL AND EXISTS (
            SELECT 1 FROM workbench_decision_subjects s
             WHERE s.decision_id = d.id AND s.kind = 'asset' AND {{FILE_HELD}}))
)""",
        FILES_ALLOW=FILES_ALLOW,
        NOTHING_HIDDEN=NOTHING_HIDDEN,
        FILE_HELD=_file_held("s.subject_id"),
    )
)

# An act of the presses asked about that this admin is told of: one not among those held back from
# them (`:held`, a JSON list), so what follows asks nothing of the vault again.
_TOLD = "AND d.id NOT IN (SELECT value FROM json_each(:held))"

_WANTED = """
WITH wanted AS (
  SELECT json_extract(value, '$[0]') AS press_id, json_extract(value, '$[1]') AS kind,
         json_extract(value, '$[2]') AS thing, json_extract(value, '$[3]') AS name,
         json_extract(value, '$[4]') AS at
    FROM json_each(:wanted)
)"""

# A thing done with whose largest name a held act carried: whether an act this admin is told of
# carries it too, which ends at the first one found; else the largest such name.
_OBJECT_NAMES = splice(
    """{{WANTED}}
SELECT w.press_id AS press_id, w.kind AS kind, w.thing AS thing,
       COALESCE((SELECT w.name WHERE EXISTS (
                   SELECT 1 FROM workbench_decisions d
                    WHERE d.press_id = w.press_id AND d.object_kind = w.kind
                      AND d.object_id = w.thing AND d.object_name = w.name {{TOLD}})),
                (SELECT MAX(d.object_name) FROM workbench_decisions d
                  WHERE d.press_id = w.press_id AND d.object_kind = w.kind
                    AND d.object_id = w.thing {{TOLD}})) AS name
  FROM wanted w
""",
    WANTED=_WANTED,
    TOLD=_TOLD,
)

# A thing about whose newest moment or largest name a held act carried: whether an act this admin is
# told of carries it too (the moment a seek on the press, the name ending at the first one found).
_SUBJECTS_KEPT = splice(
    """{{WANTED}}
SELECT w.press_id AS press_id, w.kind AS kind, w.thing AS thing,
       (w.at IS NULL OR EXISTS (
          SELECT 1 FROM workbench_decisions d
           WHERE d.press_id = w.press_id AND d.decided_at = w.at
             AND EXISTS (SELECT 1 FROM workbench_decision_subjects s
                          WHERE s.decision_id = d.id AND s.kind = w.kind AND s.subject_id = w.thing)
             {{TOLD}}))
   AND (w.name IS NULL OR EXISTS (
          SELECT 1 FROM workbench_decision_subjects s
           CROSS JOIN workbench_decisions d ON d.id = s.decision_id
           WHERE s.kind = w.kind AND s.subject_id = w.thing AND s.name = w.name
             AND d.press_id = w.press_id {{TOLD}})) AS kept
  FROM wanted w
""",
    WANTED=_WANTED,
    TOLD=_TOLD,
)

# A thing about whose newest act was held, or whose newest moment or largest name no act left
# carries: summed again from the acts of its press
# this admin is told of, read from the thing's side, so it costs the acts naming that one thing.
_SUBJECTS_AGAIN = splice(
    """{{WANTED}}
SELECT w.press_id AS press_id, w.kind AS kind, w.thing AS thing, MAX(s.name) AS name,
       MAX(d.decided_at) AS at, MAX(d.id) AS latest
  FROM wanted w
  CROSS JOIN workbench_decision_subjects s ON s.kind = w.kind AND s.subject_id = w.thing
  CROSS JOIN workbench_decisions d ON d.id = s.decision_id AND d.press_id = w.press_id
 WHERE 1 = 1 {{TOLD}}
 GROUP BY w.press_id, w.kind, w.thing
""",
    WANTED=_WANTED,
    TOLD=_TOLD,
)

# The things of these presses summed again from the acts this admin is told of, each press walked
# once: done with (part 0) and about (1).
_AGAIN_BY_PRESS = splice(
    """
SELECT 0 AS part, d.press_id AS press_id, d.object_kind AS kind, d.object_id AS thing,
       MAX(d.object_name) AS name, NULL AS at, NULL AS latest
  FROM json_each(:presses) p CROSS JOIN workbench_decisions d ON d.press_id = p.value
 WHERE d.object_id IS NOT NULL {{TOLD}}
 GROUP BY d.press_id, d.object_kind, d.object_id
UNION ALL
SELECT 1, d.press_id, s.kind, s.subject_id, MAX(s.name), MAX(d.decided_at), MAX(d.id)
  FROM json_each(:presses) p CROSS JOIN workbench_decisions d ON d.press_id = p.value
 CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id
 WHERE 1 = 1 {{TOLD}}
 GROUP BY d.press_id, s.kind, s.subject_id
""",
    TOLD=_TOLD,
)

_ACTS_OF = """
SELECT press_id, acts FROM workbench_press_totals
 WHERE press_id IN (SELECT value FROM json_each(?))
"""

Key = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Subject:
    """A thing a press was about as this admin is told of it: its acts, newest act and name."""

    acts: int
    at: int
    latest: str
    name: str | None


@dataclass(slots=True)
class Withheld:
    """What the vault holds back from one press: totals to take off, and every thing done with or
    about whose stored row is no longer this admin's (None where none of it is left)."""

    acts: int = 0
    untold: int = 0
    standing: int = 0
    objects: dict[Key, tuple[int, str | None] | None] = field(default_factory=dict)
    subjects: dict[Key, Subject | None] = field(default_factory=dict)


def _larger(held: Any, kept: Any) -> bool:
    """Whether a held act's largest value may have been the stored one (MAX ignores NULL)."""
    return held is not None and kept is not None and bool(held >= kept)


@dataclass(slots=True)
class _Asks:
    """What the stored rows alone cannot settle: names, moments and things to read again."""

    names: list[list[object]] = field(default_factory=list)
    kept: list[list[object]] = field(default_factory=list)
    again: list[list[object]] = field(default_factory=list)


#: About how many acts asked of the vault cost what finding the acts of one file in Hidden does.
ACTS_A_FILE = 4

_FILES_IN_HIDDEN = """
SELECT EXISTS (SELECT 1 FROM visibility_filing WHERE user_id = :viewer) AS filing,
       (SELECT COUNT(*) FROM viewer_assets
         WHERE :reveal = 0 AND user_id = :viewer AND concealed = 1) AS files
"""


async def files_to_walk(database: Database, values: Mapping[str, object]) -> int | None:
    """How many files a walk of what this admin's Hidden holds starts from, or None where it would
    miss some: a file a filing of theirs has yet to reach has no row, and is held."""
    (found,) = await database.fetch_all(_FILES_IN_HIDDEN, values)
    return None if found["filing"] else int(found["files"])


async def acts_withheld(
    database: Database, values: Mapping[str, object], presses: Sequence[str], near: str
) -> Sequence[Row]:
    """What the acts `near` names come to for each of `presses`: see `_withheld_by`."""
    bound = {**values, "presses": json.dumps(list(presses)), "near": near}
    return await database.fetch_all(_WITHHELD_NEAR, bound)


async def withheld(
    database: Database,
    values: Mapping[str, object],
    presses: Sequence[str],
    near: str | None = None,
    *,
    acts: int = 0,
) -> dict[str, Withheld]:
    """What the vault holds back from each of `presses` for the admin `values` binds, by press.
    `acts` is how many acts they hold: asked one by one where that costs less than a walk of Hidden.
    `near` is every act held back from them where a read has found those: a JSON list, each its id
    and whether that is certain (`HELD_SURELY`)."""
    if near == "[]":
        return {}
    if near is not None:
        statement = _WITHHELD_NEAR
    else:
        files = await files_to_walk(database, values)
        each = files is None or acts <= ACTS_A_FILE * files
        statement = _WITHHELD_AMONG if each else _WITHHELD
    bound = {**values, "presses": json.dumps(list(presses)), "near": near}
    found: dict[str, Withheld] = {}
    asks = _Asks()
    unlisted: list[tuple[str, Key]] = []
    held: list[str] = []
    for row in await database.fetch_all(statement, bound):
        one = found.setdefault(str(row["press_id"]), Withheld())
        part = int(row["part"])
        if part == 0:
            one.acts, one.untold, one.standing = (
                int(row["acts"]),
                int(row["untold"]),
                int(row["standing"]),
            )
            held += json.loads(str(row["name"]))
        elif part == 1:
            _object_held(one, row, asks)
        elif part == 2:
            _subject_held(one, row, asks)
        else:
            unlisted.append((str(row["press_id"]), (str(row["kind"]), str(row["thing"]))))
    told = json.dumps(held)
    await _walked_again(database, told, asks, found)
    await _named_again(database, told, asks.names, found)
    if asks.kept:
        bound = {"wanted": json.dumps(asks.kept), "held": told}
        asks.again += [
            [str(row["press_id"]), str(row["kind"]), str(row["thing"])]
            for row in await database.fetch_all(_SUBJECTS_KEPT, bound)
            if not row["kept"]
        ]
    await _summed_again(database, told, asks.again, found)
    # A file in Hidden is listed by no line, whatever else names it.
    for press, key in unlisted:
        found[press].subjects[key] = None
    return found


def _object_held(one: Withheld, row: Row, asks: _Asks) -> None:
    """A thing done with by held acts: what is left of it, and whether its name is to be asked."""
    key = (str(row["kind"]), str(row["thing"]))
    left = int(row["kept_acts"]) - int(row["acts"])
    one.objects[key] = (left, row["kept_name"]) if left > 0 else None
    if left > 0 and _larger(row["name"], row["kept_name"]):
        asks.names.append([str(row["press_id"]), *key, row["kept_name"]])


def _subject_held(one: Withheld, row: Row, asks: _Asks) -> None:
    """A thing about held acts: what is left of it, and what of its stored row is to be asked."""
    press, key = str(row["press_id"]), (str(row["kind"]), str(row["thing"]))
    left = int(row["kept_acts"]) - int(row["acts"])
    if left <= 0:
        one.subjects[key] = None
        return
    one.subjects[key] = Subject(
        left, int(row["kept_at"]), str(row["kept_latest"]), row["kept_name"]
    )
    if _larger(row["latest"], row["kept_latest"]):
        asks.again.append([press, *key])
        return
    at = row["kept_at"] if _larger(row["at"], row["kept_at"]) else None
    name = row["kept_name"] if _larger(row["name"], row["kept_name"]) else None
    if at is not None or name is not None:
        asks.kept.append([press, *key, name, at])


#: The acts of a press read in the time one of its things is sought by the acts naming it.
ACTS_A_THING = 100


async def _walked_again(
    database: Database, held: str, asks: _Asks, found: dict[str, Withheld]
) -> None:
    """The things asked about of each press that costs less walked once than sought thing by thing,
    read again and taken off what is still to be asked."""
    wanted = {(str(one[0]), str(one[1]), str(one[2])) for one in (*asks.kept, *asks.again)}
    named = {(str(one[0]), str(one[1]), str(one[2])) for one in asks.names}
    things = Counter(one[0] for one in (*wanted, *named))
    if not things:
        return
    walked = [
        str(row["press_id"])
        for row in await database.fetch_all(_ACTS_OF, (json.dumps(list(things)),))
        if int(row["acts"]) <= ACTS_A_THING * things[str(row["press_id"])]
    ]
    if not walked:
        return
    bound = {"presses": json.dumps(walked), "held": held}
    for row in await database.fetch_all(_AGAIN_BY_PRESS, bound):
        press, key = str(row["press_id"]), (str(row["kind"]), str(row["thing"]))
        if row["part"] == 0 and (press, *key) in named:
            _name_left(found[press], key, row)
        elif row["part"] == 1 and (press, *key) in wanted:
            _subject_left(found[press], key, row)
    for left in (asks.names, asks.kept, asks.again):
        left[:] = [one for one in left if one[0] not in walked]


def _name_left(one: Withheld, key: Key, row: Row) -> None:
    # Asked only of a thing with acts left.
    left = cast(tuple[int, str | None], one.objects[key])
    one.objects[key] = (left[0], None if row["name"] is None else str(row["name"]))


def _subject_left(one: Withheld, key: Key, row: Row) -> None:
    kept = cast(Subject, one.subjects[key])
    name = None if row["name"] is None else str(row["name"])
    one.subjects[key] = Subject(kept.acts, int(row["at"]), str(row["latest"]), name)


async def _named_again(
    database: Database,
    held: str,
    wanted: list[list[object]],
    found: dict[str, Withheld],
) -> None:
    if not wanted:
        return
    for row in await database.fetch_all(
        _OBJECT_NAMES, {"wanted": json.dumps(wanted), "held": held}
    ):
        _name_left(found[str(row["press_id"])], (str(row["kind"]), str(row["thing"])), row)


async def _summed_again(
    database: Database,
    held: str,
    wanted: list[list[object]],
    found: dict[str, Withheld],
) -> None:
    if not wanted:
        return
    for row in await database.fetch_all(
        _SUBJECTS_AGAIN, {"wanted": json.dumps(wanted), "held": held}
    ):
        _subject_left(found[str(row["press_id"])], (str(row["kind"]), str(row["thing"])), row)
