# SPDX-License-Identifier: AGPL-3.0-or-later
"""A benchmark that failed for a lasting reason is remembered with the library's folders: a Build
does not ask again until a folder is added, and a press of Run now still runs it."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel.db import Database
from sift.slices.performance import rates, selftest
from sift.slices.performance.rates import FailedRun, RatesStore
from sift.slices.performance.selftest import OUT_OF_TIME, Measurement, StorageToMeasure
from sift.slices.performance.tests.test_runner import a_machine, a_measurement, a_runner, a_store

TOO_FEW = "too few large files to seek into"


def _on(*roots: str) -> tuple[StorageToMeasure, ...]:
    return (StorageToMeasure("C:\\", "Local disk", False, tuple(Path(one) for one in roots)),)


async def test_a_build_asks_once_until_a_folder_is_added(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def too_few(**_kwargs: object) -> Measurement:
        return Measurement(cores=8, failed=TOO_FEW)

    monkeypatch.setattr(selftest, "measure", too_few)
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store, on=_on("C:\\clips"))
    assert not await runner.answered(), "never measured: a Build asks first"

    await runner.run()

    assert await runner.rates() is None, "a failure is never kept as rates"
    assert await runner.answered(), "the same folders would fail the same way"
    assert await a_runner(tmp_path, store, on=_on("C:\\clips")).answered(), "and after a restart"
    assert not await a_runner(tmp_path, store, on=_on("C:\\clips", "C:\\more")).answered()


async def test_a_run_that_ran_out_of_time_is_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def out_of_time(**_kwargs: object) -> Measurement:
        return Measurement(cores=8, failed=OUT_OF_TIME)

    monkeypatch.setattr(selftest, "measure", out_of_time)
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store, on=_on("C:\\clips"))

    await runner.run()

    assert not await runner.answered()


async def test_a_run_that_measures_forgets_the_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcomes = [Measurement(cores=8, failed=TOO_FEW), a_measurement()]

    async def measure(**_kwargs: object) -> Measurement:
        return outcomes.pop(0)

    monkeypatch.setattr(selftest, "measure", measure)
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store, on=_on("C:\\clips"))
    await runner.run()
    assert await store.failed_run(a_machine().profile) is not None

    await runner.run()

    assert await store.failed_run(a_machine().profile) is None


async def test_a_library_from_before_gains_the_table(tmp_path: Path) -> None:
    database = Database(tmp_path / "older.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await rates.initialize(connection, 0)
            await connection.execute("DROP TABLE benchmark_failed")
            await rates.initialize(connection, 2)
        store = RatesStore(database)
        await store.remember_failed("abc", FailedRun(TOO_FEW, ("C:\\clips",), 5))
        assert await store.failed_run("abc") == FailedRun(TOO_FEW, ("C:\\clips",), 5)
    finally:
        await database.close()
