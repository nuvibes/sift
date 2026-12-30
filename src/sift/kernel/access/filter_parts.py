# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQL a filter leaf and a facet count both read, written once so a row selects what it counted."""

from __future__ import annotations

import re

from sift.kernel.access.sites import SITE_KEPT_LOCAL_ABOVE, SITE_REACH


class ConstraintError(ValueError):
    """A constraint that could never describe an asset."""


#: The joins by which an alias reaches a file: a person's through who is on the file, a Site's
#: through the file's usernames. The search index writes a file's names by them, and a word a
#: held alias holds is looked for again by them: one text, so the two cannot come apart.
ALIAS_OF_A_PERSON_ON = "asset_people ap JOIN people_aliases al ON al.person_id = ap.person_id"
ALIAS_OF_A_SITE_ON = (
    "asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN site_aliases pa ON pa.site_id = ac.site_id"
)


#: Every file under a Site, person, tag or folder kept local, uncorrelated so SQLite builds it
#: once. The folder arm starts from the marked folders (a partial index), reaches every folder
#: inside each through `folder_ancestry`, and takes the copies there: any copy of a file inside a
#: marked folder keeps the file, since the bytes are the same wherever they sit.
KEPT_LOCAL_FILES = (
    "SELECT ap.asset_id FROM asset_people ap"  # noqa: S608
    " JOIN people p ON p.id = ap.person_id AND p.keep_local = 1"
    " UNION SELECT atg.asset_id FROM asset_tags atg"
    " JOIN tags t ON t.id = atg.tag_id AND t.keep_local = 1"
    " UNION SELECT aa.asset_id FROM asset_usernames aa"
    " JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN (" + SITE_REACH + ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id AND pl.keep_local = 1"
    " UNION SELECT fl.asset_id FROM folders kf"
    " CROSS JOIN folder_ancestry fan ON fan.ancestor_id = kf.id"
    " CROSS JOIN asset_locations fl ON fl.folder_id = fan.folder_id"
    " WHERE kf.keep_local = 1"
)

#: Kept local by its own switch or by anything it is filed under.
KEPT_LOCAL_HERE = "(a.keep_local = 1 OR a.id IN (" + KEPT_LOCAL_FILES + "))"

#: The task whose files (`asset_ids`, or those of a kept `selection`) leave every wall while it
#: waits or runs: a delete.
FILES_LEAVING_TASK = "delete_files"

# Its rows that still take their files with nobody pressing: a person's pause or an end lists
# them again, so nothing stored can outlive the task.
_LEAVING_FROM = " FROM jobs j INDEXED BY ix_jobs_by_type"
_LEAVING_ROWS = (
    " WHERE j.type = '" + FILES_LEAVING_TASK + "'"
    " AND j.state IN ('queued', 'running', 'blocked', 'paused')"
    " AND (j.state <> 'paused' OR j.stop_wanted = 'benchmark')"
)
FILES_LEAVING = "EXISTS (SELECT 1" + _LEAVING_FROM + _LEAVING_ROWS + ")"

# The files unticked in each waiting delete of a whole selection, beside their task: one unticked
# in one selection may be in another's. Read once, never for each file.
_SPARED = (
    "SELECT j.id || spared.value"
    + _LEAVING_FROM
    + " CROSS JOIN json_each(j.payload, '$.selection.except_ids') spared"
    + _LEAVING_ROWS
    + " AND spared.type = 'text'"
)
# Read once per statement; text only, as one NULL in a NOT IN list leaves every file out.
_HELD_IDS = (
    "SELECT held.value"
    + _LEAVING_FROM
    + " CROSS JOIN json_each(j.payload, '$.asset_ids') held"
    + _LEAVING_ROWS
    + " AND held.type = 'text' UNION ALL SELECT held.value"
    + _LEAVING_FROM
    + " CROSS JOIN selection_pages p ON p.selection_id = json_extract(j.payload, '$.selection.id')"
    " CROSS JOIN json_each(p.files) held"
    + _LEAVING_ROWS
    + " AND held.type = 'text' AND j.id || held.value NOT IN ("
    + _SPARED
    + ")"
)
NOT_LEAVING = "a.id NOT IN (" + _HELD_IDS + ")"
LEAVING = "a.id IN (" + _HELD_IDS + ")"

#: What a viewer who is no admin is shown, as a statement starts from it. The one-row list in
#: front has no statistics, and SQLite builds a filter over a whole table it is about to look rows
#: up in only while every table before it has them: so a lookup stays one seek per file of theirs.
THEIR_FILES = "json_each('[0]') lead CROSS JOIN viewer_assets fv"

_JOINED = re.compile(r"\n( *)JOIN ")
_JOINED_BY_ID = re.compile(r"CROSS JOIN (\w+) (\w+) ON \2\.id = ")


def by_its_id(joins: str) -> str:
    """Each thing joined by its id reached through its primary key: a table of few rows would
    otherwise be read whole for every row before it."""
    return _JOINED_BY_ID.sub(
        r"CROSS JOIN \1 \2 INDEXED BY sqlite_autoindex_\1_1 ON \2.id = ", joins
    )


def from_theirs(joins: str) -> str:
    """Joins read in the order written, for a statement that starts from a viewer's own rows:
    each link is reached from the row before it, and a thing by its id (`by_its_id`)."""
    return by_its_id(_JOINED.sub(r"\n\1CROSS JOIN ", joins))


#: `KEPT_LOCAL_FILES` among one viewer's own files, for anybody but an admin: each arm starts
#: from the files they are shown and reaches what a file is under from the file, so no arm lists
#: a link of a file they are not shown.
_THEIR_KEPT_LOCAL_FILES = by_its_id(
    "SELECT ap.asset_id FROM "  # noqa: S608
    + THEIR_FILES
    + " CROSS JOIN asset_people ap ON ap.asset_id = fv.asset_id"
    " CROSS JOIN people p ON p.id = ap.person_id AND +p.keep_local = 1"
    " WHERE fv.user_id = :viewer"
    " UNION SELECT atg.asset_id FROM "
    + THEIR_FILES
    + " CROSS JOIN asset_tags atg ON atg.asset_id = fv.asset_id"
    " CROSS JOIN tags t ON t.id = atg.tag_id AND +t.keep_local = 1"
    " WHERE fv.user_id = :viewer"
    " UNION SELECT aa.asset_id FROM "
    + THEIR_FILES
    + " CROSS JOIN asset_usernames aa ON aa.asset_id = fv.asset_id"
    " CROSS JOIN usernames ac ON ac.id = aa.username_id"
    " WHERE fv.user_id = :viewer AND "
    + SITE_KEPT_LOCAL_ABOVE.format(site="ac.site_id")
    + " UNION SELECT fl.asset_id FROM "
    + THEIR_FILES
    + " CROSS JOIN asset_locations fl ON fl.asset_id = fv.asset_id"
    " CROSS JOIN folder_ancestry fan ON fan.folder_id = fl.folder_id"
    " CROSS JOIN folders kf ON kf.id = fan.ancestor_id AND +kf.keep_local = 1"
    " WHERE fv.user_id = :viewer"
)

#: `KEPT_LOCAL_HERE` for anybody but an admin.
THEIR_KEPT_LOCAL_HERE = "(a.keep_local = 1 OR a.id IN (" + _THEIR_KEPT_LOCAL_FILES + "))"

#: Who made one file. A download counts only if it began no later than a minute after the file
#: arrived; the minute is slack for a clock that steps backwards.
FILE_MADE_BY = (
    "CASE WHEN EXISTS (SELECT 1 FROM produced_files mb WHERE mb.asset_id = a.id"
    " AND mb.operation = 'compress') THEN 'compress'"
    " WHEN EXISTS (SELECT 1 FROM produced_files mb WHERE mb.asset_id = a.id) THEN 'edit'"
    # Uncorrelated: built once from the swaps, not by reading every decision of every file.
    " WHEN a.id IN (SELECT ms.subject_id FROM workbench_decisions md"
    " CROSS JOIN workbench_decision_subjects ms ON ms.decision_id = md.id AND ms.kind = 'asset'"
    " WHERE md.actor_id = 'swap' AND md.verb = 'added' AND md.actor_kind = 'sift') THEN 'swap'"
    " WHEN EXISTS (SELECT 1 FROM downloads mdl WHERE mdl.asset_id = a.id"
    " AND mdl.state = 'done' AND mdl.created_at <= a.added_at + 60) THEN 'download'"
    " ELSE 'library' END"
)

#: Every file `FILE_MADE_BY` may give a value other than `library`, listed from the few records
#: of making one.
FILES_MADE_HERE = (
    "SELECT mb.asset_id FROM produced_files mb"
    " UNION SELECT ms.subject_id FROM workbench_decisions md"
    " CROSS JOIN workbench_decision_subjects ms ON ms.decision_id = md.id AND ms.kind = 'asset'"
    " WHERE md.actor_id = 'swap' AND md.verb = 'added' AND md.actor_kind = 'sift'"
    " UNION SELECT mdl.asset_id FROM downloads mdl"
    " WHERE mdl.state = 'done' AND mdl.asset_id IS NOT NULL"
)

#: `KEPT_LOCAL_FILES` over `keep_from_swaps`.
KEPT_FROM_SWAPS_FILES = (
    "SELECT ap.asset_id FROM asset_people ap"  # noqa: S608
    " JOIN people p ON p.id = ap.person_id AND p.keep_from_swaps = 1"
    " UNION SELECT atg.asset_id FROM asset_tags atg"
    " JOIN tags t ON t.id = atg.tag_id AND t.keep_from_swaps = 1"
    " UNION SELECT aa.asset_id FROM asset_usernames aa"
    " JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN (" + SITE_REACH + ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id AND pl.keep_from_swaps = 1"
    " UNION SELECT fl.asset_id FROM folders kf"
    " CROSS JOIN folder_ancestry fan ON fan.ancestor_id = kf.id"
    " CROSS JOIN asset_locations fl ON fl.folder_id = fan.folder_id"
    " WHERE kf.keep_from_swaps = 1"
)

#: Kept out of swaps by its own mark or by anything it is filed under.
KEPT_FROM_SWAPS_HERE = "(a.keep_from_swaps = 1 OR a.id IN (" + KEPT_FROM_SWAPS_FILES + "))"


def guest_shelf(collection: str, also: str = "") -> str:
    return (
        "EXISTS (SELECT 1 FROM collections gso JOIN users gsu ON gsu.id = gso.owner_id"  # noqa: S608
        f" WHERE gso.id = {collection} AND gsu.role <> 'admin'{also})"
    )


def foreign_shelf(collection: str, viewer: str = ":viewer") -> str:
    return guest_shelf(collection, f" AND gsu.id <> {viewer}")


def guest_owner(owner: str) -> str:
    return f"EXISTS (SELECT 1 FROM users gou WHERE gou.id = {owner} AND gou.role <> 'admin')"  # noqa: S608


def foreign_owner(owner: str, viewer: str = ":viewer") -> str:
    return f"({owner} <> {viewer} AND {guest_owner(owner)})"


# Read on the People wall and the Files wall, so one row means one set on both.

#: Whole years, as `_age_from` counts them; under 18 or over 120 is a wrong birthdate.
AGE_YEARS = (
    "CASE WHEN date({col}) IS NULL THEN NULL"
    " WHEN date({col}) > date('now', '-18 years') THEN NULL"
    " WHEN date({col}) < date('now', '-120 years') THEN NULL"
    " ELSE CAST(CAST(strftime('%Y', 'now') AS INTEGER)"
    " - CAST(strftime('%Y', date({col})) AS INTEGER)"
    " - (strftime('%m-%d', 'now') < strftime('%m-%d', date({col}))) AS TEXT) END"
)

#: Whether `{age}` falls between two whole numbers; one age is a span of one.
AGE_WITHIN = "CAST({age} AS INTEGER) BETWEEN {{}} AND {{}}"

#: When a stash-box was last asked, as days back from now: `{at}` is a time, never NULL here.
ASKED_BANDS = (
    " WHEN {at} >= CAST(strftime('%s', 'now') AS INTEGER) - 86400 THEN 'today'"
    " WHEN {at} >= CAST(strftime('%s', 'now') AS INTEGER) - 604800 THEN 'week'"
    " WHEN {at} >= CAST(strftime('%s', 'now') AS INTEGER) - 2592000 THEN 'month'"
    " ELSE 'older' END"
)

#: Ten-centimetre bands, the step heights are read in, with the sparse ends named.
HEIGHT_BAND = (
    "CASE WHEN {col} IS NULL OR CAST({col} AS INTEGER) <= 0 THEN NULL"
    " WHEN CAST({col} AS INTEGER) < 150 THEN '<150'"
    " WHEN CAST({col} AS INTEGER) >= 200 THEN '200+'"
    " ELSE CAST((CAST({col} AS INTEGER) / 10) * 10 AS TEXT) || '-'"
    " || CAST((CAST({col} AS INTEGER) / 10) * 10 + 9 AS TEXT) END"
)
