# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answers the review list reads whole, kept by the writers of what they are made of.

The disagreements are kept per file by triggers on every table their rule reads, so a write
recomputes the rows of the one or two files it touched. The groups that may be somebody depend on
every reference and every group's middle in one go, so their writers only mark them moved
(`face_near_state`) and the service works them out again behind the reads (`service_may_be`).
"""

from __future__ import annotations

from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import VIA_FILENAME, VIA_FOLDER, VIA_METADATA, VIA_WATERMARK
from sift.slices.faces import tuning
from sift.slices.faces.models import Attribution
from sift.slices.faces.store_records import SOURCE_STASH_BOX

#: The words `asset_people.source` carries for a name a PASS of Sift's own put on a file.
FILED_BY_A_PASS = (VIA_FOLDER, VIA_FILENAME, SOURCE_STASH_BOX, VIA_METADATA, VIA_WATERMARK)

_SOURCES = ", ".join(f"'{word}'" for word in FILED_BY_A_PASS)
_NAMED = f"'{Attribution.MATCHED.value}', '{Attribution.CONFIRMED.value}'"

# One row per file a pass filed under somebody while its faces say otherwise: a face named as
# somebody else, or refused as them, and no face of theirs on the file. `waits` is 1 while a face
# of the file carries no name yet, which may still be theirs.
_CREATE_DISAGREEMENTS = """
CREATE TABLE IF NOT EXISTS face_disagreements (
  asset_id   TEXT NOT NULL,
  person_id  TEXT NOT NULL,
  source     TEXT NOT NULL,
  waits      INTEGER NOT NULL,
  PRIMARY KEY (asset_id, person_id)
) WITHOUT ROWID
"""
_DISAGREEMENTS_PERSON = (
    "CREATE INDEX IF NOT EXISTS ix_face_disagreements_person"
    " ON face_disagreements(person_id, asset_id)"
)

# The folder pass's own veto (`evidence.FaceEvidence.contradicting`), over every name a pass put
# on a file: what the question offers to take off is what the pass would refuse to file today.
_RULE = (
    "SELECT ap.asset_id, ap.person_id, ap.source,"
    " EXISTS (SELECT 1 FROM face_tracks AS u WHERE u.asset_id = ap.asset_id"
    " AND (u.person_id IS NULL OR u.attribution IS NULL OR u.attribution NOT IN ({{NAMED}})))"
    " FROM asset_people AS ap"
    " WHERE {{WHERE}} ap.source IN ({{SOURCES}})"
    " AND EXISTS (SELECT 1 FROM face_tracks AS t WHERE t.asset_id = ap.asset_id"
    " AND ((t.person_id IS NOT NULL AND t.person_id != ap.person_id"
    " AND t.attribution IN ({{NAMED}}))"
    " OR EXISTS (SELECT 1 FROM face_rejections AS x"
    " WHERE x.track_id = t.id AND x.person_id = ap.person_id)))"
    " AND NOT EXISTS (SELECT 1 FROM face_tracks AS o"
    " WHERE o.asset_id = ap.asset_id AND o.person_id = ap.person_id)"
)


def _disagreeing(where: str) -> str:
    """The rule, over the files `where` names (a condition ending in AND), or every file."""
    return splice(_RULE, WHERE=where, SOURCES=_SOURCES, NAMED=_NAMED)


_COLUMNS = "INSERT OR IGNORE INTO face_disagreements (asset_id, person_id, source, waits) "


#: One file's rows worked out again, the file `{{ASSET}}`; `{{ALSO}}` narrows when they are.
_REDO = "DELETE FROM face_disagreements WHERE asset_id = {{ASSET}}{{ALSO}}; {{COLUMNS}}{{RULE}};"


def _redo(asset: str, *, also: str = "") -> str:
    """A trigger's statements recomputing one file's rows; `also` narrows when they run."""
    rule = _disagreeing(f"ap.asset_id = {asset}{also} AND")
    return splice(_REDO, ASSET=asset, ALSO=also, COLUMNS=_COLUMNS, RULE=rule)


def _differs(columns: str) -> str:
    """True when an update changed any of `columns`: a write of the same values moves nothing."""
    return " OR ".join(f"OLD.{one} IS NOT NEW.{one}" for one in columns.split(", "))


def _changed(table: str, columns: str, name: str) -> tuple[str, ...]:
    """The three triggers on one table: a row added, removed, or moved in `columns`."""
    moved = " AND OLD.asset_id != NEW.asset_id"
    return (
        f"CREATE TRIGGER IF NOT EXISTS face_disagree_{name}_added AFTER INSERT ON {table}"
        f" BEGIN {_redo('NEW.asset_id')} END",
        f"CREATE TRIGGER IF NOT EXISTS face_disagree_{name}_removed AFTER DELETE ON {table}"
        f" BEGIN {_redo('OLD.asset_id')} END",
        f"CREATE TRIGGER IF NOT EXISTS face_disagree_{name}_moved AFTER UPDATE OF {columns}"
        f" ON {table} WHEN {_differs(columns)}"
        f" BEGIN {_redo('NEW.asset_id')} {_redo('OLD.asset_id', also=moved)} END",
    )


#: A refusal is about a face, so its file is the face's.
_REFUSAL_ASSET = "(SELECT asset_id FROM face_tracks WHERE id = {row}.track_id)"

_DISAGREEMENT_TRIGGERS = (
    *_changed("asset_people", "asset_id, person_id, source", "filed"),
    *_changed("face_tracks", "asset_id, person_id, attribution", "face"),
    "CREATE TRIGGER IF NOT EXISTS face_disagree_refused AFTER INSERT ON face_rejections"
    f" BEGIN {_redo(_REFUSAL_ASSET.format(row='NEW'))} END",
    "CREATE TRIGGER IF NOT EXISTS face_disagree_unrefused AFTER DELETE ON face_rejections"
    f" BEGIN {_redo(_REFUSAL_ASSET.format(row='OLD'))} END",
)

#: Worked out once from what is there, for a library that had faces before the rows were kept.
_DISAGREEMENTS_FILL = (
    "DELETE FROM face_disagreements",
    _COLUMNS + _disagreeing(""),
)

#: The kept rows a fresh reading of the rule gives, for a test comparing the two.
DISAGREEMENTS_NOW = _disagreeing("")

#: The triggers the rows were kept by while a row was one face, whatever a library still holds.
_OLD_TRIGGERS = tuple(
    f"DROP TRIGGER IF EXISTS face_disagree_{name}"
    for name in (
        *(
            f"{table}_{moved}"
            for table in ("filed", "face", "scan")
            for moved in ("added", "removed", "moved")
        ),
        "refused",
        "unrefused",
    )
)

#: Version 55's step: the rows keyed by file and person, over every face of the file.
KEPT_55 = (
    *_OLD_TRIGGERS,
    "DROP TABLE IF EXISTS face_disagreements",
    _CREATE_DISAGREEMENTS,
    _DISAGREEMENTS_PERSON,
    *_DISAGREEMENT_TRIGGERS,
    *_DISAGREEMENTS_FILL,
)

# The likeness of each (group, person) the review list may offer, for the open groups described by
# the model of `face_near_state.recognizer` and holding at least `GROUP_AT_LEAST` unnamed faces:
# every pair over the ask line (`near` 1), and every pair a standing proposal names (`near` 0
# where under it). `starters` is 1 where the person is known by a stash-box's starters alone.
_CREATE_NEAR = """
CREATE TABLE IF NOT EXISTS face_pile_near (
  pile_id   TEXT NOT NULL,
  person_id TEXT NOT NULL,
  likeness  REAL NOT NULL,
  near      INTEGER NOT NULL,
  starters  INTEGER NOT NULL,
  PRIMARY KEY (pile_id, person_id)
) WITHOUT ROWID
"""

# `moved` counts the writes that can change `face_pile_near`; `kept` is the count it was worked
# out at, and `recognizer` the model it was worked out for. One row.
_CREATE_NEAR_STATE = """
CREATE TABLE IF NOT EXISTS face_near_state (
  id         INTEGER PRIMARY KEY CHECK (id = 1),
  moved      INTEGER NOT NULL,
  kept       INTEGER,
  recognizer TEXT
)
"""
_NEAR_STATE_ROW = (
    "INSERT INTO face_near_state (id, moved, kept, recognizer) VALUES (1, 1, NULL, NULL)"
    " ON CONFLICT(id) DO UPDATE SET moved = moved + 1"
)

_MOVE = "UPDATE face_near_state SET moved = moved + 1;"
_AT_LEAST = str(tuning.GROUP_AT_LEAST)

_NEAR_TRIGGERS = (
    f"CREATE TRIGGER IF NOT EXISTS face_near_reference_added AFTER INSERT ON face_references"
    f" BEGIN {_MOVE} END",
    f"CREATE TRIGGER IF NOT EXISTS face_near_reference_removed AFTER DELETE ON face_references"
    f" BEGIN {_MOVE} END",
    f"CREATE TRIGGER IF NOT EXISTS face_near_reference_moved AFTER UPDATE ON face_references"
    f" BEGIN {_MOVE} END",
    f"CREATE TRIGGER IF NOT EXISTS face_near_pile_added AFTER INSERT ON face_piles"
    f" BEGIN {_MOVE} END",
    f"CREATE TRIGGER IF NOT EXISTS face_near_pile_removed AFTER DELETE ON face_piles"
    f" BEGIN {_MOVE} END",
    f"CREATE TRIGGER IF NOT EXISTS face_near_proposal_added AFTER INSERT ON face_pile_proposals"
    f" BEGIN {_MOVE} END",
    f"CREATE TRIGGER IF NOT EXISTS face_near_proposal_removed AFTER DELETE ON face_pile_proposals"
    f" BEGIN {_MOVE} END",
    "CREATE TRIGGER IF NOT EXISTS face_near_proposal_moved AFTER UPDATE OF state, pile_id,"
    f" person_id ON face_pile_proposals BEGIN {_MOVE} END",
    "CREATE TRIGGER IF NOT EXISTS face_near_pile_moved"
    f" AFTER UPDATE OF centroid, status, recognizer ON face_piles BEGIN {_MOVE} END",
    # Only a group crossing the line in or out of `open_pile_middles` moves the answer.
    "CREATE TRIGGER IF NOT EXISTS face_near_unnamed_added AFTER INSERT ON face_pile_unnamed"
    f" WHEN NEW.unnamed >= {_AT_LEAST} BEGIN {_MOVE} END",
    "CREATE TRIGGER IF NOT EXISTS face_near_unnamed_removed AFTER DELETE ON face_pile_unnamed"
    f" WHEN OLD.unnamed >= {_AT_LEAST} BEGIN {_MOVE} END",
    "CREATE TRIGGER IF NOT EXISTS face_near_unnamed_moved AFTER UPDATE OF unnamed"
    f" ON face_pile_unnamed WHEN (OLD.unnamed >= {_AT_LEAST}) != (NEW.unnamed >= {_AT_LEAST})"
    f" BEGIN {_MOVE} END",
)

# A group's faces in its own page's order, read a few at a time (`Store.pile_heads`).
_PILE_HEADS_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_pile_heads ON face_tracks(pile_id, quality DESC, id)"
    " WHERE pile_id IS NOT NULL AND person_id IS NULL"
)

# A group's status beside its id, so a count over the groups waiting never reads a whole row.
_PILES_STATUS_BY_ID = "CREATE INDEX IF NOT EXISTS ix_face_piles_id_status ON face_piles(id, status)"

#: Version 47's step: what the review list keeps, and the two indexes its reads take.
KEPT_47 = (
    _CREATE_DISAGREEMENTS,
    *_DISAGREEMENT_TRIGGERS,
    *_DISAGREEMENTS_FILL,
    _CREATE_NEAR,
    _CREATE_NEAR_STATE,
    _NEAR_STATE_ROW,
    *_NEAR_TRIGGERS,
    _PILE_HEADS_INDEX,
    _PILES_STATUS_BY_ID,
)

# How many reference faces each person has: her own (`faces`) and her starters in use, kept by
# every write to `face_references`, so the list of who Sift can recognize reads no reference. A
# person with neither has no row.
_CREATE_REFERENCE_COUNTS = """
CREATE TABLE IF NOT EXISTS face_reference_counts (
  person_id TEXT PRIMARY KEY,
  faces     INTEGER NOT NULL,
  starters  INTEGER NOT NULL
) WITHOUT ROWID
"""
#: One reference row (`{{ROW}}`, NEW or OLD) added to (`{{SIGN}}` +) or taken from (-) its
#: person's counts: her own, and her starters in use (a retired one never passes the WHERE).
_COUNTED = (
    "INSERT INTO face_reference_counts (person_id, faces, starters)"
    " SELECT {{ROW}}.person_id, {{SIGN}}({{ROW}}.origin != 'seed'),"
    " {{SIGN}}({{ROW}}.origin = 'seed')"
    " WHERE {{ROW}}.origin != 'seed' OR {{ROW}}.retired_at IS NULL"
    " ON CONFLICT(person_id) DO UPDATE"
    " SET faces = faces + excluded.faces, starters = starters + excluded.starters;"
    " DELETE FROM face_reference_counts WHERE person_id = {{ROW}}.person_id"
    " AND faces <= 0 AND starters <= 0;"
)


def _counted(row: str, sign: str) -> str:
    return splice(_COUNTED, ROW=row, SIGN=sign)


_REFERENCE_COUNT_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS face_reference_counted AFTER INSERT ON face_references"
    f" BEGIN {_counted('NEW', '+')} END",
    "CREATE TRIGGER IF NOT EXISTS face_reference_uncounted AFTER DELETE ON face_references"
    f" BEGIN {_counted('OLD', '-')} END",
    "CREATE TRIGGER IF NOT EXISTS face_reference_recounted"
    " AFTER UPDATE OF person_id, origin, retired_at ON face_references"
    f" BEGIN {_counted('OLD', '-')} {_counted('NEW', '+')} END",
)

#: Each person's counts read fresh from the references: the fill, and what a test compares.
REFERENCE_COUNTS_NOW = (
    "SELECT person_id, SUM(origin != 'seed') AS faces,"
    " SUM(origin = 'seed' AND retired_at IS NULL) AS starters"
    " FROM face_references WHERE origin != 'seed' OR retired_at IS NULL GROUP BY person_id"
)
_REFERENCE_COUNTS_FILL = (
    "DELETE FROM face_reference_counts",
    "INSERT INTO face_reference_counts (person_id, faces, starters) " + REFERENCE_COUNTS_NOW,
)

# A person's faces in her page's order, so a page is a seek and no sort.
_PERSON_PAGE_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_person_page ON face_tracks"
    "(person_id, attributed_at IS NULL, attributed_at DESC, id DESC) WHERE person_id IS NOT NULL"
)

# A crop's references by its identity: without it, which faces gave a reference builds a
# throwaway index over every reference, pictures and all, on each read.
_REFERENCES_BY_DIGEST = (
    "CREATE INDEX IF NOT EXISTS ix_face_references_digest ON face_references(crop_digest)"
)

# One person's disagreements, so her own page and her answers read only her rows.

#: Version 48's step: the reference counts, and the indexes a person's pages read by.
KEPT_48 = (
    _CREATE_REFERENCE_COUNTS,
    *_REFERENCE_COUNT_TRIGGERS,
    *_REFERENCE_COUNTS_FILL,
    _PERSON_PAGE_INDEX,
    _REFERENCES_BY_DIGEST,
    _DISAGREEMENTS_PERSON,
)

# When each person's references last moved, on one counter that only rises: the newest `moved`
# is the stamp a held gallery is compared against, and the people moved past a gallery's stamp
# are the only ones it builds again. A row stays when her last reference goes, so that going is
# seen too.
_CREATE_REFERENCE_MOVES = """
CREATE TABLE IF NOT EXISTS face_reference_moves (
  person_id TEXT PRIMARY KEY,
  moved     INTEGER NOT NULL
) WITHOUT ROWID
"""
_REFERENCE_MOVES_NEWEST = (
    "CREATE INDEX IF NOT EXISTS ix_face_reference_moves_moved ON face_reference_moves(moved)"
)
#: One reference row (`{{ROW}}`, NEW or OLD) moved its person past every move before it.
_MOVED = (
    "INSERT INTO face_reference_moves (person_id, moved)"
    " SELECT {{ROW}}.person_id, COALESCE((SELECT MAX(moved) FROM face_reference_moves), 0) + 1"
    " ON CONFLICT(person_id) DO UPDATE SET moved = excluded.moved;"
)


def _moved(row: str) -> str:
    return splice(_MOVED, ROW=row)


_REFERENCE_MOVE_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS face_reference_moved_in AFTER INSERT ON face_references"
    f" BEGIN {_moved('NEW')} END",
    "CREATE TRIGGER IF NOT EXISTS face_reference_moved_out AFTER DELETE ON face_references"
    f" BEGIN {_moved('OLD')} END",
    "CREATE TRIGGER IF NOT EXISTS face_reference_moved AFTER UPDATE ON face_references"
    f" BEGIN {_moved('OLD')} {_moved('NEW')} END",
)

#: Everybody with a reference moved past every held gallery: a refill leaves nothing held stale.
_REFERENCE_MOVES_FILL = (
    "INSERT INTO face_reference_moves (person_id, moved)"
    " SELECT person_id, COALESCE((SELECT MAX(moved) FROM face_reference_moves), 0) + 1"
    " FROM face_references GROUP BY person_id"
    " ON CONFLICT(person_id) DO UPDATE SET moved = excluded.moved",
)

#: Version 49's step: when each person's references last moved.
KEPT_49 = (
    _CREATE_REFERENCE_MOVES,
    _REFERENCE_MOVES_NEWEST,
    *_REFERENCE_MOVE_TRIGGERS,
    *_REFERENCE_MOVES_FILL,
)

#: Every trigger that keeps an answer of this module, and the statements that work each answer
#: out again from what is there: what the boot puts back when a table rebuild has dropped one.
KEPT_TRIGGERS = (
    *_DISAGREEMENT_TRIGGERS,
    *_NEAR_TRIGGERS,
    *_REFERENCE_COUNT_TRIGGERS,
    *_REFERENCE_MOVE_TRIGGERS,
)
KEPT_REFILLS = (
    *_DISAGREEMENTS_FILL,
    _NEAR_STATE_ROW,
    *_REFERENCE_COUNTS_FILL,
    *_REFERENCE_MOVES_FILL,
)
