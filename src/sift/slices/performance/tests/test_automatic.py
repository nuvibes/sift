# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an earlier version's benchmark stored, put back on Automatic once, and what Automatic uses."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import pytest

import sift.main  # noqa: F401 (imported so every component registers itself)
from sift.kernel import measured
from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.vocabulary import VIA_BENCHMARK
from sift.slices import faces
from sift.slices.performance import automatic, choosing, selftest
from sift.slices.performance.benchmark import RECEIPTS, BenchmarkReceipts, Changed, receipt_title
from sift.slices.performance.rates import MachineRates, RatesStore
from sift.slices.performance.runner import SelfTestRunner, current_settings
from sift.slices.performance.selftest import Measurement
from sift.slices.performance.tests.test_runner import a_machine, a_measurement, a_runner
from sift.slices.settings_hub.service import SettingsService
from sift.testing.fixtures import create_user

TASKS, PREVIEWS = selftest.WORKER_COUNT_KEY, selftest.GENERATION_LIMIT_KEY
READS, SHARE = selftest.SHARE_READS_KEY, faces.CORE_SHARE_KEY


class Library:
    """A library, its settings, and the rates an earlier version measured for this hardware."""

    def __init__(self, database: Database, tmp_path: Path, admin: Viewer) -> None:
        self.database, self.tmp_path, self.admin = database, tmp_path, admin
        self.hub = SettingsService(database)

    def started(self) -> tuple[RatesStore, SelfTestRunner]:
        """The rates and the runner as a start of Sift makes them."""
        rates = RatesStore(self.database)
        return rates, a_runner(self.tmp_path, rates)

    async def measured(self, measurement: Measurement) -> None:
        kept = MachineRates.from_measurement(a_machine().profile, measurement, now=1)
        # As the earlier version stored it: with no word of either.
        await RatesStore(self.database).save(replace(kept, numbers={}, unsure=None))

    async def benchmark_wrote(self, numbers: dict[str, int]) -> None:
        before = await self.stored()
        changes = [
            Changed(key=key, label=key, before=before[key], after=number)
            for key, number in numbers.items()
        ]
        await self.hub.apply_as_sift(
            numbers,
            via=VIA_BENCHMARK,
            queue=RECEIPTS,
            title=receipt_title(changes),
            detail="Sift ran the full benchmark.",
        )

    async def settle(self) -> dict[str, int]:
        rates, runner = self.started()
        moved = await automatic.settle_stored_numbers(
            self.database, rates, runner, current=self.stored, save=self.hub.apply_as_sift
        )
        await runner.use_measured()
        return moved

    async def stored(self) -> dict[str, int]:
        return await current_settings(self.hub)

    async def receipts(self) -> int:
        row = await self.database.fetch_one(
            "SELECT count(*) AS n FROM workbench_decisions WHERE queue = ?", (RECEIPTS,)
        )
        assert row is not None
        return int(row["n"])


@pytest.fixture
async def library(temp_db: Database, tmp_path: Path) -> AsyncIterator[Library]:
    await temp_db.initialize_schema()
    yield Library(temp_db, tmp_path, await create_user(temp_db, Role.ADMIN))


def _advice() -> dict[str, int]:
    return {one.key: one.suggested for one in selftest.recommend(a_measurement(), current={})}


async def test_what_the_benchmark_wrote_goes_back_to_automatic_and_a_persons_number_stays(
    library: Library,
) -> None:
    """The earlier form: two numbers the benchmark wrote, and a share set by hand since."""
    await library.measured(a_measurement())
    await library.benchmark_wrote({TASKS: 18, PREVIEWS: 8, SHARE: 12})
    await library.hub.apply(library.admin, {SHARE: 52})

    assert await library.settle() == {TASKS: 18, PREVIEWS: 8}

    assert await library.stored() == {TASKS: 0, PREVIEWS: 0, READS: 0, SHARE: 52}
    advice = _advice()
    assert (measured.number(TASKS), measured.number(PREVIEWS)) == (advice[TASKS], advice[PREVIEWS])


async def test_the_step_runs_once_and_never_takes_a_number_set_after_it(library: Library) -> None:
    await library.measured(a_measurement())
    await library.benchmark_wrote({TASKS: 18})
    assert await library.settle() == {TASKS: 18}
    lines = await library.receipts()
    # Exactly the measured number, set by hand after the upgrade: theirs from now on.
    await library.hub.apply(library.admin, {TASKS: _advice()[TASKS]})

    assert await library.settle() == {}

    assert (await library.stored())[TASKS] == _advice()[TASKS]
    assert await library.receipts() == lines, "and History gains no second line"


async def test_a_number_equal_to_the_recommendation_was_its_apply_and_another_is_a_persons(
    library: Library,
) -> None:
    advice = _advice()
    await library.measured(a_measurement())
    await library.hub.apply(
        library.admin, {TASKS: advice[TASKS], PREVIEWS: advice[PREVIEWS] + 1, READS: 3}
    )

    assert await library.settle() == {TASKS: advice[TASKS]}

    assert await library.stored() == {TASKS: 0, PREVIEWS: advice[PREVIEWS] + 1, READS: 3, SHARE: 0}


async def test_a_number_the_benchmark_wrote_and_a_person_changed_since_stays(
    library: Library,
) -> None:
    await library.measured(a_measurement())
    await library.benchmark_wrote({TASKS: 18})
    await library.hub.apply(library.admin, {TASKS: 17})
    assert await library.settle() == {}
    assert (await library.stored())[TASKS] == 17


async def test_a_number_the_kept_result_is_unsure_of_is_still_what_automatic_uses(
    library: Library,
) -> None:
    """The earlier number stands behind Automatic, so an upgrade changes how nothing runs."""
    unsure = replace(a_measurement(), chosen=2, why=choosing.TOO_CLOSE, sure=False, rounds=3)
    await library.measured(unsure)
    await library.benchmark_wrote({TASKS: 18})
    assert await library.settle() == {TASKS: 18}
    assert measured.number(TASKS) == 18
    assert measured.number(PREVIEWS) is None


async def test_undo_of_the_step_puts_the_numbers_back(library: Library) -> None:
    await library.measured(a_measurement())
    await library.benchmark_wrote({TASKS: 18})
    await library.settle()
    line = await library.database.fetch_one(
        "SELECT id, payload FROM workbench_decisions WHERE queue = ? ORDER BY rowid DESC",
        (RECEIPTS,),
    )
    assert line is not None

    async def notify(_changed: set[str]) -> None:
        return None

    receipts = BenchmarkReceipts(library.hub, notify)
    assert await receipts.reverse(library.admin, line["id"], line["payload"])
    assert (await library.stored())[TASKS] == 18


async def test_a_library_of_the_earlier_form_gains_the_mark_and_keeps_what_it_measured(
    library: Library,
) -> None:
    from sift.slices.performance import rates

    await library.measured(a_measurement())
    async with library.database.write() as connection:
        await connection.execute("DROP TABLE benchmark_numbers_settled")
        await rates.initialize(connection, 4)
        await rates.initialize(connection, rates.VERSION)
    store = RatesStore(library.database)
    assert not await store.numbers_settled()
    kept = await store.load(a_machine().profile)
    assert kept is not None and kept.measurement == a_measurement()
    assert (kept.numbers, kept.unsure) == ({}, None)


async def test_a_library_never_benchmarked_keeps_what_was_set_and_is_settled(
    library: Library,
) -> None:
    await library.hub.apply(library.admin, {TASKS: 5})
    assert await library.settle() == {}
    assert (await library.stored())[TASKS] == 5
    assert await RatesStore(library.database).numbers_settled()


async def test_a_run_the_benchmark_was_unsure_of_leaves_automatic_as_it_was(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    (level,) = a_measurement().levels
    wider = replace(level, at_once=4, finished=4)
    unsure = replace(
        a_measurement(),
        levels=(level, wider),
        chosen=4,
        why=choosing.TOO_CLOSE,
        sure=False,
        rounds=3,
    )
    results = [a_measurement(), unsure]

    async def measure(**_kwargs: object) -> Measurement:
        return results.pop(0)

    monkeypatch.setattr(selftest, "measure", measure)
    _rates, runner = library.started()
    await runner.run()
    before = measured.number(TASKS)
    assert before == _advice()[TASKS]

    await runner.run()

    assert (await runner.advised({}))[TASKS] != before, "it read another number"
    assert measured.number(TASKS) == before
    _rates, again = library.started()
    assert (await again.automatic())[TASKS] == before, "and across a restart"


async def test_a_finished_run_is_what_automatic_uses_straight_away(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.performance.settings import resolve_generation_limit, resolve_worker_count

    async def measure(**_kwargs: object) -> Measurement:
        return a_measurement()

    monkeypatch.setattr(selftest, "measure", measure)
    told: list[object] = []
    monkeypatch.setattr(
        "sift.slices.performance.runner.announce_now", lambda *said: told.append(said)
    )
    _rates, runner = library.started()
    machine = replace(a_machine(), worker_concurrency=12)
    assert resolve_worker_count(0, machine) == machine.worker_concurrency

    await runner.run()

    advice = _advice()
    assert resolve_worker_count(0, machine) == advice[TASKS] != machine.worker_concurrency
    assert resolve_generation_limit(0, 24) == advice[PREVIEWS]
    assert len(told) == 1, "open Settings read it again"
    await runner.use_measured()
    assert len(told) == 1, "and nothing is said where nothing moved"
