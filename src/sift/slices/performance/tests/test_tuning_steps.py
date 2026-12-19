# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tuning's smaller rules: a size beaten without rounds, a file's runs as the feature makes
them, and a card that answers wrong or fails part way."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace

import numpy as np
import pytest

from sift.kernel.db import Database
from sift.kernel.ml import tuned
from sift.kernel.ml.runtime import Loaded
from sift.slices.performance import tuning
from sift.slices.performance.choosing import Choice, Figure
from sift.slices.performance.measure_models import Ask
from sift.slices.performance.tests.test_tuning import (
    BEST_AT_4,
    HERE,
    PROCESSOR,
    ROW,
    Clock,
    Made,
    Stepped,
    by_step,
    the_pass,
    weight,
)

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


def test_a_size_at_or_past_one_that_did_not_fit_is_beaten() -> None:
    assert tuning._beaten(8, {1: 1.0}, {4: "no memory"})
    assert tuning._beaten(4, {1: 1.0}, {4: "no memory"})
    assert not tuning._beaten(2, {1: 1.0}, {4: "no memory"})


def test_groups_as_they_come_change_nothing_with_one_size_or_the_same_answer() -> None:
    alone = Choice(8, "clear", (Figure(8, (500.0, 500.0)),), standing=(8,))
    assert tuning._as_groups_come(alone, 16) is alone
    figures = (Figure(1, (100.0, 100.0)), Figure(16, (900.0, 900.0)))
    agreed = Choice(16, "clear", figures, standing=(16,))
    assert tuning._as_groups_come(agreed, 16) is agreed


def test_a_model_read_alone_runs_a_file_s_pictures_as_one_run() -> None:
    clock = Clock()
    runner = Made(clock, PROCESSOR)
    finder = Ask(weight(role="detector", name="finder"), (3, *ROW), 2)
    one = replace(the_pass(), asks=(finder,))
    seconds = tuning.one_file(runner, one, {"probe.finder": 1}, 1.0, clock)
    assert runner.runs == [3, 3], "two runs of the file's three pictures, as the feature makes"
    assert seconds == pytest.approx(clock.now)


async def test_a_feature_run_by_a_step_is_timed_through_it_on_the_device_too(
    database: Database,
) -> None:
    clock = Clock()
    on_card = Stepped(clock, BEST_AT_4)
    found = await tuning.tune_pass(
        by_step(),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: Stepped(clock, PROCESSOR) if device == "cpu" else on_card,
        busy=lambda: False,
        sizes_of=(),
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.device == "nvidia" and found.sizes == {}
    assert on_card.steps and len(on_card.runs) == len(on_card.steps), "every run came through it"


async def test_a_size_step_that_answers_wrong_alone_leaves_automatic_on_the_processor(
    database: Database,
) -> None:
    clock = Clock()
    found = await tuning.tune_pass(
        the_pass("auto"),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: (
            Made(clock, PROCESSOR) if device == "cpu" else Made(clock, BEST_AT_4, wrong_from=1)
        ),
        busy=lambda: False,
        device_step=False,
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.wrong == ("probe.pictures",) and found.device is None
    assert tuned.automatic((weight(),), "nvidia", HERE) == "cpu"


class WrongWords(Made):
    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]:
        found = super().run(loaded, blob, outputs=outputs)
        if loaded.weight.id == "probe.words":
            return [-one[::-1] for one in found]
        return found


async def test_words_the_card_answers_otherwise_are_said_and_keep_automatic_off_it(
    database: Database,
) -> None:
    clock = Clock()
    words = tuple(
        Ask(weight(role="word reader", name=name), (1, 16), 1) for name in ("titles", "words")
    )
    found = await tuning.tune_pass(
        the_pass("auto"),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: (
            Made(clock, PROCESSOR) if device == "cpu" else WrongWords(clock, BEST_AT_4)
        ),
        words=words,
        busy=lambda: False,
        sizes_of=(),
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.wrong == ("probe.words",) and found.device == "cpu"
    assert "Smart Search: the GPU's answers for words differ from the CPU's." in found.said


class LostPartWay(Made):
    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]:
        raise RuntimeError("the card went away")


async def test_a_card_lost_while_the_devices_are_compared_is_never_chosen(
    database: Database,
) -> None:
    clock = Clock()
    found = await tuning.tune_pass(
        the_pass("auto"),
        database,
        HERE,
        card="nvidia",
        runner_on=lambda device: (
            Made(clock, PROCESSOR) if device == "cpu" else LostPartWay(clock, BEST_AT_4)
        ),
        busy=lambda: False,
        sizes_of=(),
        clock=clock,
        sleep=clock.sleep,
        poll=None,
    )
    assert found.device != "nvidia"
    assert tuned.automatic((weight(),), "nvidia", HERE) != "nvidia"
