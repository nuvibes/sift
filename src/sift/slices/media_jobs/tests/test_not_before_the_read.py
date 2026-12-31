# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass waiting on files still being read says no less time than the read does.

Priced from its own items alone (a thumbnail is a fifth of a second), Generate would say "under a
minute" for most of a first import and finish minutes later, because every file it counts is
behind the read.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel.jobs import register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Estimate
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices.media_jobs.activity_families import (
    AFTER_THE_BENCHMARK,
    PAUSED_FOR_THE_BENCHMARK,
    _counting,
    _families,
    _listing_again,
    _running_together,
    not_before_the_read,
    not_known_yet,
    pictured_in_the_read,
)
from sift.slices.media_jobs.activity_records import CALCULATING_THE_COUNT
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.router import KindOfWork
from sift.slices.media_jobs.share_pace import PACE_WINDOW_SECONDS, PACED_BY_SHARE, ShareWaits

pytestmark = pytest.mark.unit

#: What a folder never read leaves without a time.
EVERY_ROW = _counting(FilesToRead(uncounted=1))
ROUTER = sys.modules[not_known_yet.__module__]
share_pace = sys.modules[ShareWaits.__module__]
reading = sys.modules["sift.slices.media_jobs.reading"]


def _family(label: str, *, waiting: int, quick: int | None, slow: int | None) -> FamilyOfWork:
    return FamilyOfWork(
        label=label, types=[], waiting=waiting, quick_seconds=quick, slow_seconds=slow, task=None
    )


def test_a_pass_after_the_read_says_at_least_what_the_read_says() -> None:
    answer = {
        "scan": _family("Scan", waiting=80, quick=120, slow=240),
        "generate": _family("Generate", waiting=230, quick=3, slow=49),
        "identify": _family("Identify", waiting=40, quick=10, slow=20),
    }

    said = not_before_the_read(answer)

    assert (said["generate"].quick_seconds, said["generate"].slow_seconds) == (120, 240)
    # Identify's files come from the read as well.
    assert (said["identify"].quick_seconds, said["identify"].slow_seconds) == (120, 240)


def test_a_read_with_files_waiting_and_none_queued_leaves_the_pass_its_own_range() -> None:
    """Files away from their folders wait for the read and nothing queues them: the read says
    nothing, and a pass after it that has measured its own range keeps it rather than saying
    nothing too."""
    answer = {
        "scan": _family("Scan", waiting=80, quick=None, slow=None),
        "identify": _family("Identify", waiting=230, quick=600, slow=1000),
    }

    said = not_before_the_read(answer)["identify"]

    assert (said.quick_seconds, said.slow_seconds, said.time_unknown) == (600, 1000, None)


def test_once_everything_is_read_a_pass_keeps_its_own_price() -> None:
    answer = {
        "scan": _family("Scan", waiting=0, quick=None, slow=None),
        "generate": _family("Generate", waiting=30, quick=20, slow=40),
    }

    said = not_before_the_read(answer)

    assert (said["generate"].quick_seconds, said["generate"].slow_seconds) == (20, 40)


def test_the_pictures_coming_from_the_read_are_generate_running() -> None:
    """At the tail of a first import Generate would read "Not started" between one file's last
    picture and the next file's read: its work is on the way and none of it queued yet."""
    read = _family("Scan", waiting=20, quick=30, slow=60).model_copy(update={"outstanding": 12})
    answer = {"scan": read, "generate": _family("Generate", waiting=40, quick=5, slow=9)}

    assert pictured_in_the_read(answer)["generate"].outstanding == 12
    done = {"scan": read, "generate": _family("Generate", waiting=0, quick=None, slow=None)}
    assert pictured_in_the_read(done)["generate"].outstanding == 0, "nothing left is nothing on"


def test_where_the_read_cannot_say_neither_can_a_pass_after_it() -> None:
    measuring = _family("Scan", waiting=80, quick=120, slow=240).model_copy(
        update={"quick_seconds": None, "slow_seconds": None, "time_unknown": "Measuring."}
    )
    answer = {"scan": measuring, "generate": _family("Generate", waiting=230, quick=60, slow=100)}

    said = not_before_the_read(answer)["generate"]

    assert (said.quick_seconds, said.slow_seconds, said.time_unknown) == (None, None, "Measuring.")


async def _nothing(_context: object) -> None:
    return None


class _Book:
    """A ledger pricing every file at a second, writing down what each family was priced from."""

    def __init__(self) -> None:
        self.left: dict[str, float] = {}
        self.kinds: dict[str, dict[str, float]] = {}

    async def estimate(self, family: Family, *_args: object, **named: object) -> Estimate:
        left = float(str(named["left"]))
        self.left[family.value] = left
        kinds = named["kinds"]
        assert kinds is None or isinstance(kinds, dict)
        self.kinds[family.value] = dict(kinds or {})
        return Estimate(quick_seconds=int(left), slow_seconds=int(left), items=100, at_once=1)

    def row(self, *_args: object, **_named: object) -> None:
        """A row's words are not written down here."""

    def open_run(self, _family: Family) -> None:
        """No run is open here."""


def _first_import() -> dict[str, KindOfWork]:
    """The admin's screen at minute 48: 23,167 files read in and lacking their work."""
    for job_type, family in (
        ("walking", Family.SCAN),
        ("thumbnail", Family.GENERATE),
        ("preview", Family.GENERATE),
        ("fingerprint_file", Family.FINGERPRINT),
        ("face_scan", Family.IDENTIFY),
        ("semantic_describe", Family.SEMANTIC),
    ):
        register_handler(job_type, _nothing, name=job_type, family=family)
    known = KindOfWork(done=0, outstanding=0, failed=0, waiting=23167, total=23167)
    return {
        "walking": KindOfWork(done=0, outstanding=1, failed=0, left_units=77129.0),
        "thumbnail": known,
        "preview": known,
        "fingerprint_file": known,
        "face_scan": known,
        "semantic_describe": known,
    }


#: 100,296 files listed, 23,167 of them read: 77,129 still to read, a tenth of them videos.
_LISTED_UNREAD = {"video": 7712.9, "image": 69416.1}


async def test_while_a_folder_is_uncounted_nothing_from_the_scan_on_shows_a_time() -> None:
    families = await _families(
        _first_import(),
        _Book(),  # type: ignore[arg-type]
        Switchboard(),
        unread=FilesToRead(by_kind=dict(_LISTED_UNREAD), uncounted=9),
    )

    for family in ("scan", "generate", "fingerprint", "identify", "semantic"):
        row = families[family]
        assert (row.quick_seconds, row.slow_seconds) == (None, None), f"{family} shows a floor"
        assert row.time_unknown == CALCULATING_THE_COUNT


async def test_while_a_folder_read_before_is_listed_again_only_the_scan_row_waits_for_it() -> None:
    """Its files are in the library's own count already, so the passes after the read know what
    they have left."""
    ledger = _Book()

    families = await _families(
        _first_import(),
        ledger,  # type: ignore[arg-type]
        Switchboard(),
        unread=FilesToRead(uncounted=2, read_before=2),
    )

    assert families["scan"].time_unknown == CALCULATING_THE_COUNT
    for family in ("generate", "fingerprint", "identify", "semantic"):
        row = families[family]
        assert row.time_unknown is None, f"{family} waits for a listing it does not need"
        assert row.quick_seconds is not None


async def test_one_folder_never_read_among_those_listed_again_holds_every_time() -> None:
    families = await _families(
        _first_import(),
        _Book(),  # type: ignore[arg-type]
        Switchboard(),
        unread=FilesToRead(uncounted=2, read_before=1),
    )

    for family in ("scan", "generate", "fingerprint", "identify", "semantic"):
        assert families[family].time_unknown == CALCULATING_THE_COUNT


def test_a_read_listing_a_folder_it_read_before_leaves_a_pass_its_own_range() -> None:
    measuring = _family("Scan", waiting=48, quick=None, slow=None).model_copy(
        update={"time_unknown": "Measuring."}
    )
    answer = {"scan": measuring, "generate": _family("Generate", waiting=230, quick=60, slow=100)}

    listing = not_before_the_read(dict(answer), listing=True)["generate"]
    reading = not_before_the_read(dict(answer))["generate"]

    assert (listing.quick_seconds, listing.time_unknown) == (60, None)
    assert (reading.quick_seconds, reading.time_unknown) == (None, "Measuring.")
    # With files listed and not read yet a pass waits for the read, whatever folder is listed.
    assert _listing_again(FilesToRead(uncounted=1, read_before=1))
    assert not _listing_again(FilesToRead({"video": 4.0}, uncounted=1, read_before=1))
    assert not _listing_again(None)


async def test_once_every_folder_is_counted_the_files_left_include_the_unread_ones() -> None:
    book = _Book()

    families = await _families(
        _first_import(),
        book,  # type: ignore[arg-type]
        Switchboard(),
        unread=FilesToRead(by_kind=dict(_LISTED_UNREAD), uncounted=0),
    )

    # Before: 23,167 a product. After: the 77,129 still to read as well, and a preview only of
    # the videos among them.
    assert book.left["generate"] == 23167 + 77129 + 23167 + 7713
    assert book.left["identify"] == book.left["semantic"] == 23167 + 77129
    assert book.kinds["generate"]["video"] == pytest.approx(2 * 7712.9)
    generate = families["generate"]
    assert generate.time_unknown is None
    assert generate.quick_seconds is not None and generate.quick_seconds >= 77129
    # The row itself counts files once: the parts are made for the same files.
    assert (generate.done, generate.total) == (0, 23167 + 77129)


async def test_a_product_switched_off_is_given_no_unread_files() -> None:
    work = _first_import()
    work["preview"] = KindOfWork(done=0, outstanding=0, failed=0, waiting=0, total=0)
    book = _Book()

    await _families(
        work,
        book,  # type: ignore[arg-type]
        Switchboard(),
        unread=FilesToRead(by_kind={"video": 10.0}, uncounted=0),
    )

    assert book.left["generate"] == 23167 + 10


def test_the_share_is_named_on_each_pass_with_a_task_running_and_on_no_other() -> None:
    read = _family("Scan", waiting=20, quick=30, slow=60).model_copy(
        update={"outstanding": 1, "running": 1}
    )
    said = "The network share with Films is limiting the speed of this task."

    assert not_known_yet({"scan": read}, counting=(), pace=said)["scan"].pace == said
    idle = read.model_copy(update={"outstanding": 0, "running": 0})
    assert not_known_yet({"scan": idle}, counting=(), pace=said)["scan"].pace is None
    # Work waiting with nothing of it running reads nothing from the share: no blame.
    held = read.model_copy(update={"outstanding": 11, "running": 0})
    assert not_known_yet({"scan": held}, counting=(), pace=said)["scan"].pace is None
    making = _family("Generate", waiting=9, quick=30, slow=60).model_copy(update={"running": 3})
    answer = not_known_yet({"scan": held, "generate": making}, counting=(), pace=said)
    assert (answer["scan"].pace, answer["generate"].pace) == (None, said)


def test_while_a_folder_is_uncounted_no_row_says_a_time() -> None:
    read = _family("Scan", waiting=20, quick=30, slow=30)
    blank = _family("Generate", waiting=20, quick=None, slow=None)
    answer = not_known_yet({"scan": read, "generate": blank}, counting=EVERY_ROW)
    assert (answer["scan"].quick_seconds, answer["scan"].time_unknown) == (
        None,
        CALCULATING_THE_COUNT,
    )
    assert answer["generate"].time_unknown == CALCULATING_THE_COUNT
    waiting = blank.model_copy(update={"reason": "Waiting for Generate."})
    kept = not_known_yet({"scan": read, "identify": waiting}, counting=EVERY_ROW)["identify"]
    assert (kept.reason, kept.time_unknown) == ("Waiting for Generate.", None)


def test_a_pass_with_no_row_is_left_out_while_a_folder_is_uncounted() -> None:
    read = _family("Scan", waiting=20, quick=30, slow=60)
    answer = not_known_yet({"scan": read}, counting=EVERY_ROW)
    assert list(answer) == ["scan"] and answer["scan"].time_unknown == CALCULATING_THE_COUNT


class _Folders:
    def __init__(self, *where: str) -> None:
        self.where = where

    async def roots(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(name=path.rsplit("/", 1)[-1], abs_path=path) for path in self.where]


async def test_the_share_setting_the_pace_is_named_by_its_folders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(share_pace.lanes, "installed", lambda: SimpleNamespace(readings=dict))
    monkeypatch.setattr(share_pace._SHARE_WAITS, "busiest", lambda *_: "nas")

    def storage_for(path: Any) -> SimpleNamespace:
        return SimpleNamespace(key="nas" if path.parts[1] == "nas" else "disk")

    monkeypatch.setattr(share_pace.lanes, "storage_for", storage_for)
    films, shows, trips = "/nas/Films", "/nas/Shows", "/nas/Trips"
    named = {
        (films,): "Films",
        (shows, "/disk/Local", films): "Films and Shows",
        (trips, films, shows): "Films, Shows and Trips",
        # Past three, two named and the rest counted: never a list of every folder.
        (trips, films, shows, "/nas/Zoo", "/nas/Art"): "Art, Films and 3 more",
    }
    for where, folders in named.items():
        said = await share_pace._paced_by(_Folders(*where))
        assert said == PACED_BY_SHARE.format(folders=folders)
    assert await share_pace._paced_by(_Folders("/disk/Local")) is None
    given = {"nas": {"remote": True, "achieved_mb_per_second": 23.04}}
    monkeypatch.setattr(
        share_pace.lanes, "installed", lambda: SimpleNamespace(readings=lambda: given)
    )
    # The share's own count leaves out what the tools read through it: no figure is said.
    said = await share_pace._paced_by(_Folders(films))
    assert said == "The network share with Films is limiting the speed of this task."


def test_a_pass_whose_task_is_not_registered_keeps_its_own_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def task(job_type: str | None) -> Any:
        return lambda task_id: SimpleNamespace(job_type=job_type and f"{job_type}-{task_id}")

    monkeypatch.setattr(reading, "get_schedule", task("run"))
    tasked = reading._run_types()
    monkeypatch.setattr(reading, "get_schedule", lambda _task: None)
    unregistered = reading._run_types()
    monkeypatch.setattr(reading, "get_schedule", task(None))
    assert reading._run_types() == unregistered
    for family, task_id in reading.FAMILY_TASKS.items():
        assert tasked[family] == [*unregistered[family], f"run-{task_id}"]


def _readings(**waited: float) -> dict[str, dict[str, object]]:
    return {
        key: {"remote": True, "urgent_wait_seconds": seconds, "ordinary_wait_seconds": 0.0}
        for key, seconds in waited.items()
    }


def test_a_share_is_named_only_when_its_readers_waited_most_of_the_last_minute() -> None:
    waits = ShareWaits()
    assert waits.busiest(_readings(nas=0.0, other=0.0), 0.0) is None
    assert waits.busiest(_readings(nas=10.0, other=5.0), 30.0) is None, "under a minute watched"
    assert waits.busiest(_readings(nas=40.0, other=20.0), PACE_WINDOW_SECONDS) == "nas"

    quiet = ShareWaits()
    quiet.busiest(_readings(nas=0.0), 0.0)
    assert quiet.busiest(_readings(nas=20.0), PACE_WINDOW_SECONDS) is None, "a third is not most"

    stale = ShareWaits()
    stale.busiest(_readings(nas=0.0), 0.0)
    assert stale.busiest(_readings(nas=500.0), 10 * PACE_WINDOW_SECONDS) is None
    assert stale.busiest(_readings(nas=500.0), 11 * PACE_WINDOW_SECONDS) is None, "begun again"

    # Read every half minute, the minute slides: a long wait that has aged out no longer counts.
    sliding = ShareWaits()
    half = PACE_WINDOW_SECONDS / 2
    sliding.busiest(_readings(nas=0.0), 0.0)
    sliding.busiest(_readings(nas=30.0), half)
    assert sliding.busiest(_readings(nas=60.0), 2 * half) == "nas"
    assert sliding.busiest(_readings(nas=45.0), 3 * half) is None, "fifteen seconds of the last"


async def test_a_pass_says_how_many_of_its_tasks_run_now() -> None:
    states = {"thumbnail": {"running": 2}, "preview": {"running": 1, "queued": 9}}

    families = await _families(_first_import(), _Book(), Switchboard(), states=states)  # type: ignore[arg-type]

    assert (families["generate"].running, families["identify"].running) == (3, 0)


async def test_a_pass_the_benchmark_holds_says_so_in_place_of_a_time() -> None:
    states = {"face_scan": {"running": 1}, "thumbnail": {"paused": 12}}
    work = _first_import()
    work["thumbnail"] = work["face_scan"] = work["thumbnail"].model_copy(update={"outstanding": 12})

    families = await _families(
        work,
        _Book(),  # type: ignore[arg-type]
        Switchboard(),
        states=states,
        pace="The network share with Shows is limiting the speed of this task.",
        benchmark=True,
    )

    held = families["generate"]
    assert (held.reason, held.time_unknown) == (PAUSED_FOR_THE_BENCHMARK, AFTER_THE_BENCHMARK)
    assert held.pace is None
    assert families["identify"].time_unknown is None, "a task still running is not held"


def test_a_familys_workers_are_the_caps_of_its_kinds_with_work_not_the_pools() -> None:
    pool = SimpleNamespace(concurrency=12, limits={"thumbnail": 2, "preview": 3, "sprite": 4})
    types = ["thumbnail", "preview", "sprite"]
    work = {
        "thumbnail": KindOfWork(done=0, outstanding=5, failed=0, waiting=5),
        "preview": KindOfWork(done=0, outstanding=0, failed=0, waiting=0),
    }
    assert _running_together(pool, types, work) == 2  # type: ignore[arg-type]
    # With nothing waiting anywhere, what the family could use: every kind's cap.
    assert _running_together(pool, types, {}) == 9  # type: ignore[arg-type]
    assert _running_together(pool, types) == 9  # type: ignore[arg-type]
    assert _running_together(None, types, work) == 1
