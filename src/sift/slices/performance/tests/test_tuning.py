# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tuning each model's group size and each feature's device, against made-up cards whose cost
curves are known, so what should be chosen is known too."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pytest

from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.hardware import Card, HardwareReport
from sift.kernel.ml import tuned
from sift.kernel.ml.runtime import Loaded, OutOfMemory
from sift.kernel.ml.weights import Weight, WeightError, WeightStore
from sift.slices.performance import tuning, tuning_answers
from sift.slices.performance.choosing import Choice, Figure
from sift.slices.performance.measure_models import Ask, ModelPass

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def nothing_kept() -> Iterator[None]:
    tuned.forget()
    yield
    tuned.forget()


@pytest.fixture
async def database(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    return temp_db


HERE = HardwareReport(
    cpu_count=8,
    total_ram_bytes=16 << 30,
    worker_concurrency=4,
    cuda=True,
    rocm=False,
    transcode_encoders=(),
    warnings=(),
    cpu_model="A processor",
    gpu_cards=(Card(name="A card", driver="1", can_compute=True),),
    gpu_driver="1",
    dml_card="A Radeon",
)
ROW = (3, 8, 8)


def weight(role: str = "picture reader", name: str = "pictures") -> Weight:
    return Weight(
        id=f"probe.{name}",
        role=role,
        family="probe",
        revision="r1",
        url="https://example.test/model.onnx",
        digest=f"{name:a<64}"[:64],
        size_bytes=1,
        archive_member=None,
        licence="MIT",
    )


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def answer(blob: np.ndarray) -> np.ndarray:
    """What every runner here answers for a row: its own first numbers, so a row given another's
    answer is seen."""
    return blob.reshape(len(blob), -1)[:, :6].astype(np.float32) + 2.0


@dataclass
class Made:
    """A model process whose runs cost `cost(rows)` seconds of the test's clock."""

    clock: Clock
    cost: Callable[[int], float]
    wrong_from: int | None = None
    no_memory_from: int | None = None
    noise: float = 0.0
    seed: int = 1
    runs: list[int] = field(default_factory=list)
    loads: list[Weight] = field(default_factory=list)
    asked: list[tuple[str, ...] | None] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.numbers = np.random.default_rng(self.seed)

    def load(self, weight: Weight) -> Loaded:
        # As the store would: a session under a name of its own opens the model's own file.
        if "~" in weight.id and weight.file_of != weight.id.split("~")[0]:
            raise WeightError(f"no file named {weight.id}")
        self.loads.append(weight)
        return Loaded(weight=weight, session=None, inputs=("in",), outputs=("out",), device="x")

    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]:
        rows = len(blob)
        if self.no_memory_from is not None and rows >= self.no_memory_from:
            raise OutOfMemory(f"no memory for {rows} rows")
        self.runs.append(rows)
        self.asked.append(None if outputs is None else tuple(outputs))
        wobble = 1.0 + (self.numbers.normal(0.0, self.noise) if self.noise else 0.0)
        self.clock.now += self.cost(rows) * max(0.5, wobble)
        found = answer(blob)
        if self.wrong_from is not None and rows >= self.wrong_from:
            found = -found[::-1]
        return [found]

    def peak_memory(self) -> int | None:
        return None

    def unload(self) -> None:
        return None


def per_picture(costs: dict[int, float]) -> Callable[[int], float]:
    """A card's milliseconds a picture at each size tried, as a run's seconds."""
    return lambda rows: costs.get(rows, costs[max(costs)]) * rows / 1000.0


#: Shaped as measured: 7800 XT best by the rule at 16, RTX 5060 Ti at 8.
RADEON = per_picture({1: 5.0, 2: 3.4, 4: 2.8, 8: 2.3, 16: 2.0, 32: 1.9})
FLAT = per_picture({1: 3.0, 2: 3.0, 4: 3.0, 8: 3.0, 16: 3.0, 32: 3.0})
BEST_AT_4 = per_picture({1: 9.0, 2: 6.0, 4: 3.0, 8: 3.0, 16: 3.1, 32: 3.3})
PROCESSOR = per_picture({1: 140.0})
BEST_AT_32 = per_picture({1: 32.0, 2: 16.0, 4: 8.0, 8: 4.0, 16: 2.0, 32: 1.0})


def the_pass(device: str = "auto", *, frames: int = 8) -> ModelPass:
    return ModelPass(
        name="Smart Search",
        family="semantic",
        device=device,
        installed=lambda _w: True,
        runner=lambda: None,  # type: ignore[arg-type, return-value]
        asks=(Ask(weight(), (1, *ROW), frames),),
        picture=(8, 8),
    )


async def tuned_with(
    database: Database,
    card_cost: Callable[[int], float],
    *,
    cpu_cost: Callable[[int], float] = PROCESSOR,
    card: str = "nvidia",
    device: str = "auto",
    clock: Clock | None = None,
    busy: Callable[[], bool] = lambda: False,
    **card_made: Any,
) -> tuple[tuning.Tuning, Made, Made]:
    clock = clock or Clock()
    on_card = Made(clock, card_cost, **card_made)
    on_cpu = Made(clock, cpu_cost, seed=2)
    found = await tuning.tune_pass(
        the_pass(device),
        database,
        HERE,
        card=card,
        runner_on=lambda device: on_cpu if device == "cpu" else on_card,
        busy=busy,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    return found, on_card, on_cpu


@pytest.mark.parametrize(
    ("cost", "rows"),
    [(FLAT, 1), (BEST_AT_4, 4), (BEST_AT_32, 32)],
)
async def test_a_model_reads_at_the_size_its_card_was_measured_best_at(
    database: Database, cost: Callable[[int], float], rows: int
) -> None:
    found, _, _ = await tuned_with(database, cost, noise=0.01)

    assert found.sizes == {"probe.pictures": (rows, True)}
    assert tuned.chosen(weight(), "nvidia", HERE).rows == rows
    assert tuned.measured(weight(), "nvidia", HERE)


async def test_a_size_the_card_has_no_memory_for_is_never_chosen_nor_any_larger(
    database: Database,
) -> None:
    found, on_card, _ = await tuned_with(database, BEST_AT_32, no_memory_from=16)

    assert found.sizes["probe.pictures"] == (8, True)
    assert max(on_card.runs) == 8


async def test_a_size_whose_answers_differ_from_the_processors_is_never_chosen(
    database: Database,
) -> None:
    found, _, _ = await tuned_with(database, BEST_AT_32, wrong_from=16)

    assert found.sizes["probe.pictures"] == (8, True)
    assert found.wrong == ()


async def test_a_card_that_answers_wrong_alone_is_not_used_by_automatic(
    database: Database,
) -> None:
    found, _, _ = await tuned_with(database, BEST_AT_32, wrong_from=1)

    assert found.wrong == ("probe.pictures",)
    assert found.device == "cpu"
    assert not tuned.measured(weight(), "nvidia", HERE)
    assert tuned.automatic((weight(),), "nvidia", HERE) == "cpu"


async def test_a_card_slower_than_the_processor_for_a_file_is_left_by_automatic(
    database: Database,
) -> None:
    slow_card = per_picture({1: 400.0, 2: 400.0, 4: 400.0, 8: 400.0, 16: 400.0, 32: 400.0})
    found, _, _ = await tuned_with(database, slow_card, noise=0.01)

    assert found.device == "cpu"
    assert tuned.automatic((weight(),), "nvidia", HERE) == "cpu"


async def test_a_quicker_card_stays_under_automatic_and_a_device_chosen_by_hand_is_not_judged(
    database: Database,
) -> None:
    found, _, _ = await tuned_with(database, RADEON, noise=0.01)
    assert found.device == "nvidia"

    tuned.forget()
    found, _, _ = await tuned_with(database, RADEON, device="nvidia", noise=0.01)
    assert found.device is None, "chosen by hand: its size is tuned, never its device"
    assert found.sizes["probe.pictures"][1]


async def test_a_busy_machine_concludes_nothing_and_what_was_kept_stays(
    database: Database,
) -> None:
    await tuned.keep(database, weight(), "nvidia", HERE, tuned.Tuned(rows=4))

    found, _, _ = await tuned_with(database, BEST_AT_32, busy=lambda: True)

    assert found.sizes["probe.pictures"] == (4, False)
    assert tuned.chosen(weight(), "nvidia", HERE).rows == 4
    assert found.said


async def test_out_of_time_keeps_what_was_kept(database: Database) -> None:
    await tuned.keep(database, weight(), "nvidia", HERE, tuned.Tuned(rows=4))
    clock = Clock()
    # Every run takes longer than all the time allowed.
    found, _, _ = await tuned_with(database, lambda rows: 100.0, clock=clock)

    assert found.sizes["probe.pictures"] == (4, False)
    assert tuned.chosen(weight(), "nvidia", HERE).rows == 4


async def test_with_noise_the_choice_is_never_more_than_five_percent_off_the_best(
    database: Database,
) -> None:
    """Twenty runs with ten percent noise on every reading: the size kept is always one within
    5% of the best (4 or 8 here), never one alone, two, or the 32 that is 10% slower."""
    for seed in range(20):
        tuned.forget()
        found, _, _ = await tuned_with(database, BEST_AT_4, noise=0.1, seed=seed)
        rows, _ = found.sizes["probe.pictures"]
        assert rows in (4, 8), f"seed {seed}"


async def test_a_larger_size_that_is_no_better_never_replaces_the_one_kept(
    database: Database,
) -> None:
    """On a card where every size costs the same, a noisy run never moves a kept choice to a
    larger size; a smaller one proven as good may take its place."""
    for seed in range(10):
        await tuned.keep(database, weight(), "nvidia", HERE, tuned.Tuned(rows=4))
        found, _, _ = await tuned_with(database, FLAT, noise=0.1, seed=seed)
        assert found.sizes["probe.pictures"][0] <= 4, f"seed {seed}"


async def test_on_directml_each_size_is_its_own_session_and_padding_starts_where_it_pays(
    database: Database,
) -> None:
    found, on_card, _ = await tuned_with(database, RADEON, card="amd", noise=0.01)

    rows, sure = found.sizes["probe.pictures"]
    assert sure and rows >= 8
    loaded = {one.id for one in on_card.loads}
    assert {f"probe.pictures~{size}" for size in (1, 2, 4, 8, 16, 32)} <= loaded
    # 16 at 2.0 ms a picture is 32 ms; one alone 5.0: padding pays from 7 rows.
    expected = 7 if rows == 16 else None
    if expected is not None:
        assert found.pad_from["probe.pictures"] == expected
    sent = tuned.for_load(weight(), "amd", HERE)
    assert (sent.group_rows, sent.pad_from) == (rows, found.pad_from["probe.pictures"])


def test_picture_like_inputs_are_fixed_and_read_as_pictures() -> None:
    first = tuning_answers.picture_like(ROW, 4)
    assert np.array_equal(first, tuning_answers.picture_like(ROW, 4))
    assert first.dtype == np.float32 and first.min() >= -1.0 and first.max() <= 1.0
    # Smooth: neighbouring pixels close, unlike noise.
    assert float(np.abs(np.diff(first, axis=-1)).mean()) < 0.3
    ids = tuning_answers.picture_like((16,), 2)
    assert ids.dtype == np.int64


def test_agreement_is_the_worst_rows_cosine() -> None:
    same = np.array([[1.0, 0.0], [0.0, 1.0]])
    assert tuning_answers.agreement(same, same) == pytest.approx(1.0)
    swapped = same[::-1]
    assert tuning_answers.agreement(swapped, same) == pytest.approx(0.0)


async def test_every_installed_pass_on_a_card_is_tuned_and_the_rest_left(
    database: Database,
) -> None:
    clock = Clock()
    made = Made(clock, BEST_AT_4)
    on = replace(the_pass("nvidia"), runner_on=lambda _device: made)
    passes = [
        on,
        replace(on, name="On the CPU", device="cpu"),
        replace(on, name="Not here", installed=lambda _w: False),
        replace(on, name="Not wired", runner_on=None),
    ]

    found = await tuning.tune_all(
        passes,
        database,
        HERE,
        ("CUDAExecutionProvider",),
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )

    assert [one.name for one in found] == ["Smart Search"]


@pytest.mark.parametrize(
    ("alone", "group", "rows", "padded"),
    [
        (200.0, 400.0, 8, 5),  # 8 cost 20 ms, one 5 ms: four alone cost as much, so from 5
        (200.0, 1600.0, 8, 2),  # a group nearly free: padded from two
        (200.0, 200.0, 8, 8),  # a group no quicker a picture: only a full one
        (200.0, 400.0, 1, 0),  # one at a time: nothing to pad
    ],
)
def test_padding_starts_where_a_padded_group_costs_less_than_its_pictures_alone(
    alone: float, group: float, rows: int, padded: int
) -> None:
    """Readings are pictures a second."""
    figures = (
        Figure(candidate=1, readings=(alone, alone)),
        Figure(candidate=rows, readings=(group, group)),
    )
    assert tuning.pad_from(Choice(rows, "clear", figures), rows) == padded


# --- every model checked, sessions held, one pass failing ----------------------------------------


@dataclass
class Several(Made):
    """Models with three outputs; the finder's at `wrong_output` answered otherwise here."""

    wrong_output: int | None = None

    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]:
        found = super().run(loaded, blob)[0]
        answers = [found, found * 3.0, found[:, :2]]
        if self.wrong_output is not None and loaded.weight.id == "probe.finder":
            answers[self.wrong_output] = -answers[self.wrong_output]
        return answers


def with_finder(device: str = "auto") -> ModelPass:
    finder = weight(role="detector", name="finder")
    one = the_pass(device)
    return replace(one, asks=(*one.asks, Ask(finder, (1, *ROW), 1)))


@pytest.mark.parametrize("output", [0, 1, 2])
async def test_a_model_read_alone_must_answer_every_output_as_the_processor_does(
    database: Database, output: int
) -> None:
    clock = Clock()
    on_card = Several(clock, RADEON, noise=0.01, wrong_output=output)
    on_cpu = Several(clock, PROCESSOR, seed=2)
    found = await tuning.tune_pass(
        with_finder(),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: on_cpu if device == "cpu" else on_card,
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.wrong == ("probe.finder",) and found.device == "cpu"

    same = Several(clock, RADEON, noise=0.01)
    agreed = await tuning.tune_pass(
        with_finder(),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: on_cpu if device == "cpu" else same,
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert agreed.wrong == ()


@dataclass
class Sessions(Made):
    """A DirectML card with memory for `room` sessions of ours at a time."""

    room: int = 3
    held: set[str] = field(default_factory=set)
    most: int = 0

    def load(self, weight: Weight) -> Loaded:
        if weight.id not in self.held:
            if len(self.held) >= self.room:
                raise OutOfMemory("no memory for another session")
            self.held.add(weight.id)
            self.most = max(self.most, len(self.held))
        return super().load(weight)

    def unload(self) -> None:
        self.held.clear()


async def test_on_directml_the_climb_holds_one_session_and_the_rounds_no_more_than_three(
    database: Database,
) -> None:
    clock = Clock()
    on_card = Sessions(clock, RADEON, noise=0.01, room=3)
    found = await tuning.tune_pass(
        the_pass(),
        database,
        HERE,
        card="amd",
        runner_on=lambda device: Made(clock, PROCESSOR, seed=2) if device == "cpu" else on_card,
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    rows, sure = found.sizes["probe.pictures"]
    assert sure and rows >= 8
    assert on_card.most <= tuning.NEAR


async def test_a_size_that_does_not_fit_beside_others_is_not_said_to_lack_memory(
    database: Database,
) -> None:
    clock = Clock()
    on_card = Sessions(clock, RADEON, noise=0.01, room=1)
    choice, _ = await tuning.tune_size(
        on_card,
        weight(),
        ROW,
        tuning_answers.expected_answers(Made(clock, PROCESSOR), weight(), ROW),
        card="amd",
        held=1,
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    unfit = [one.unfit for one in choice.figures if one.unfit]
    assert unfit and all("no memory" not in why for why in unfit)
    assert choice.figure(32) is not None, "each size climbed alone fitted"


async def test_one_pass_that_cannot_be_measured_says_so_and_the_next_goes_on(
    database: Database,
) -> None:
    clock = Clock()

    class Refuses(Made):
        def load(self, weight: Weight) -> Loaded:
            raise RuntimeError("the model would not open.")

    good = Made(clock, BEST_AT_4)
    broken = replace(
        the_pass("nvidia"),
        name="Faces",
        runner_on=lambda _device: Refuses(clock, BEST_AT_4),
    )
    words = replace(
        the_pass("nvidia"),
        name="Watermarks",
        words=(Ask(weight(role="word reader", name="words"), (1, 16), 1),),
        runner_on=lambda device: Refuses(clock, PROCESSOR) if device == "cpu" else good,
    )
    fine = replace(the_pass("nvidia"), runner_on=lambda _device: good)

    def unknown(_device: str) -> Made:
        raise KeyError("no such device")

    lost = replace(the_pass("nvidia"), name="Lost", runner_on=unknown)

    found = await tuning.tune_all(
        [broken, words, lost, fine],
        database,
        HERE,
        ("CUDAExecutionProvider",),
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert [one.name for one in found] == ["Faces", "Watermarks", "Lost", "Smart Search"]
    assert found[2].said == ("Lost couldn't be measured: 'no such device'.",)
    assert found[0].said == ("Faces couldn't be measured: the model would not open.",)
    assert found[1].said and "couldn't be measured" in found[1].said[-1]
    assert found[3].sizes["probe.pictures"][1]


async def test_a_kept_size_never_compared_stays_where_nothing_was_proven() -> None:
    """The climb stops at 2 on a flat card; other programs turn busy in the first round after it.
    The size kept, 8, was never read round after round nor left far behind: it stays."""
    clock = Clock()
    flat = Made(clock, FLAT)
    expected = tuning_answers.expected_answers(Made(clock, PROCESSOR), weight(), ROW)
    began = clock.now

    def busy() -> bool:
        # The climb (1 and 2, 0.6 s), two warm-up readings (0.6 s) and the first round (0.6 s).
        return clock.now - began > 1.9

    choice, _ = await tuning.tune_size(
        flat,
        weight(),
        ROW,
        expected,
        card="nvidia",
        held=8,
        busy=busy,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert choice.chosen is None and {one.candidate for one in choice.figures if one.readings} == {
        1,
        2,
    }
    assert choice.settled(8, kept=True) == (8, False)
    assert choice.settled(8) == (1, False), "a default, not kept: on a flat card the smaller wins"


async def test_a_card_cold_after_the_processors_turn_is_timed_warm(database: Database) -> None:
    """The card's first run after the processor's turn costs two seconds more, as a card that
    lowered its clock does; warm it reads a file three times as fast. The lead-in keeps that cost
    out of the timed reading, so the card stays."""
    clock = Clock()
    turn = ["card"]

    class Cold(Made):
        def run(
            self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
        ) -> list[np.ndarray]:
            if self is on_card and turn[0] == "cpu":
                self.clock.now += 2.0
            turn[0] = "card" if self is on_card else "cpu"
            return super().run(loaded, blob, outputs=outputs)

    on_card = Cold(clock, per_picture({1: 40.0, 2: 40.0, 4: 40.0, 8: 40.0, 16: 40.0, 32: 40.0}))
    on_cpu = Cold(clock, per_picture({1: 120.0}), seed=2)
    found = await tuning.tune_pass(
        the_pass(),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: on_cpu if device == "cpu" else on_card,
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.device == "nvidia"


async def test_a_new_shape_s_first_run_is_never_what_is_timed(database: Database) -> None:
    """Every size costs the same a picture, but the first run at a size other than the last one
    costs half a second more (a new shape is set up): timed, it would make the largest size look
    best. Taken untimed, the smallest stays."""
    clock = Clock()

    class Shapes(Made):
        last = 0

        def run(
            self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
        ) -> list[np.ndarray]:
            if len(blob) != self.last:
                self.clock.now += 0.5
                self.last = len(blob)
            return super().run(loaded, blob, outputs=outputs)

    found, _, _ = await tuned_with(database, FLAT, clock=clock)
    assert found.sizes["probe.pictures"][0] <= 2
    tuned.forget()
    on_card = Shapes(clock, FLAT)
    sized = await tuning.tune_pass(
        the_pass("nvidia"),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: Made(clock, PROCESSOR) if device == "cpu" else on_card,
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert sized.sizes["probe.pictures"][0] <= 2


async def test_every_size_tried_on_directml_is_opened_from_the_models_own_file(
    settings: Settings,
) -> None:
    """Each size is a session of its own, under a name of its own, on the one file there is."""
    store = WeightStore(settings, "probe")
    model = weight()
    store.directory().mkdir(parents=True)
    store.path_of(model).write_bytes(b"the model")
    asked: list[Weight] = []

    class Refusing:
        def load(self, one: Weight) -> Loaded:
            asked.append(one)
            assert store.installed(one), one.id
            raise RuntimeError("far enough")

        def run(self, *_: Any, **__: Any) -> list[np.ndarray]:
            raise AssertionError

        def unload(self) -> None: ...

    await tuning.tune_size(
        Refusing(), model, ROW, np.ones((8, 4)), card="amd", held=8, busy=lambda: False, poll=None
    )
    assert asked and asked[0].id != model.id


async def test_only_the_outputs_the_feature_reads_are_fetched_and_compared(
    database: Database,
) -> None:
    """Smart Search reads the pooled vector alone: the hidden states beside it are never fetched,
    timed or compared."""
    clock = Clock()

    class TwoOutputs(Made):
        def run(
            self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
        ) -> list[np.ndarray]:
            pooled = super().run(loaded, blob, outputs=outputs)[0]
            if outputs is None:
                self.clock.now += 1.0  # copying what nobody reads
                return [np.ones_like(pooled), pooled]  # the hidden states first
            return [pooled]

    on_card = TwoOutputs(clock, BEST_AT_4, noise=0.01)
    on_cpu = TwoOutputs(clock, PROCESSOR, seed=2)
    pooled = replace(the_pass(), asks=(replace(the_pass().asks[0], outputs=("pooled",)),))
    found = await tuning.tune_pass(
        pooled,
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: on_cpu if device == "cpu" else on_card,
        busy=lambda: False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert set(on_card.asked) == {("pooled",)} and set(on_cpu.asked) == {("pooled",)}
    assert found.sizes["probe.pictures"] == (4, True) and found.wrong == ()


# --- groups as they really come, and a run cut short -------------------------------------------


async def test_no_size_is_tried_above_the_pictures_that_can_be_waiting(database: Database) -> None:
    """Two files side by side, three pictures each: six at most."""
    clock = Clock()
    on_card = Made(clock, BEST_AT_32, noise=0.01)
    found = await tuning.tune_pass(
        the_pass("nvidia", frames=3),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: Made(clock, PROCESSOR) if device == "cpu" else on_card,
        busy=lambda: False,
        side_by_side=2,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert max(on_card.runs) <= 6 and found.sizes["probe.pictures"][0] == 4


def test_on_directml_a_size_is_weighed_over_the_groups_that_really_come() -> None:
    """32 together cost 1.9 ms a picture full, 16 cost 2.0, one alone 5.0. With at most 16
    waiting, 32 always pads to 32 or reads one at a time: 16 is the quicker there."""
    cost = {1: 0.005, 16: 0.032, 32: 0.0608}
    assert tuning.group_cost(16, cost, 16) < tuning.group_cost(32, cost, 16)
    assert tuning.group_cost(32, cost, 1000) < tuning.group_cost(16, cost, 1000), "many waiting"
    figures = (
        Figure(1, (200.0, 200.0)),
        Figure(16, (500.0, 500.0)),
        Figure(32, (526.0, 526.0)),
    )
    weighed = tuning._as_groups_come(Choice(32, "clear", figures, standing=(32,)), 16)
    assert weighed.chosen == 16
    unsure = tuning._as_groups_come(Choice(None, "too_close", figures, standing=(16, 32)), 16)
    assert unsure.chosen is None and unsure.settled(32) == (16, False)


def two_features(card: Made, cpu: Made) -> list[ModelPass]:
    def runner_on(device: str) -> Made:
        return cpu if device == "cpu" else card

    faces = replace(
        the_pass(),
        name="Faces",
        asks=(Ask(weight(name="faces"), (1, *ROW), 8),),
        runner_on=runner_on,
    )
    return [faces, replace(the_pass(), runner_on=runner_on)]


async def test_the_steps_go_device_first_then_the_model_handed_most_pictures_a_file(
    database: Database,
) -> None:
    clock = Clock()
    faces, search = two_features(Made(clock, BEST_AT_4), Made(clock, PROCESSOR))
    passes = [faces, replace(search, asks=(Ask(weight(), (1, *ROW), 12),))]
    planned = tuning.steps(passes, HERE, ("CUDAExecutionProvider",))
    assert [step.said for step in planned] == [
        "Faces: device",
        "Smart Search: device",
        "Smart Search: probe.pictures",
        "Faces: probe.faces",
    ]
    await tuned.keep(database, weight(name="faces"), "nvidia", HERE, tuned.Tuned(rows=4))
    await tuned.keep_automatic(database, (weight(),), "nvidia", HERE, "nvidia")
    left = tuning.steps(passes, HERE, ("CUDAExecutionProvider",), skip_measured=True)
    assert [step.said for step in left] == ["Faces: device", "Smart Search: probe.pictures"], (
        "a stopped run carries on with only the steps not kept"
    )


async def _choices(database: Database, slower: float, quiet: float | None) -> dict[str, Any]:
    """Both features tuned on a simulated PC `slower` times slower, busy every other `quiet`
    seconds (None: never): the sizes and devices chosen."""
    tuned.forget()
    clock = Clock()

    def scaled(costs: dict[int, float]) -> Callable[[int], float]:
        return per_picture({rows: ms * slower for rows, ms in costs.items()})

    card = Made(clock, scaled({1: 9.0, 2: 6.0, 4: 3.0, 8: 2.2, 16: 2.1, 32: 2.15}), noise=0.02)
    cpu = Made(clock, scaled({1: 40.0}), seed=2, noise=0.02)

    def busy() -> bool:
        return quiet is not None and (clock.now // quiet) % 2 == 1

    found = await tuning.tune_all(
        two_features(card, cpu),
        database,
        HERE,
        ("CUDAExecutionProvider",),
        busy=busy,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    return {one.name: (one.sizes, one.device) for one in found}


async def test_a_pc_ten_times_slower_or_quiet_only_twenty_seconds_at_a_time_chooses_the_same(
    database: Database,
) -> None:
    """No length to outgrow: each step ends on its answer, waits for quiet, and is kept."""
    undisturbed = await _choices(database, 1.0, None)
    assert undisturbed["Faces"][1] == "nvidia" and undisturbed["Faces"][0]["probe.faces"][1]
    assert await _choices(database, 10.0, None) == undisturbed
    assert await _choices(database, 1.0, 20.0) == undisturbed
    assert await _choices(database, 10.0, 20.0) == undisturbed
    assert await _choices(database, 1.0, 3.0) == undisturbed, "quiet for less than any step"


async def test_on_directml_the_size_kept_is_the_quickest_as_groups_come(
    database: Database,
) -> None:
    """Full, 16 together are the quickest (2.0 ms a picture against 8's 2.3), but with at most 16
    pictures waiting (two files side by side, eight pictures each) most groups come short: 8
    wastes less on padding, so 8 is kept."""
    clock = Clock()
    card = per_picture({1: 5.0, 2: 4.0, 4: 3.0, 8: 2.3, 16: 2.0, 32: 1.9})
    found, _, _ = await tuned_with(database, card, card="amd", noise=0.005)
    assert found.sizes["probe.pictures"][0] == 32, "with nothing to cap it, full groups"
    tuned.forget()
    on_card = Made(clock, card, noise=0.005)
    found = await tuning.tune_pass(
        the_pass("amd"),
        database,
        HERE,
        card="amd",
        runner_on=lambda device: Made(clock, PROCESSOR) if device == "cpu" else on_card,
        busy=lambda: False,
        side_by_side=2,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.sizes["probe.pictures"][0] == 8


async def test_the_first_turn_on_each_device_leads_in_with_a_whole_file(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On DirectML a group's session opens the first time a group comes; a quarter-file lead-in
    of three pictures opens nothing, so the first lead-in on each device is the whole file."""
    clock = Clock()
    shares: list[tuple[int, float]] = []
    real = tuning.one_file

    def recorded(runner: Any, one: Any, rows: Any, share: float = 1.0, now: Any = None) -> float:
        shares.append((id(runner), share))
        return real(runner, one, rows, share, now or clock)

    monkeypatch.setattr(tuning, "one_file", recorded)
    on_card = Made(clock, RADEON, noise=0.01)
    on_cpu = Made(clock, PROCESSOR, seed=2)
    await tuning.tune_pass(
        the_pass(frames=12),
        database,
        HERE,
        card="amd",
        runner_on=lambda device: on_cpu if device == "cpu" else on_card,
        busy=lambda: False,
        size_seconds=0.0,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    first: dict[int, float] = {}
    for runner, share in shares:
        first.setdefault(runner, share)
    assert first == {id(on_card): 1.0, id(on_cpu): 1.0}
    assert any(share < 1.0 for _, share in shares), "later turns lead in with a quarter"


async def test_a_lead_in_goes_on_until_the_device_has_run_half_a_second(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A quick model's file is a few milliseconds: one lead-in of it leaves a card's clock low."""
    clock = Clock()
    leads: list[float] = []
    real = tuning.one_file

    def recorded(runner: Any, one: Any, rows: Any, share: float = 1.0, now: Any = None) -> float:
        began = clock.now
        seconds = real(runner, one, rows, share, now or clock)
        if share == tuning.LEAD_IN or (share == 1.0 and runner is on_card):
            leads.append(clock.now - began)
        return seconds

    monkeypatch.setattr(tuning, "one_file", recorded)
    on_card = Made(clock, per_picture({1: 0.5, 4: 0.2, 8: 0.15}), noise=0.01)
    on_cpu = Made(clock, PROCESSOR, seed=2)
    await tuning.tune_pass(
        the_pass(frames=12),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: on_cpu if device == "cpu" else on_card,
        busy=lambda: False,
        size_seconds=0.0,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert len(leads) > 10, "a few milliseconds a lead-in: run again until half a second"


async def test_no_step_starts_while_busy_and_the_rest_wait_for_the_next_quiet(
    database: Database,
) -> None:
    clock = Clock()
    card = Made(clock, BEST_AT_4)
    found = await tuning.tune_all(
        two_features(card, Made(clock, PROCESSOR)),
        database,
        HERE,
        ("CUDAExecutionProvider",),
        busy=lambda: True,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert card.runs == [], "nothing loaded or run while other programs are busy"
    assert clock.now >= tuning.QUIET_WAIT_SECONDS
    assert found[0].said == (
        "Faces, Smart Search: not measured yet, because the computer was busy. Sift measures again when the computer is quiet.",
    )


@dataclass
class Stepped(Made):
    """A card the feature hands decoded frames to through a step, prepared beside the model."""

    steps: list[tuple[str, int]] = field(default_factory=list)

    def step(self, step: Any, picture: Any, params: Any, **_: Any) -> dict[str, Any]:
        frames = np.asarray(picture.array)
        many = frames if frames.ndim == 4 else frames[None]
        self.steps.append((step.function, len(many)))
        found = self.run(self.load(weight()), tuning_answers.from_frames(many))[0]
        return {"vectors": found} if frames.ndim == 4 else {"vector": found[0]}


def by_step(device: str = "auto") -> ModelPass:
    from sift.kernel.ml.steps import Step

    ask = Ask(
        weight(),
        (1, *ROW),
        8,
        step=Step("sift.probe", "describe_many"),
        single=Step("sift.probe", "describe"),
        params=(("family", "standard"),),
        frame=(ROW[1], ROW[2], ROW[0]),
    )
    return replace(the_pass(device), asks=(ask,))


@pytest.mark.parametrize("card", ["nvidia", "amd"])
async def test_a_feature_run_by_a_step_has_its_sizes_timed_through_the_step(
    database: Database, card: str
) -> None:
    """On a card the sizes go through the step as decoded frames, one alone to its own step, and
    the step's answers are checked against the processor's; on DirectML, whose sizes are sessions
    of their own, the model is run directly."""
    clock = Clock()
    on_card = Stepped(clock, BEST_AT_4, noise=0.005)
    found = await tuning.tune_pass(
        by_step(card),
        database,
        HERE,
        card=card,
        runner_on=lambda device: Made(clock, PROCESSOR) if device == "cpu" else on_card,
        busy=lambda: False,
        device_step=False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.wrong == () and found.sizes["probe.pictures"][1]
    if card == "nvidia":
        assert found.sizes["probe.pictures"][0] == 4
        assert {name for name, rows in on_card.steps if rows == 1} == {"describe"}
        assert {name for name, rows in on_card.steps if rows > 1} == {"describe_many"}
        assert len(on_card.runs) == len(on_card.steps), "every run came through the step"
    else:
        assert on_card.steps == []


async def test_a_run_s_tuning_ends_by_its_deadline_and_says_what_it_left(
    database: Database,
) -> None:
    """Inside the benchmark's clock: a busy device waits only its step's room, never past the
    stage's end, and what was left is said as not measured; none left at all runs nothing."""
    clock = Clock()
    card = Made(clock, BEST_AT_4)
    until = clock.now + 40.0
    found = await tuning.tune_all(
        two_features(card, Made(clock, PROCESSOR)),
        database,
        HERE,
        ("CUDAExecutionProvider",),
        busy=lambda: True,
        until=until,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert card.runs == [] and clock.now <= until + 1.0
    assert found[0].said == ("Faces, Smart Search: not measured, other programs were busy.",)
    late = await tuning.tune_all(
        two_features(card, Made(clock, PROCESSOR)),
        database,
        HERE,
        ("CUDAExecutionProvider",),
        busy=lambda: False,
        until=clock.now - 1.0,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert card.runs == []
    assert late[0].said == ("Faces, Smart Search: not measured, it ran out of time.",)
