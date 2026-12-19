# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whose Loops a viewer is shown: their own, the machine's and an admin's, never another guest's."""

from __future__ import annotations

import pytest

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.loop_reach import loop_id_shown, loop_shown
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, create_user

# The rule under test is spliced in; it carries no values.
_MADE = (
    "WITH made(id, created_by) AS (VALUES ('mine', :guest), ('theirs', :other),"  # noqa: S608
    " ('machine', NULL), ('admins', :admin))"
    " SELECT made.id AS id FROM made WHERE " + loop_shown("made") + " ORDER BY made.id"
)


async def _shown(database: Database, viewer: Viewer, actors: Actors, other: Viewer) -> set[str]:
    who = {
        "viewer": viewer.id,
        "is_admin": int(viewer.is_admin),
        "guest": actors.guest.id,
        "other": other.id,
        "admin": actors.admin.id,
    }
    # nosemgrep: sift-no-string-built-sql (module constants)
    rows = await database.fetch_all(_MADE, who)
    return {str(row["id"]) for row in rows}


async def test_a_guest_is_shown_their_own_the_machines_and_an_admins_loops_only(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    other = await create_user(temp_db, Role.GUEST)

    assert await _shown(temp_db, actors.guest, actors, other) == {"mine", "machine", "admins"}
    assert await _shown(temp_db, other, actors, other) == {"theirs", "machine", "admins"}
    assert await _shown(temp_db, actors.admin, actors, other) == {
        "mine",
        "theirs",
        "machine",
        "admins",
    }


@pytest.mark.parametrize("alias", ["l.x", "l; DROP TABLE loops", "", "1l"])
def test_a_loop_alias_that_is_not_a_bare_name_is_refused(alias: str) -> None:
    with pytest.raises(ValueError, match="bare name"):
        loop_shown(alias)


@pytest.mark.parametrize("column", ["x.id) OR (1", "l.id = 1", ""])
def test_a_loop_id_that_is_not_a_column_is_refused(column: str) -> None:
    with pytest.raises(ValueError, match="column"):
        loop_id_shown(column)


def test_a_dotted_column_is_read_as_a_loop_id() -> None:
    assert "lsl.id = cl.loop_id" in loop_id_shown("cl.loop_id")
