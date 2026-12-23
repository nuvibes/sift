# SPDX-License-Identifier: AGPL-3.0-or-later
"""A counted thread asks each link row's receipt once, by the index on `taken`.

Grouped on directly, a correlated receipt (and a stash-box's name) is asked a second time for every
group when the row is written out, and that second time scans `taken` whole: a person named on
thousands of files by thousands of drawn receipts answered in half a second. Each counting read
names them in a derived row and groups outside it.
"""

from __future__ import annotations

import re

import pytest

from sift.kernel.access import history_entity, history_folds, history_person
from sift.kernel.db import Database
from sift.slices.stash_boxes.schema import initialize_stash_boxes
from sift.slices.workbench.schema import initialize_workbench

pytestmark = pytest.mark.anyio

_COUNTING = (
    ("named", history_person._NAMED),
    ("named, no box", history_person._NAMED_NO_BOX),
    ("ruled out", history_person._RULED_OUT),
    ("tagged", history_entity._TAG_FILES),
    ("tagged, no box", history_entity._TAG_FILES_NO_BOX),
    ("filed under a site", history_entity._SITE_FILES),
    ("filed under a site, no box", history_entity._SITE_FILES_NO_BOX),
)

#: The parameters each statement names, bound to anything: only the plan is read.
_PARAMETER = re.compile(r":(\w+)")


@pytest.mark.parametrize(("label", "statement"), _COUNTING, ids=[one for one, _ in _COUNTING])
async def test_each_row_s_receipt_and_box_are_asked_once(
    temp_db: Database, label: str, statement: str
) -> None:
    assert initialize_workbench is not None and initialize_stash_boxes is not None
    await temp_db.initialize_schema()
    bound = dict.fromkeys(_PARAMETER.findall(statement), "x") | {"drawn": "[]", "reveal": 0}
    plan = [
        str(row["detail"])
        # nosemgrep: sift-no-string-built-sql
        for row in await temp_db.fetch_all("EXPLAIN QUERY PLAN " + statement, bound)
    ]
    assert not [step for step in plan if step.startswith("SCAN t")], (label, plan)
    asked = [step for step in plan if step.startswith("CORRELATED SCALAR SUBQUERY")]
    assert len(asked) == len(set(asked)), (label, plan)


@pytest.mark.parametrize(
    "statement",
    [history_person._RULED_OUT, history_folds._REMOVALS_ON_A_FILE],
    ids=["the person's page", "the file's page"],
)
async def test_a_removal_s_files_are_read_from_its_receipt(
    temp_db: Database, statement: str
) -> None:
    """Sought by kind alone, one page's removals would walk every file on the record."""
    await temp_db.initialize_schema()
    bound = dict.fromkeys(_PARAMETER.findall(statement), "x") | {"drawn": "[]", "reveal": 0}
    plan = [
        str(row["detail"])
        # nosemgrep: sift-no-string-built-sql
        for row in await temp_db.fetch_all("EXPLAIN QUERY PLAN " + statement, bound)
    ]
    assert not [step for step in plan if step.endswith("ix_workbench_subject (kind=?)")], plan
