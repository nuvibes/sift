# SPDX-License-Identifier: AGPL-3.0-or-later
"""What Automatic uses, from the stored benchmark to the settings screen and the worker pool."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from sift.kernel import measured
from sift.kernel.budget import Placed
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import pace
from sift.kernel.lanes import NETWORK_READS_AT_A_TIME
from sift.slices import faces, importing, performance
from sift.slices.performance.rates import MachineRates
from sift.slices.performance.selftest import Measurement, StorageCurve, StorageLevel
from sift.wiring.in_force import NumbersInForce, automatic_numbers, in_force

HARDWARE = HardwareReport(
    cpu_count=24,
    total_ram_bytes=None,
    worker_concurrency=12,
    cuda=False,
    rocm=False,
    transcode_encoders=(),
    warnings=(),
)
WORKERS, PREVIEWS = performance.WORKER_COUNT_KEY, performance.GENERATION_LIMIT_KEY
SCANS, READS = performance.SCAN_LIMIT_KEY, performance.SHARE_READS_KEY
SHARE, FIXED = faces.CORE_SHARE_KEY, faces.THREAD_COUNT_KEY
UNTOUCHED: dict[str, Any] = {
    WORKERS: 0,
    PREVIEWS: 0,
    SCANS: 0,
    READS: 0,
    SHARE: 0,
    FIXED: 0,
    faces.BUDGET_KEY: "share",
}


@pytest.fixture(autouse=True)
def _nothing_measured() -> Iterator[None]:
    measured.install({})
    pace.put_in_force({}, workers=0)
    yield
    measured.install({})
    pace.put_in_force({}, workers=0)


def test_before_a_benchmark_automatic_estimates_from_the_hardware() -> None:
    found = automatic_numbers(UNTOUCHED, hardware=HARDWARE, shares=())
    assert {key: one.number for key, one in found.items()} == {
        WORKERS: 12,
        PREVIEWS: 6,
        SCANS: 3,
        READS: NETWORK_READS_AT_A_TIME,
        SHARE: 50,
        FIXED: 6,
    }
    assert not any(one.measured for one in found.values())


def test_after_a_benchmark_automatic_is_what_it_measured() -> None:
    measured.install({WORKERS: 18, PREVIEWS: 8, SHARE: 12})
    found = automatic_numbers(UNTOUCHED, hardware=HARDWARE, shares=(4, 8, 4))
    assert (found[WORKERS].number, found[PREVIEWS].number) == (18, 8)
    assert (found[READS].number, found[READS].highest) == (4, 8)
    assert found[SCANS].number == 4, "a quarter of the measured tasks"
    # The benchmark's share is how many asks the model answers best, not recognition's files.
    assert (found[SHARE].number, found[FIXED].number) == (50, 9), "an even share to start from"
    assert {key for key, one in found.items() if one.measured} == set(found) - {SCANS, SHARE, FIXED}


def test_recognition_on_automatic_says_what_the_division_gives_it() -> None:
    measured.install({WORKERS: 18, SHARE: 12})
    pace.put_in_force({importing.IDENTIFY_FILE: Placed(5, 5, None, "pace")}, workers=18)
    found = automatic_numbers(UNTOUCHED, hardware=HARDWARE, shares=())
    assert (found[FIXED].number, found[SHARE].number) == (5, 27)
    pace.put_in_force({faces.FACE_SCAN: Placed(40, 40, None, "rows")}, workers=18)
    found = automatic_numbers(UNTOUCHED, hardware=HARDWARE, shares=())
    assert (found[FIXED].number, found[SHARE].number) == (18, 100), "never past the tasks"


def test_one_measured_share_or_several_alike_have_one_number() -> None:
    for shares in ((4,), (4, 4)):
        reads = automatic_numbers(UNTOUCHED, hardware=HARDWARE, shares=shares)[READS]
        assert (reads.number, reads.highest, reads.measured) == (4, None, True)


def test_automatic_follows_a_task_count_a_person_set() -> None:
    found = automatic_numbers({**UNTOUCHED, WORKERS: 4}, hardware=HARDWARE, shares=())
    assert found[WORKERS].number == 12, "what Automatic would use, beside theirs"
    assert (found[PREVIEWS].number, found[SCANS].number) == (2, 1)


def test_the_number_in_force_is_a_persons_where_they_set_one() -> None:
    values = {**UNTOUCHED, WORKERS: 4, SHARE: 52}
    automatic = automatic_numbers(values, hardware=HARDWARE, shares=(4, 8))
    assert in_force(values, automatic) == {WORKERS: 4, PREVIEWS: 2, SCANS: 1, SHARE: 52}
    fixed = {**values, READS: 3, FIXED: 2, faces.BUDGET_KEY: "threads"}
    assert in_force(fixed, automatic) == {WORKERS: 4, PREVIEWS: 2, SCANS: 1, READS: 3, FIXED: 2}


async def test_the_readings_ask_the_settings_and_the_kept_rates() -> None:
    kept: list[MachineRates | None] = [None]

    async def rates() -> MachineRates | None:
        return kept[0]

    async def get_app(key: str) -> Any:
        return UNTOUCHED[key]

    numbers = NumbersInForce(hardware=HARDWARE, get_app=get_app, rates=rates)
    assert (await numbers())[READS] == NETWORK_READS_AT_A_TIME
    levels = tuple(StorageLevel(at_once=n, seconds=1.0, bytes_read=n << 25) for n in (1, 2, 4))
    share = StorageCurve("nas", "Clips", True, levels=levels)
    disk = StorageCurve("disk", "Trips", False, levels=levels)
    found = Measurement(cores=12, storages=(share, disk))
    kept[0] = MachineRates.from_measurement("p", found, now=1)
    used = share.used
    assert used is not None and used.at_once != NETWORK_READS_AT_A_TIME
    assert (await numbers())[READS] == used.at_once
    assert (await numbers.automatic(UNTOUCHED))[READS].measured
