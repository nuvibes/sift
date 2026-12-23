# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a stopped whole run carries on, what it holds while it goes, and the short run that sizes
newly downloaded models."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.slices.performance import choosing, measure_encoder, selftest
from sift.slices.performance import runner as running
from sift.slices.performance.budget import PREVIEWS, STORAGE, Budget
from sift.slices.performance.measure_encoder import CardCurve
from sift.slices.performance.measure_models import ModelCurve
from sift.slices.performance.rates import MachineRates, Pending, now
from sift.slices.performance.runner import Found
from sift.slices.performance.selftest import Measurement
from sift.slices.performance.tests.test_runner import a_machine, a_measurement, a_runner, a_store

UNSURE_CARD = CardCurve(
    encoder="h264_nvenc", decodes_on_card=True, chosen=2, why=choosing.BUSY, sure=False
)


async def _source(into: Path, _settings: Any) -> Path:
    return into / "clip.mp4"


# --- carried on -----------------------------------------------------------------------------------


def test_a_recent_stopped_run_is_carried_on_and_an_old_one_is_not() -> None:
    kept = MachineRates.from_measurement(a_machine().profile, a_measurement(), now=0)
    recent = Pending(a_measurement(), None, (), at=now())
    assert running.carried_on(replace(kept, pending=recent)) == recent
    old = replace(recent, at=now() - running.CARRY_ON_SECONDS - 10)
    assert running.carried_on(replace(kept, pending=old)) is None
    assert running.carried_on(kept) is None and running.carried_on(None) is None


def test_storages_and_a_card_it_could_not_tell_are_only_suggested() -> None:
    measured = a_measurement()
    unsure = replace(measured.storages[0], why=choosing.BUSY, sure=False)
    assert running.not_sure(replace(measured, storages=(unsure,)), None) == running.MOVES[STORAGE]
    assert running.not_sure(measured, UNSURE_CARD) == running.MOVES[PREVIEWS]
    assert running.not_sure(measured, replace(UNSURE_CARD, sure=True)) == frozenset()


async def test_a_carried_on_run_keeps_the_card_and_models_it_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("what was carried on is not measured again")

    monkeypatch.setattr(measure_encoder, "build_source", _source)
    monkeypatch.setattr(measure_encoder, "library_videos", never)
    models = (ModelCurve(name="faces", family="f", device="cpu", failed="no model"),)

    runner = a_runner(tmp_path, await a_store(tmp_path), preview=object(), passes=never)
    found = Found()
    carried = Pending(a_measurement(), UNSURE_CARD, models, at=now())
    source = await runner._measure_more(tmp_path, found, Budget(), carried)
    assert source == tmp_path / "clip.mp4"
    assert found.card == UNSURE_CARD and found.models == models


async def test_a_card_it_could_not_tell_is_held_on_the_kept_rates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_videos(*_args: Any, **_kwargs: Any) -> tuple[()]:
        return ()

    async def card(**_kwargs: Any) -> CardCurve:
        return UNSURE_CARD

    monkeypatch.setattr(measure_encoder, "build_source", _source)
    monkeypatch.setattr(measure_encoder, "library_videos", no_videos)
    monkeypatch.setattr(measure_encoder, "measure_card", card)
    store = await a_store(tmp_path)
    profile = a_machine().profile
    await store.save(MachineRates.from_measurement(profile, a_measurement(), now=0))
    runner = a_runner(tmp_path, store, preview=object())
    found = Found()

    await runner._measure_more(tmp_path, found, Budget())
    await asyncio.gather(*runner._holding)

    assert found.card == UNSURE_CARD
    kept = await store.load(profile)
    assert kept is not None and kept.pending is not None and kept.pending.card == UNSURE_CARD


async def test_nothing_is_held_where_no_rates_were_kept_yet(tmp_path: Path) -> None:
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store)
    runner._hold(card=UNSURE_CARD)
    await asyncio.gather(*runner._holding)
    assert await store.load(a_machine().profile) is None


# --- newly downloaded models ----------------------------------------------------------------------


# --- a run with too few usable readings ------------------------------------------------------------


NOTHING_USABLE = Measurement(cores=8, why=choosing.BUSY, sure=False)


def _gives(monkeypatch: pytest.MonkeyPatch, measurement: Measurement) -> None:
    async def measure(*, report: Any, **_kwargs: Any) -> Measurement:
        report(measurement)
        return measurement

    monkeypatch.setattr(selftest, "measure", measure)


async def test_a_run_with_no_usable_reading_leaves_the_kept_result_whole_and_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = await a_store(tmp_path)
    good = replace(
        MachineRates.from_measurement(a_machine().profile, a_measurement(), now=1234),
        lengths={"whole": 400.0},
    )
    await store.save(good)
    runner = a_runner(tmp_path, store)
    _gives(monkeypatch, NOTHING_USABLE)

    await runner.run()

    assert await runner.rates() == good, "nothing of it replaced, nor held for the next run"
    assert runner.state.measurement == a_measurement()
    assert runner.state.recommendations, "the kept result's advice is still offered"
    assert runner.stood == 1234

    _gives(monkeypatch, a_measurement())
    await runner.run()

    kept = await runner.rates()
    assert kept is not None and kept.measured_at != 1234, "a usable run replaces it"
    assert runner.stood is None


async def test_a_first_run_with_no_usable_reading_has_nothing_to_stand_for_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = a_runner(tmp_path, await a_store(tmp_path))
    _gives(monkeypatch, NOTHING_USABLE)

    await runner.run()

    assert runner.stood is None
    assert runner.state.measurement == NOTHING_USABLE


async def test_new_models_are_tuned_alone_and_said_where_they_could_not_be(
    tmp_path: Path,
) -> None:
    asked: list[tuple[list[str], dict[str, Any]]] = []

    async def passes() -> list[SimpleNamespace]:
        return [SimpleNamespace(name=name) for name in ("Faces", "Smart Search", "Watermarks")]

    async def tune(chosen: list[SimpleNamespace], **kwargs: Any) -> list[SimpleNamespace]:
        asked.append(([one.name for one in chosen], kwargs))
        return [SimpleNamespace(said=["Faces could not be sized."]), SimpleNamespace(said=[])]

    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store, passes=passes, tune=tune)
    assert await runner.tune_new(["Faces", "Watermarks"]) == ["Faces could not be sized."]
    assert asked == [
        (
            ["Faces", "Watermarks"],
            {"skip_measured": True, "side_by_side": a_machine().worker_concurrency},
        )
    ]
    assert await runner.tune_new(["Nothing Installed"]) == [] and len(asked) == 1


async def test_without_models_or_tuning_there_is_nothing_to_tune(tmp_path: Path) -> None:
    async def passes() -> list[SimpleNamespace]:
        return [SimpleNamespace(name="Faces")]

    store = await a_store(tmp_path)
    assert await a_runner(tmp_path, store).tune_new(["Faces"]) == []
    assert await a_runner(tmp_path, store, passes=passes).tune_new(["Faces"]) == []
