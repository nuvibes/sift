# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run's History line counts for each reader: the files in Hidden are left out while Hidden
is locked. The runs are closed by the real ledger and the lines said by the feed's own builder."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import run_failures
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.run_files import files_among
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import create_user
from sift.testing.library import seed_root

pytestmark = pytest.mark.integration

NEVER_THERE = "01HX00000000000000000GONE1"
WHY = "It couldn't be read."


@dataclass
class Library:
    """A library of made-up files, one admin's Hidden, and the runs over them."""

    database: Database
    access: Repository
    admin: Viewer

    async def files(self, *names: str, hidden: int = 0) -> list[str]:
        """Files of these names, the first `hidden` of them in the admin's Hidden."""
        ids = [new_id() for _name in names]
        for at, (one, name) in enumerate(zip(ids, names, strict=True)):
            await self.database.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
                " VALUES (?, ?, 'video', ?, 0)",
                (one, f"digest-{one}", name),
            )
            await self.database.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, 'root', 'folder', ?, ?, 0, 0)",
                (new_id(), one, name, name),
            )
            await self.hide(one, at < hidden)
        return ids

    async def hide(self, asset_id: str, hidden: bool = True, *, by: str | None = None) -> None:
        await self.database.execute(
            "INSERT INTO asset_user_state (user_id, asset_id, hidden, updated_at) VALUES (?, ?, ?, 0)"
            " ON CONFLICT DO UPDATE SET hidden = excluded.hidden",
            (by or self.admin.id, asset_id, int(hidden)),
        )

    async def give_pin(self) -> None:
        await self.database.execute(
            "UPDATE users SET pin_hash = 'x' WHERE id = ?", (self.admin.id,)
        )

    async def scan(
        self, done: list[tuple[str | None, bool]], unreadable: tuple[str, ...] = ()
    ) -> None:
        """A scan's run: each file it finished, and whether it was new; then those that failed."""
        book = Ledger(self.database, families_of={"probe": Family.SCAN})
        for asset_id, new in done:
            book.finished("probe", duration_ms=1, ok=True, asset_id=asset_id, arrived=new)
            await book.settle({"probe": 1}, settings={})
        for one in unreadable:
            book.finished("probe", duration_ms=1, ok=False, failed_with="broken", asset_id=one)
        await book.settle({}, settings={})

    async def ran(self, **payload: Any) -> None:
        """A run's line as an earlier Sift wrote it."""
        async with self.database.write() as connection:
            await record_event(
                connection,
                actor=Actor.sift(),
                verb="ran",
                subject=Subject("run", new_id(), "Scan"),
                payload=json.dumps({"seconds": 42, **payload}),
            )

    async def line(self, **reader: Any) -> tuple[str, list[str]]:
        """The run's line for the admin, Hidden locked unless said, and what it opens to."""
        viewer = replace(self.admin, **reader)
        presses, _total = await presses_recent(self.database, viewer, verb="ran")
        (event,) = [press.event for press in presses]
        ran = await files_among(self.database, self.access, viewer, [event], {})
        said = say.feed_line(
            "ran",
            by="You",
            subjects=[("run", say.Piece(event.subjects[0].name or ""))],
            payload={**say.payload_of(event.payload), "seconds": 42},
            ran=ran[event.id],
        )
        return "".join(one.text for one in said.pieces), [one.words for one in said.groups]


@pytest.fixture
async def library(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> Library:
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0)
    path = temp_db.path
    await asyncio.to_thread(
        partial(
            seed_root, path, "root", folder_id="folder", path=path.parent / "clips", name="clips"
        )
    )
    return Library(temp_db, access, await create_user(temp_db, Role.ADMIN))


@pytest.mark.parametrize("kept", [100, 2])
async def test_the_files_in_hidden_are_left_out_until_it_is_open(
    library: Library, monkeypatch: pytest.MonkeyPatch, kept: int
) -> None:
    """Whether they are among the files listed or past them."""
    monkeypatch.setattr(run_failures, "DONE_KEPT", kept)
    files = await library.files("a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4", hidden=3)
    await library.scan([(one, at != 1) for at, one in enumerate(files)])

    line, opens = await library.line()
    assert line == "You ran Scan in 42 s: 2 files, 2 new"
    assert opens == ["2 new files" if kept == 100 else "The newest 2 new files"]
    line, _opens = await library.line(show_hidden=True)
    assert line == "You ran Scan in 42 s: 5 files, 4 new"


async def test_a_locked_tile_does_not_put_a_hidden_file_back_in_the_line(library: Library) -> None:
    """Hidden shown as locked tiles says a file is there, and never its name."""
    await library.scan([(one, True) for one in await library.files("sealed", "beach", hidden=1)])
    assert await library.line(concealment=Concealment.PLACEHOLDER) == (
        "You ran Scan in 42 s: 1 file, 1 new",
        ["1 new file"],
    )


async def test_what_another_admin_hid_is_counted(library: Library) -> None:
    other = await create_user(library.database, Role.ADMIN)
    beach, dune = await library.files("beach.mp4", "dune.mp4")
    await library.hide(dune, by=other.id)
    await library.give_pin()
    await library.scan([(beach, False), (dune, False)])
    assert (await library.line())[0] == "You ran Scan in 42 s: 2 files, none new"


async def test_a_file_hidden_or_shown_again_since_is_counted_as_it_is_now(library: Library) -> None:
    beach, dune, cove = await library.files("beach.mp4", "dune.mp4", "cove.mp4", hidden=1)
    await library.scan([(one, True) for one in (beach, dune, cove)])
    assert (await library.line())[0].endswith(": 2 files, 2 new")
    await library.hide(dune)
    assert (await library.line())[0].endswith(": 1 file, 1 new")
    await library.hide(beach, False)
    await library.hide(dune, False)
    assert (await library.line())[0].endswith(": 3 files, 3 new")


async def test_past_the_list_a_file_is_counted_as_it_was_when_the_run_ended(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_failures, "DONE_KEPT", 1)
    sealed, early, last = await library.files("sealed.mp4", "early.mp4", "last.mp4", hidden=1)
    await library.scan([(one, True) for one in (sealed, early, last)])
    await library.hide(early)
    line, opens = await library.line()
    assert (line.partition(": ")[2], opens) == ("2 files, 2 new", ["The newest new file"])


async def test_a_file_deleted_since_is_counted_unless_it_was_in_hidden(library: Library) -> None:
    sealed, beach, dune = await library.files("sealed.mp4", "beach.mp4", "dune.mp4", hidden=1)
    await library.scan([(one, True) for one in (sealed, beach, dune)])
    # So that there is something in Hidden still.
    await library.files("other.mp4", hidden=1)
    await library.database.execute("DELETE FROM assets WHERE id IN (?, ?)", (sealed, beach))
    line, opens = await library.line()
    assert (line.partition(": ")[2], opens) == (
        "2 files, 2 new",
        ["1 new file", "1 file since deleted"],
    )
    line, opens = await library.line(show_hidden=True)
    assert (line.partition(": ")[2], opens) == (
        "3 files, 3 new",
        ["1 new file", "2 files since deleted"],
    )


@pytest.mark.parametrize("pin", [False, True])
async def test_a_run_whose_every_file_was_deleted_says_so_where_its_count_opens(
    library: Library, pin: bool
) -> None:
    files = await library.files("beach.mp4", "dune.mp4")
    if pin:
        await library.give_pin()
    await library.scan([(one, False) for one in files])
    await library.database.execute("DELETE FROM assets")
    assert await library.line() == (
        "You ran Scan in 42 s: 2 files, none new",
        ["2 files since deleted"],
    )


async def test_past_the_list_the_deleted_ones_are_said_to_be_among_the_newest(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line keeps its newest files alone, so nobody knows how many of the rest are gone."""
    monkeypatch.setattr(run_failures, "DONE_KEPT", 3)
    files = await library.files("a.mp4", "b.mp4", "c.mp4", "d.mp4", "e.mp4")
    await library.scan([(one, True) for one in files])
    await library.database.execute("DELETE FROM assets WHERE id IN (?, ?)", (files[0], files[4]))
    assert await library.line() == (
        "You ran Scan in 42 s: 5 files, 5 new",
        ["The newest 2 new files", "1 of the newest files since deleted"],
    )


async def test_a_run_over_one_file_since_deleted_says_it_once(library: Library) -> None:
    (beach,) = await library.files("beach.mp4")
    await library.scan([(beach, True)])
    await library.database.execute("DELETE FROM assets")
    assert await library.line() == ("You ran Scan in 42 s: beach.mp4 (since deleted), new", [])


async def test_a_file_a_run_finished_twice_is_left_out_twice(library: Library) -> None:
    sealed, beach = await library.files("sealed.mp4", "beach.mp4", hidden=1)
    await library.scan([(sealed, True), (sealed, False), (beach, False)])
    assert (await library.line())[0] == "You ran Scan in 42 s: 1 file, none new"


async def test_a_run_whose_every_file_is_in_hidden_says_no_count(library: Library) -> None:
    sealed, buried = await library.files("sealed.mp4", "buried.mp4", hidden=2)
    await library.scan([(sealed, True), (buried, True)])
    assert await library.line() == ("You ran Scan in 42 s", [])


async def test_a_run_over_one_file_in_hidden_says_no_count(library: Library) -> None:
    (sealed,) = await library.files("sealed.mp4", hidden=1)
    await library.scan([(sealed, True)])
    assert await library.line() == ("You ran Scan in 42 s", [])
    line, _opens = await library.line(show_hidden=True)
    assert line == "You ran Scan in 42 s: sealed.mp4, new"


async def test_a_run_that_did_not_name_every_file_says_no_count_while_hidden_is_locked(
    library: Library,
) -> None:
    (beach,) = await library.files("beach.mp4")
    await library.scan([(beach, True), (None, False)])
    # Nobody without a PIN has hidden anything.
    assert (await library.line())[0].endswith(": 2 files, 1 new")
    await library.give_pin()
    assert (await library.line())[0] == "You ran Scan in 42 s"
    assert (await library.line(show_hidden=True))[0].endswith(": 2 files, 1 new")


@pytest.mark.parametrize(
    ("was", "extent"),
    [
        ({}, "8 files, 4 new"),
        ({"each": {"new": {"ids": []}, "files": {"ids": []}}}, "8 files, 4 new"),
        ({"only": [NEVER_THERE, "x.mp4"]}, "x.mp4 (since deleted), new"),
    ],
)
async def test_a_run_from_before_hidden_was_recorded_says_no_count_while_it_is_locked(
    library: Library, was: dict[str, Any], extent: str
) -> None:
    await library.ran(files=8, new=4, jobs_failed=6, **was)
    assert (await library.line())[0] == "You ran Scan in 42 s: 8 files, 4 new, 6 failed"
    await library.give_pin()
    assert await library.line() == ("You ran Scan in 42 s", [])
    line, opens = await library.line(show_hidden=True)
    assert (line, len(opens)) == (f"You ran Scan in 42 s: {extent}, 6 failed", 1)


async def test_the_failures_past_those_listed_leave_out_the_files_in_hidden(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_failures, "FAILED_KEPT", 1)
    files = await library.files("a.mp4", "b.mp4", "c.mp4", "d.mp4", hidden=2)
    await library.scan([], unreadable=tuple(files))
    line, opens = await library.line()
    assert line == "You ran Scan in 42 s: 2 files, none new, 2 failed"
    assert opens[-1].startswith("The newest 1 of 2 files:")
    line, opens = await library.line(show_hidden=True)
    assert line.endswith(": 4 files, none new, 4 failed")
    assert opens[-1].startswith("The newest 1 of 4 files:")


async def test_failures_from_before_hidden_was_recorded_count_only_those_listed(
    library: Library,
) -> None:
    (beach,) = await library.files("beach.mp4")
    rows = [{"why": WHY, "n": 7, "files": [[beach, "beach.mp4", []]]}]
    others = [{"why": "The folder went away.", "n": 2}]
    await library.ran(files=20, failed={"total": 12, "files": rows, "others": others})
    await library.give_pin()
    assert await library.line() == (
        "You ran Scan in 42 s: 3 failed",
        [WHY, "2 times: The folder went away."],
    )


async def test_a_page_with_no_run_of_files_asks_nothing_about_hidden(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    await library.ran(outcome="done")
    asked: list[str] = []
    fetch: Callable[..., Awaitable[Any]] = library.database.fetch_all

    async def heard(statement: Any, params: Any = ()) -> Any:
        asked.append(str(statement))
        return await fetch(statement, params)

    monkeypatch.setattr(library.database, "fetch_all", heard)
    await library.line()
    assert not [one for one in asked if "u.pin_hash" in one]
