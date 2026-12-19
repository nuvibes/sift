# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a model was measured to do best on this machine, and when that stops holding."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from dataclasses import replace
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.hardware import Card, HardwareReport
from sift.kernel.ml import tuned
from sift.kernel.ml.child import ChildRunner
from sift.kernel.ml.weights import Weight, WeightStore

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def nothing_kept() -> Iterator[None]:
    tuned.forget()
    yield
    tuned.forget()


def machine(*, driver: str = "591.44", dml: str | None = None) -> HardwareReport:
    return HardwareReport(
        cpu_count=8,
        total_ram_bytes=16 << 30,
        worker_concurrency=4,
        cuda=True,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
        cpu_model="A processor",
        gpu_cards=(Card(name="A card", driver=driver, can_compute=True),),
        gpu_driver=driver,
        dml_card=dml,
    )


def model(digest: str = "a" * 64) -> Weight:
    return Weight(
        id="probe.pictures",
        role="pictures",
        family="probe",
        revision="r1",
        url="https://example.test/model.onnx",
        digest=digest,
        size_bytes=1,
        archive_member=None,
        licence="MIT",
    )


def test_before_any_measurement_a_card_reads_eight_together_and_the_processor_one() -> None:
    here = machine()
    assert tuned.chosen(model(), "nvidia", here) == tuned.Tuned(rows=8)
    assert tuned.chosen(model(), "amd", here) == tuned.Tuned(rows=8, pad_from=4)
    assert tuned.chosen(model(), "cpu", here) == tuned.Tuned(rows=1)
    assert not tuned.measured(model(), "nvidia", here)


async def test_a_kept_figure_holds_across_a_restart(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    here = machine()
    await tuned.keep(temp_db, model(), "nvidia", here, tuned.Tuned(rows=16))
    tuned.forget()

    await tuned.read(temp_db)

    assert tuned.chosen(model(), "nvidia", here) == tuned.Tuned(rows=16)
    assert tuned.measured(model(), "nvidia", here)
    assert tuned.chosen(model(), "cpu", here) == tuned.Tuned(rows=1), "per device"


@pytest.mark.parametrize(
    "changed",
    ["model", "driver", "card", "runtime"],
)
async def test_a_figure_stops_holding_when_what_it_was_measured_under_changes(
    temp_db: Database, changed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    here = machine()
    await tuned.keep(temp_db, model(), "nvidia", here, tuned.Tuned(rows=32))
    weight = model()
    if changed == "model":
        weight = model("b" * 64)
    elif changed == "driver":
        here = machine(driver="600.01")
    elif changed == "card":
        here = dataclasses.replace(here, gpu_cards=(Card(name="Another", can_compute=True),))
    else:
        from sift.kernel.ml import accel

        monkeypatch.setattr(accel, "PIN", "1.29.0-cp313-cu13")

    assert tuned.chosen(weight, "nvidia", here) == tuned.Tuned(rows=8)
    assert not tuned.measured(weight, "nvidia", here)


async def test_directml_figures_ride_on_the_weight_a_model_process_loads(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    here = machine(dml="A Radeon")
    assert tuned.for_load(model(), "amd", here) == model(), "unmeasured: the catalog's own"

    await tuned.keep(temp_db, model(), "amd", here, tuned.Tuned(rows=16, pad_from=6))

    sent = tuned.for_load(model(), "amd", here)
    assert (sent.group_rows, sent.pad_from) == (16, 6)
    assert tuned.for_load(model(), "nvidia", here) == model()


async def test_automatic_takes_the_measured_device_only_while_it_holds(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    here = machine()
    pair = (model(), replace(model("b" * 64), id="probe.other"))
    assert tuned.automatic(pair, "nvidia", here) is None

    await tuned.keep_automatic(temp_db, pair, "nvidia", here, "cpu")

    assert tuned.automatic(pair, "nvidia", here) == "cpu"
    assert tuned.automatic(pair[:1], "nvidia", here) == "cpu", "the other not loaded yet"
    assert tuned.automatic((), "nvidia", here) is None, "no model named, nothing known"
    words = replace(model("c" * 64), id="probe.words")
    assert tuned.automatic((*pair, words), "nvidia", here) == "cpu", "one not measured"
    assert tuned.automatic((model("d" * 64),), "nvidia", here) is None, "another file"
    assert tuned.automatic(pair, "nvidia", machine(driver="600.01")) is None
    tuned.forget()
    await tuned.read(temp_db)
    assert tuned.automatic(pair, "nvidia", here) == "cpu"


async def test_a_new_figure_is_taken_up_at_the_next_load_never_in_the_middle_of_a_run(
    temp_db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    here = machine(dml="A Radeon")
    runner = ChildRunner(WeightStore(Settings(data_dir=tmp_path), "probe"), here, device="amd")
    sent: list[Weight] = []

    def answered(frame: dict[str, Any], **_: Any) -> dict[str, Any]:
        runner._runs_on = "amd"
        sent.append(frame["weight"])
        return {"inputs": ["input"], "outputs": ["output"], "device": "amd"}

    monkeypatch.setattr(runner, "_ask", answered)
    await tuned.keep(temp_db, model(), "amd", here, tuned.Tuned(rows=16, pad_from=6))
    runner.load(model())
    assert runner.group_size(model()) == 16
    assert (sent[0].group_rows, sent[0].pad_from) == (16, 6)

    await tuned.keep(temp_db, model(), "amd", here, tuned.Tuned(rows=4, pad_from=3))
    assert runner.group_size(model()) == 16, "the loaded model reads as it was loaded"

    runner.unload()
    runner.load(model())
    assert runner.group_size(model()) == 4
    assert (sent[1].group_rows, sent[1].pad_from) == (4, 3)


async def test_a_database_already_at_this_version_keeps_its_figures(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    here = machine()
    await tuned.keep(temp_db, model(), "nvidia", here, tuned.Tuned(rows=16))
    async with temp_db.write() as connection:
        await tuned._initialize(connection, tuned.VERSION)
    tuned.forget()

    await tuned.read(temp_db)

    assert tuned.chosen(model(), "nvidia", here) == tuned.Tuned(rows=16)


def test_a_processor_runtime_that_is_not_installed_holds_for_no_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def absent(name: str) -> str:
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "version", absent)
    assert tuned.runtime_version("cpu") == ""
    assert tuned.holds(model(), "cpu", machine()).runtime == ""
