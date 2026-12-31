# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass with work waiting and none of it running: what it says in place of In progress and a
time, and that the log says it too."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

from sift.kernel.db import Database
from sift.kernel.jobs import LaterFor, PutOff
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.slices.media_jobs import pooled
from sift.slices.media_jobs.activity_families import (
    LATER_WORDS,
    WAITING_FOR_FOLDER,
    WAITING_FOR_FOLDERS,
    WAITING_FOR_PASSES,
    Away,
    not_running,
    over_folders,
)
from sift.slices.media_jobs.activity_wire import Later, NamedFolder
from sift.slices.media_jobs.pass_row import FamilyOfWork

UNREACHABLE = Away(
    "Waiting to reconnect to the library folder (The system cannot find the "
    "file specified). Nothing was changed."
)


def _over(*names: str) -> list[Away]:
    """One waiting scan over each of these library folders."""
    return [Away(UNREACHABLE.words, NamedFolder(id=f"root-{one}", name=one)) for one in names]


def _row(
    label: str, types: list[str], *, outstanding: int, running: int, **more: Any
) -> FamilyOfWork:
    return FamilyOfWork(
        label=label,
        types=types,
        outstanding=outstanding,
        running=running,
        waiting=outstanding,
        quick_seconds=600,
        slow_seconds=1200,
        pace="The network share with Films is limiting the speed of this task.",
        task=None,
        **more,
    )


@pytest.fixture(autouse=True)
def _nothing_ran_before() -> None:
    pooled.LAST_RAN.clear()


def _pool(workers: int, *, found_nothing: bool = False) -> Any:
    return SimpleNamespace(concurrency=workers, found_nothing_within=lambda seconds: found_nothing)


def _rows() -> dict[str, FamilyOfWork]:
    return {
        "scan": _row("Scan", ["scan"], outstanding=11, running=0),
        "generate": _row("Generate", ["generate_file"], outstanding=658, running=3),
        "identify": _row("Identify", ["identify_file"], outstanding=1, running=0),
        "semantic": _row("Smart Search", ["semantic_describe"], outstanding=1, running=0),
    }


def test_a_pass_behind_every_worker_says_what_it_waits_for_and_no_time() -> None:
    answer = not_running(_rows(), _pool(3), {})
    for key in ("identify", "semantic"):
        row = answer[key]
        assert row.reason == WAITING_FOR_PASSES.format(tasks="Generate")
        assert (row.quick_seconds, row.slow_seconds, row.time_unknown, row.pace) == (
            None,
            None,
            None,
            None,
        )
    # The pass that runs keeps its words; a worker free between Generate's tasks changes nothing.
    assert answer["generate"].reason is None and answer["generate"].quick_seconds == 600
    assert not_running(_rows(), _pool(4), {})["identify"].reason == answer["identify"].reason
    assert not_running(_rows(), None, {})["identify"].reason is None


def test_a_pass_is_not_said_to_wait_for_others_while_a_worker_finds_nothing_to_take() -> None:
    """A worker that came back with nothing had this pass's tasks to take and could not: whatever
    holds them, it is not the passes that are running."""
    answer = not_running(_rows(), _pool(6, found_nothing=True), {})
    assert answer["identify"].reason is None and answer["semantic"].reason is None
    assert answer["identify"].quick_seconds == 600


def test_a_pass_that_ran_a_task_within_the_minute_is_not_said_to_wait() -> None:
    pooled.LAST_RAN["identify"] = time.monotonic() - 10
    assert not_running(_rows(), _pool(3), {})["identify"].reason is None
    pooled.LAST_RAN["identify"] = time.monotonic() - pooled.RAN_WITHIN - 1
    assert not_running(_rows(), _pool(3), {})["identify"].reason == "Waiting for Generate."
    assert pooled.LAST_RAN["generate"] >= pooled.LAST_RAN["identify"]
    # Generate between two of its tasks, none running this poll, still holds the workers.
    rows = _rows()
    rows["generate"] = rows["generate"].model_copy(update={"running": 0})
    rows["scan"] = rows["scan"].model_copy(update={"running": 3})
    assert not_running(rows, _pool(3), {})["semantic"].reason == WAITING_FOR_PASSES.format(
        tasks="Scan and Generate"
    )


def test_a_pass_whose_run_has_begun_keeps_its_words_between_tasks() -> None:
    ledger = SimpleNamespace(
        open_run=lambda family: object() if family is Family.IDENTIFY else None
    )
    answer = not_running(_rows(), _pool(3), {}, cast(Ledger, ledger))
    assert answer["identify"].reason is None
    # A pass whose run goes on holds the workers between its tasks, and is named.
    assert answer["semantic"].reason == WAITING_FOR_PASSES.format(tasks="Generate and Identify")


def test_a_pass_whose_every_task_is_put_off_says_its_folders_do_not_answer() -> None:
    put_off = {"scan": [UNREACHABLE] * 11}
    answer = not_running(_rows(), _pool(12), put_off)
    assert answer["scan"].reason == WAITING_FOR_FOLDERS.format(folders=11)
    assert answer["scan"].reason == "Waiting for 11 library folders."
    assert answer["scan"].pace is None and answer["scan"].quick_seconds is None
    one = {"scan": _row("Scan", ["scan"], outstanding=1, running=0)}
    assert not_running(one, None, {"scan": [UNREACHABLE]})["scan"].reason == WAITING_FOR_FOLDER
    # Some due now: it is not all put off. Put off with other words: those words.
    assert not_running(_rows(), None, {"scan": [UNREACHABLE] * 10})["scan"].reason is None
    failed = {"scan": [Away("The folder stopped answering partway through the scan.")] * 11}
    assert not_running(_rows(), None, failed)["scan"].reason == (
        "Sift lost its connection to a folder during the scan. Scan the folder "
        "again when it's back."
    )


def test_a_pass_whose_every_task_waits_for_its_moment_says_when_and_for_what() -> None:
    """The words of what was put off with some, before what waits for changes to finish, before a
    schedule's next run: each says when the first of its own kind starts."""
    settling = Away("", at=60, why=LaterFor.SETTLING)
    timed = Away("", at=10, why=LaterFor.SCHEDULE)
    alone = {"identify": _rows()["identify"]}
    row = not_running(alone, _pool(3), {"identify_file": [settling]})["identify"]
    assert row.reason == LATER_WORDS[LaterFor.SETTLING]
    assert row.later == Later(at=60, why=LaterFor.SETTLING, said=LATER_WORDS[LaterFor.SETTLING])
    assert row.quick_seconds is None

    # With no file left there is nothing it waits for: the run finds that out when it starts.
    done = {"identify": _rows()["identify"].model_copy(update={"waiting": 0})}
    rests = not_running(done, _pool(3), {"identify_file": [settling]})["identify"]
    assert (rests.later, rests.reason) == (None, None)

    # Its files are on their way through the read, whose tasks make it for them too.
    importing = not_running(_rows(), _pool(3), {"identify_file": [settling]})["identify"]
    assert importing.later is None
    both = {**alone, "scan": _row("Scan", ["scan"], outstanding=1, running=0)}
    rested = not_running(both, _pool(3), {"identify_file": [settling], "scan": [settling]})
    assert rested["identify"].later == row.later, "the read's own next run brings no file yet"

    def said_of(*away: Away) -> Later | None:
        two = {"scan": _row("Scan", ["scan"], outstanding=2, running=0)}
        return not_running(two, None, {"scan": list(away)})["scan"].later

    said = said_of(timed, settling)
    assert said is not None and (said.why, said.at) == (LaterFor.SETTLING, 60)
    away = UNREACHABLE._replace(at=90)
    assert said_of(away, settling) == Later(at=90, why=LaterFor.PUT_OFF, said=WAITING_FOR_FOLDER)


def test_the_folders_that_do_not_answer_are_named_and_handed_over_for_their_links() -> None:
    def said(*names: str) -> FamilyOfWork:
        row = {"scan": _row("Scan", ["scan"], outstanding=len(names), running=0)}
        return not_running(row, None, {"scan": _over(*names)})["scan"]

    assert said("Films").reason == "Waiting to connect to Films."
    assert said("Films").waiting_for == [NamedFolder(id="root-Films", name="Films")]
    # Two scans of one folder are one folder.
    assert said("Films", "Films").reason == "Waiting to connect to Films."
    assert said("Stills", "Films").reason == "Waiting to connect to Films and Stills."
    many = said("Clips", "Films", "Stills", "Trips")
    assert many.reason == "Waiting to connect to Clips, Films and 2 more."
    assert [one.name for one in many.waiting_for] == ["Clips", "Films", "Stills", "Trips"]


def test_a_row_put_off_carries_its_folder_only_while_sift_has_it() -> None:
    rows = [PutOff("a", "R1"), PutOff("b", "gone"), PutOff("c", at=7)]
    films = NamedFolder(id="F1", name="Films")
    assert over_folders({"scan": rows}, {"R1": films}) == {
        "scan": [
            Away("a", films),
            Away("b"),
            Away("c", at=7),
        ]
    }


async def test_the_log_counts_the_folders_the_row_names(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    ledger = Ledger(temp_db)
    await ledger.start()
    row = {"scan": _row("Scan", ["scan"], outstanding=1, running=0)}
    with capture_logs() as logs:
        await pooled.say(not_running(row, None, {"scan": _over("Films")}), ledger, {})
    (line,) = [one for one in logs if one["event"] == "ledger.row"]
    assert line["reason"] == "Waiting to reconnect to library folders: 1"


def test_a_pass_already_said_switched_off_or_held_keeps_its_own_words() -> None:
    rows = _rows()
    rows["identify"] = rows["identify"].model_copy(update={"reason": "Waiting for quiet hours."})
    rows["semantic"] = rows["semantic"].model_copy(update={"on": False})
    answer = not_running(rows, _pool(3), {})
    assert answer["identify"].reason == "Waiting for quiet hours."
    assert answer["semantic"].reason is None


async def test_every_row_the_screen_shows_is_in_the_log(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    ledger = Ledger(temp_db)
    await ledger.start()
    answer = not_running(_rows(), _pool(3), {"scan": [UNREACHABLE] * 11})
    with capture_logs() as logs:
        await pooled.say(answer, ledger, {})
    said = {one["family"]: one["reason"] for one in logs if one["event"] == "ledger.row"}
    assert said == {
        "scan": "Waiting for 11 library folders.",
        "generate": None,
        "identify": "Waiting for Generate.",
        "semantic": "Waiting for Generate.",
    }
