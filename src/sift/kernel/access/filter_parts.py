# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

from sift.kernel.access.sites import SITE_KEPT_LOCAL_ABOVE, SITE_REACH


class ConstraintError(ValueError):
    pass


ALIAS_OF_A_PERSON_ON = "asset_people ap JOIN people_aliases al ON al.person_id = ap.person_id"
ALIAS_OF_A_SITE_ON = (
    "asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN site_aliases pa ON pa.site_id = ac.site_id"
)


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

KEPT_LOCAL_HERE = "(a.keep_local = 1 OR a.id IN (" + KEPT_LOCAL_FILES + "))"

FILES_LEAVING_TASK = "delete_files"

_LEAVING_FROM = " FROM jobs j INDEXED BY ix_jobs_by_type"
_LEAVING_ROWS = (
    " WHERE j.type = '" + FILES_LEAVING_TASK + "'"
    " AND j.state IN ('queued', 'running', 'blocked', 'paused')"
    " AND (j.state <> 'paused' OR j.stop_wanted = 'benchmark')"
)
FILES_LEAVING = "EXISTS (SELECT 1" + _LEAVING_FROM + _LEAVING_ROWS + ")"

_SPARED = (
    "SELECT j.id || spared.value"
    + _LEAVING_FROM
    + " CROSS JOIN json_each(j.payload, '$.selection.except_ids') spared"
    + _LEAVING_ROWS
    + " AND spared.type = 'text'"
)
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

# quirk: SQLite builds a filter over a whole table only while every table before it has statistics
THEIR_FILES = "json_each('[0]') lead CROSS JOIN viewer_assets fv"

_JOINED = re.compile(r"\n( *)JOIN ")
_JOINED_BY_ID = re.compile(r"CROSS JOIN (\w+) (\w+) ON \2\.id = ")


def by_its_id(joins: str) -> str:
    # quirk: SQLite may read a table of few rows whole for every outer row instead of seeking by its key
    return _JOINED_BY_ID.sub(
        r"CROSS JOIN \1 \2 INDEXED BY sqlite_autoindex_\1_1 ON \2.id = ", joins
    )


def from_theirs(joins: str) -> str:
    return by_its_id(_JOINED.sub(r"\n\1CROSS JOIN ", joins))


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

THEIR_KEPT_LOCAL_HERE = "(a.keep_local = 1 OR a.id IN (" + _THEIR_KEPT_LOCAL_FILES + "))"

FILE_MADE_BY = (
    "CASE WHEN EXISTS (SELECT 1 FROM produced_files mb WHERE mb.asset_id = a.id"
    " AND mb.operation = 'compress') THEN 'compress'"
    " WHEN EXISTS (SELECT 1 FROM produced_files mb WHERE mb.asset_id = a.id) THEN 'edit'"
    " WHEN a.id IN (SELECT ms.subject_id FROM workbench_decisions md"
    " CROSS JOIN workbench_decision_subjects ms ON ms.decision_id = md.id AND ms.kind = 'asset'"
    " WHERE md.actor_id = 'swap' AND md.verb = 'added' AND md.actor_kind = 'sift') THEN 'swap'"
    " WHEN EXISTS (SELECT 1 FROM downloads mdl WHERE mdl.asset_id = a.id"
    " AND mdl.state = 'done' AND mdl.created_at <= a.added_at + 60) THEN 'download'"
    " ELSE 'library' END"
)

FILES_MADE_HERE = (
    "SELECT mb.asset_id FROM produced_files mb"
    " UNION SELECT ms.subject_id FROM workbench_decisions md"
    " CROSS JOIN workbench_decision_subjects ms ON ms.decision_id = md.id AND ms.kind = 'asset'"
    " WHERE md.actor_id = 'swap' AND md.verb = 'added' AND md.actor_kind = 'sift'"
    " UNION SELECT mdl.asset_id FROM downloads mdl"
    " WHERE mdl.state = 'done' AND mdl.asset_id IS NOT NULL"
)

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


AGE_YEARS = (
    "CASE WHEN date({col}) IS NULL THEN NULL"
    " WHEN date({col}) > date('now', '-18 years') THEN NULL"
    " WHEN date({col}) < date('now', '-120 years') THEN NULL"
    " ELSE CAST(CAST(strftime('%Y', 'now') AS INTEGER)"
    " - CAST(strftime('%Y', date({col})) AS INTEGER)"
    " - (strftime('%m-%d', 'now') < strftime('%m-%d', date({col}))) AS TEXT) END"
)

AGE_WITHIN = "CAST({age} AS INTEGER) BETWEEN {{}} AND {{}}"

ASKED_BANDS = (
    " WHEN {at} >= CAST(strftime('%s', 'now') AS INTEGER) - 86400 THEN 'today'"
    " WHEN {at} >= CAST(strftime('%s', 'now') AS INTEGER) - 604800 THEN 'week'"
    " WHEN {at} >= CAST(strftime('%s', 'now') AS INTEGER) - 2592000 THEN 'month'"
    " ELSE 'older' END"
)

HEIGHT_BAND = (
    "CASE WHEN {col} IS NULL OR CAST({col} AS INTEGER) <= 0 THEN NULL"
    " WHEN CAST({col} AS INTEGER) < 150 THEN '<150'"
    " WHEN CAST({col} AS INTEGER) >= 200 THEN '200+'"
    " ELSE CAST((CAST({col} AS INTEGER) / 10) * 10 AS TEXT) || '-'"
    " || CAST((CAST({col} AS INTEGER) / 10) * 10 + 9 AS TEXT) END"
)
