# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every column that names a person, a username, a Site or a tag without a foreign key is placed.

A foreign key is found by `test_a_refusal_takes_back_what_it_filed`. A column that names one of
these by id alone (a grant, the ledger, a kept count) is invisible to it, so a door that lets a row
go would delete something such a column still holds. Each one is placed here: asked as a holder
(`holding.NOT_DECLARED`, or the ledger every door reads), or said not to hold, with why. A new one
fails until it is placed.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

import sift.main  # noqa: F401 (imported for its side effect: every component registers its schema)
from sift.kernel.access import ObjectType
from sift.kernel.access.catalog import NOT_DECLARED, SHELL_TABLES
from sift.kernel.db import Database

pytestmark = [pytest.mark.gate, pytest.mark.anyio]

#: A column's name that may hold the id of a person, a username, a Site or a tag.
_NAMES = re.compile(
    r"(^|_)(person|site|tag|username|object|subject|keeping|losing)_ids?$|^site_ids$"
)

#: Asked by `holding.held_among` as the ledger: an act of a person on the row holds it.
LEDGER = frozenset(
    {
        ("workbench_decision_subjects", "subject_id"),
        ("workbench_decisions", "object_id"),
    }
)

#: Named and never holding, each with why.
NOT_HOLDING: dict[tuple[str, str], str] = {
    ("face_disagreements", "person_id"): "kept by its rule from the filings, which hold her",
    ("face_names_set_aside", "person_id"): "a name a model switch took off, until History says so",
    ("face_pile_near", "person_id"): "a kept likeness, read again whenever her faces move",
    ("face_reference_counts", "person_id"): "a kept count of her pictures",
    ("face_reference_moves", "person_id"): "when her pictures last moved; stays when they go",
    ("file_departures", "site_ids"): "a record of files that left, as History keeps one",
    ("merging", "keeping_id"): "a merge under way, pressed by a person: on the ledger",
    ("merging", "losing_id"): "a merge under way, pressed by a person: on the ledger",
    (
        "opinions",
        "subject_id",
    ): "what a User thought, as it changed; today's holds (`*_user_state`)",
    (
        "viewer_arrivals",
        "object_id",
    ): "what newly reached a guest, let go by the pass that tells it",
    ("viewer_entity_counts", "object_id"): "a kept count per User",
    ("viewer_partner_counts", "object_id"): "a kept count per User",
    ("visibility_filing", "object_id"): "what each User may see, kept from the filings",
    ("visibility_hiding", "object_id"): "a hide under way, let go when it ends or is shown again",
    ("visibility_members", "object_id"): "what each User may see, kept from the filings",
    (
        "visibility_summed_things",
        "object_id",
    ): "what a large hide still owes, added up by thing; emptied as it is folded into the counts",
    ("visibility_move", "object_id"): "a move waiting on its counts, let go with its last file",
    ("workbench_press_objects", "object_id"): "a press's totals, kept from the ledger",
    ("workbench_press_subjects", "subject_id"): "a press's totals, kept from the ledger",
}

_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
_COLUMNS = "SELECT name FROM pragma_table_info(?)"
_KEYS = 'SELECT "from" AS col FROM pragma_foreign_key_list(?)'


@pytest.fixture
async def library(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(tmp_path / "library.sqlite3")
    await database.connect()
    await database.initialize_schema()
    yield database
    await database.close()


async def _undeclared(library: Database) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for table in [str(row["name"]) for row in await library.fetch_all(_TABLES, ())]:
        keys = {str(row["col"]) for row in await library.fetch_all(_KEYS, (table,))}
        for row in await library.fetch_all(_COLUMNS, (table,)):
            column = str(row["name"])
            if _NAMES.search(column) and column not in keys:
                found.add((table, column))
    return found


async def test_every_undeclared_pointer_is_placed(library: Database) -> None:
    asked = {(other, column) for placed in NOT_DECLARED.values() for other, column, _ in placed}
    found = await _undeclared(library)
    placed = asked | LEDGER | set(NOT_HOLDING)
    assert len(found) >= len(LEDGER), "the scan found nothing: it is not reading this library"
    assert sorted(found - placed) == [], "names a row with no foreign key and is not placed"
    assert sorted(placed - found) == [], "placed and not in this library"


def test_every_kind_a_grant_can_name_is_asked_of_the_grants() -> None:
    """One column names every kind by its `object_type`, so the scan above sees it once: each kind
    a grant can be on is checked here on its own."""
    granted = {kind for kind in SHELL_TABLES if kind in {one.value for one in ObjectType}}
    assert granted, "no kind a grant can name: the shell kinds or the grant's types moved"
    for kind in sorted(granted):
        asked = [
            rule
            for table, column, rule in NOT_DECLARED.get(SHELL_TABLES[kind], ())
            if (table, column) == ("acl_grants", "object_id")
        ]
        assert asked == [f"object_type = '{kind}'"], f"a grant on a {kind} does not hold it"
