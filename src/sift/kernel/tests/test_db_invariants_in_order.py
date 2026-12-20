# SPDX-License-Identifier: AGPL-3.0-or-later
"""The start invariants run by name, each after the ones it says it reads the work of."""

from __future__ import annotations

import pytest

from sift.kernel import db_schema
from sift.kernel.db import Connection

pytestmark = pytest.mark.unit


async def _nothing(_connection: Connection) -> None:
    return None


@pytest.fixture(autouse=True)
def _own_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_schema, "_INVARIANTS", {})
    monkeypatch.setattr(db_schema, "_RUNS_AFTER", {})


def test_an_invariant_runs_after_the_one_it_names_whatever_their_names() -> None:
    db_schema.register_schema_invariant("alpha", _nothing, after=["verdict"])
    db_schema.register_schema_invariant("beta", _nothing)
    db_schema.register_schema_invariant("verdict", _nothing)

    assert db_schema.invariants_in_order() == ["verdict", "alpha", "beta"]


def test_an_invariant_that_names_one_nobody_registered_still_runs() -> None:
    db_schema.register_schema_invariant("alpha", _nothing, after=["missing"])

    assert db_schema.invariants_in_order() == ["alpha"]


def test_two_invariants_that_wait_on_each_other_are_refused_at_the_start() -> None:
    db_schema.register_schema_invariant("alpha", _nothing, after=["beta"])
    db_schema.register_schema_invariant("beta", _nothing, after=["alpha"])

    with pytest.raises(ValueError, match="wait on each other"):
        db_schema.invariants_in_order()
