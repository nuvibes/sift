# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kept selections the statement ledger's walk makes, reads, acts on and lets go.

Everything the made library holds is selected twice, listed while the press waits and by the task,
and one tag goes on two kept pages of it. The tag's cost is a page's: over the whole library the
walk would take minutes to price the same statements. No page is sized by the clock, which would
make its steps the machine's.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db_writer import PagePacer
from sift.kernel.selections import store
from sift.kernel.selections.acting import ACT_ON_SELECTION
from sift.kernel.selections.tasks import SELECTIONS_PRUNE
from sift.kernel.wiring import DATABASE, QUEUE, part_of_app
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.statement_passes import ended_done, work

#: How many kept pages the tag goes on.
_PAGES = 2
_LESS_PAGES = "DELETE FROM selection_pages WHERE selection_id = ? AND page >= ?"
_FEWER_FILES = "UPDATE selections SET files = ? WHERE id = ?"
#: A tag no share or restrict names. One a guest was given shows them each file it lands on, and a
#: file newly shown is read whole: its cost would follow who the made library was shared with.
_GIVEN_TO_NOBODY = """
SELECT id FROM tags WHERE id NOT IN (SELECT object_id FROM acl_grants WHERE object_type = 'tag')
 ORDER BY id LIMIT 1
"""
_A_DAY_OLD = "UPDATE selections SET created_at = 0"

#: The tasks run here.
TASKS = (store.LIST_FILES, ACT_ON_SELECTION, SELECTIONS_PRUNE)

#: The labels of what a screen asks here.
SELECT, READ, CLEAR, TAG = (
    "POST /api/selections",
    "GET /api/selections/{id}",
    "DELETE /api/selections/{id}",
    "POST /api/assets/tags a selection",
)


def run(
    client: TestClient,
    app: Any,
    lib: FixtureLibrary,
    ask: Callable[..., Any],
    during: Callable[[str], AbstractContextManager[None]],
) -> None:
    """Select, read, act, clear and prune, each asked as a screen asks it or run as a worker does."""
    assert client.portal is not None
    call = client.portal.call

    def select(who: str, wall: str, *, waiting: bool) -> str:
        patch.setattr(store, "MOST_WHILE_WAITING", lib.files if waiting else 0)
        made = ask(who, SELECT, "POST", f"/api/selections?wall={wall}")
        assert made.status_code == 201, made.text
        assert made.json()["state"] == ("ready" if waiting else "listing")
        return str(made.json()["id"])

    async def worked(kind: str, job_id: str) -> None:
        with during(kind):
            await work(app, kind, job_id)
        await ended_done(app, kind, job_id)

    async def two_pages_of(kept: str) -> None:
        async with part_of_app(app, DATABASE).write() as connection:
            await connection.execute(_LESS_PAGES, (kept, _PAGES))
            await connection.execute(
                _FEWER_FILES, (min(lib.files, _PAGES * store.PAGE_FILES), kept)
            )

    async def nobodys_tag() -> str:
        found = await part_of_app(app, DATABASE).fetch_one(_GIVEN_TO_NOBODY)
        assert found is not None, "every tag of the made library was given to somebody"
        return str(found["id"])

    async def pruned() -> None:
        await part_of_app(app, DATABASE).execute(_A_DAY_OLD)
        await worked(SELECTIONS_PRUNE, await part_of_app(app, QUEUE).enqueue(SELECTIONS_PRUNE, {}))

    async def task_at(kept: str) -> str:
        held = await part_of_app(app, store.SELECTIONS)._row(kept)
        assert held.job_id is not None
        return str(held.job_id)

    def read(kept: str) -> None:
        assert ask("admin", READ, "GET", f"/api/selections/{kept}").status_code == 200

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(PagePacer, "held", lambda pacer, held_ms, *, carried=None: None)
        select("guest", "guest", waiting=True)
        listed = select("admin", "listed", waiting=False)
        call(worked, store.LIST_FILES, call(task_at, listed))
        read(listed)
        kept = select("admin", "kept", waiting=True)
        call(two_pages_of, kept)
        body = {"selection": {"id": kept}, "tag_ids": [call(nobodys_tag)], "add": True}
        pressed = ask("admin", TAG, "POST", "/api/assets/tags", body)
        assert pressed.status_code == 200, pressed.text
        call(worked, ACT_ON_SELECTION, pressed.json()["job_id"])
        read(kept)
        cleared = ask("admin", CLEAR, "DELETE", f"/api/selections/{listed}")
        assert cleared.status_code == 204, cleared.text
        call(pruned)
