# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file a rule cannot move is not tried every few minutes for good: it is left after three tries,
the rule's row keeps saying why, and it is tried again when something about it changes."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import lanes, long_paths
from sift.kernel.access import Repository
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import Ended, Ending, JobQueue
from sift.slices.organize import left, transfer
from sift.slices.organize import service as organize_service
from sift.slices.organize.left import LEFT_FOR, TRIES, WHEN_AGAIN
from sift.slices.organize.moving import NOTHING_READY, Mover, register_mover
from sift.slices.organize.rules import Rule, RuleStore, Timing
from sift.slices.organize.service import Organizer
from sift.testing.fixtures import FakeClock

from .conftest import Library

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def two_disks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)


class _Task:
    """The job's context as a rule's run reads it."""

    def __init__(self, rule: Rule) -> None:
        self.job = SimpleNamespace(requested_by=None)
        self.payload: dict[str, Any] = {"rule_id": rule.id}

    async def set_units(self, units: int) -> None:
        return None

    async def report_progress(self, fraction: float) -> None:
        return None

    async def raise_if_canceled(self) -> None:
        return None

    def stopping(self) -> str | None:
        return None


async def _untold(ids: Sequence[str]) -> None:
    return None


@dataclass
class Watched:
    """A rule on `managed` to `second_managed`, one file it cannot move, and its looks."""

    mover: Mover
    rule: Rule
    clock: FakeClock
    source: Path
    target: Path
    copies: list[str]

    async def look(self) -> int:
        """One look, its task run at once; how many copies it tried to make."""
        before = len(self.copies)
        if await self.mover.look():
            await self.run()
        return len(self.copies) - before

    async def run(self) -> Ended | None:
        return await self.mover.run(_Task(self.rule))  # type: ignore[arg-type]

    async def looks(self, times: int) -> list[int]:
        return [await self.look() for _ in range(times)]

    async def said(self) -> str | None:
        rule = await self.mover.rules.get(self.rule.id)
        assert rule is not None
        return rule.said


@pytest.fixture
def made(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
) -> Callable[[], Mover]:
    def make() -> Mover:
        return Mover(
            organizer,
            RuleStore(temp_db, library_store),
            content_store,
            library_store,
            JobQueue(temp_db),
            access,
            temp_db,
            touched=_untold,
        )

    return make


@pytest.fixture
async def watched(
    made: Callable[[], Mover],
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Awaitable[Any]],
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> Watched:
    """`held.mp4`, whose copy fails while `Watched.copies` counts each try."""
    await temp_db.initialize_schema()
    mover = made()
    register_mover(mover)
    await add_file(managed, "held.mp4")
    ends = [await library_store.root_folder(one.root.id) for one in (managed, second_managed)]
    assert ends[0] is not None and ends[1] is not None
    rule = await mover.rules.put(ends[0].id, ends[1].id, Timing.FINISHED, now=1)
    copies: list[str] = []
    real = transfer.copy_checked

    def refused(source: Path, staging: Path) -> tuple[int, str]:
        copies.append(source.name)
        if source.name == "held.mp4":
            raise PermissionError(13, "The process cannot access the file", str(source), 32)
        return real(source, staging)

    monkeypatch.setattr(transfer, "copy_checked", refused)
    # Each task is run here, so none is left waiting to stand for the next.
    monkeypatch.setattr(mover, "_queue_rule", _nothing_queued)
    return Watched(mover, rule, clock, managed.path, second_managed.path, copies)


async def _nothing_queued(rule: Rule, *, by: str | None) -> str:
    return rule.id


# --- left, and said ---------------------------------------------------------------------------


async def test_a_file_that_cannot_move_is_left_after_three_tries_and_the_row_still_says_why(
    watched: Watched,
) -> None:
    assert await watched.looks(6) == [1, 1, 1, 0, 0, 0]
    assert TRIES == 3

    said = await watched.said()
    assert said is not None
    assert said.startswith("1 file stayed where it was: Sift couldn't copy the file")
    assert said.endswith(WHEN_AGAIN)


async def test_the_row_says_nothing_of_a_day_while_the_file_is_still_tried(
    watched: Watched,
) -> None:
    await watched.looks(2)

    said = await watched.said()
    assert said is not None and WHEN_AGAIN not in said


async def test_the_other_files_go_on_and_the_run_still_counts_the_one_left(
    watched: Watched, managed: Library, add_file: Callable[..., Awaitable[Any]]
) -> None:
    await watched.looks(TRIES)
    await add_file(managed, "b.mkv", source="accepted.mkv")

    ended = await watched.run()

    assert ended is not None and ended.ending is Ending.PARTLY
    assert ended.said is not None and ended.said.startswith("Moved 1 file")
    assert "1 file stayed where it was" in ended.said
    assert [one.name for one in watched.target.iterdir()] == ["b.mkv"]
    assert (await watched.said() or "").endswith(WHEN_AGAIN)


async def test_a_run_with_only_files_that_were_left_says_so(watched: Watched) -> None:
    await watched.looks(TRIES)

    ended = await watched.run()

    assert ended is not None and ended.ending is Ending.NOTHING_TO_DO
    assert ended.said is not None and ended.said.startswith("1 file stayed where it was")
    assert (await watched.said() or "").endswith(WHEN_AGAIN)


async def test_a_file_gone_from_the_folder_is_told_of_no_more(
    watched: Watched, temp_db: Database
) -> None:
    await watched.looks(TRIES + 1)
    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM asset_locations")

    assert await watched.look() == 0

    assert await watched.said() is None
    ended = await watched.run()
    assert ended == Ended(Ending.NOTHING_TO_DO, NOTHING_READY)


# --- tried again ------------------------------------------------------------------------------


async def _the_file_changes(watched: Watched) -> None:
    os.utime(watched.source / "held.mp4", (5, 5))


async def _a_day_passes(watched: Watched) -> None:
    watched.clock.advance(LEFT_FOR)


async def _move_now(watched: Watched) -> None:
    await watched.mover.press(watched.rule.id, by="somebody")


async def _the_rule_checks_less(watched: Watched) -> None:
    rule = watched.rule
    await watched.mover.rules.put(
        rule.folder_id, rule.target_folder_id, rule.timing, checked=not rule.checked, now=2
    )


@pytest.mark.parametrize(
    "change",
    [_the_file_changes, _a_day_passes, _move_now, _the_rule_checks_less],
    ids=["the file", "a day", "Move now", "the rule"],
)
async def test_a_file_that_was_left_is_tried_again_once_something_changes(
    watched: Watched, change: Callable[[Watched], Awaitable[None]]
) -> None:
    await watched.looks(TRIES + 1)

    await change(watched)

    assert await watched.look() == 1


async def test_a_file_waiting_for_its_name_goes_once_the_name_is_free(
    watched: Watched, managed: Library, add_file: Callable[..., Awaitable[Any]]
) -> None:
    await add_file(managed, "b.mkv", source="accepted.mkv")
    (watched.target / "b.mkv").write_bytes(b"another file")
    await watched.looks(TRIES + 1)
    said = await watched.said()
    assert said is not None and said.startswith("2 files stayed where they were.")

    (watched.target / "b.mkv").unlink()

    assert await watched.look() == 1
    assert (watched.target / "b.mkv").stat().st_size > len(b"another file")
    assert (await watched.said() or "").startswith("1 file stayed where it was")


async def test_a_day_is_not_up_a_second_early(watched: Watched) -> None:
    await watched.looks(TRIES)
    watched.clock.advance(LEFT_FOR - 1)
    assert await watched.look() == 0


async def test_a_restart_tries_every_file_again(
    watched: Watched, made: Callable[[], Mover], monkeypatch: pytest.MonkeyPatch
) -> None:
    await watched.looks(TRIES + 1)
    again = made()
    monkeypatch.setattr(again, "_queue_rule", _nothing_queued)

    watched.mover = again

    assert await watched.look() == 1


async def test_a_change_between_two_tries_starts_the_count_again(watched: Watched) -> None:
    await watched.looks(TRIES - 1)
    await _the_file_changes(watched)

    assert await watched.looks(TRIES + 1) == [1, 1, 1, 0]


async def test_a_disk_that_does_not_answer_is_no_change(
    watched: Watched, monkeypatch: pytest.MonkeyPatch
) -> None:
    await watched.looks(TRIES)

    async def silent(folder: Path, question: Callable[[], Any]) -> Any:
        raise lanes.StoppedAnswering(folder, "disk")

    monkeypatch.setattr(left, "ask", silent)
    assert await watched.look() == 0
    # And nothing is counted against a file while nobody can say what it was.
    watched.mover._left.forget(watched.rule.id)
    assert await watched.looks(TRIES + 1) == [1] * (TRIES + 1)


# --- a path too long --------------------------------------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="the limit is Windows' own")
async def test_a_path_that_would_be_too_long_is_left_at_once_and_the_file_is_named(
    watched: Watched,
    library_store: LibraryStore,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Awaitable[Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM asset_locations")
    name = "n" * (long_paths.LONGEST_PATH - len(str(watched.source)) - 5) + ".mp4"
    assert len(str(watched.source / name)) == long_paths.LONGEST_PATH
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: False)
    monkeypatch.setattr(transfer, "copy_checked", _never)
    await add_file(managed, name)
    # One folder more makes the path at the target too long.
    (watched.target / "deep").mkdir()
    deeper = await library_store.upsert_folder(second_managed.root.id, "deep")
    rule = watched.rule
    await watched.mover.rules.put(rule.folder_id, deeper.id, rule.timing, now=2)

    await watched.run()

    said = await watched.said()
    assert said is not None
    assert f'The full path of "{name}" in that folder would be too long' in said
    assert said.endswith(WHEN_AGAIN)
    assert await watched.mover.look() == 0


def _never(source: Path, staging: Path) -> tuple[int, str]:
    raise AssertionError("nothing is copied to a path that is too long")
