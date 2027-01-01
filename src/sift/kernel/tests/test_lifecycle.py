# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel import lifecycle


@pytest.fixture(autouse=True)
def _clean() -> object:
    lifecycle.forget()
    yield
    lifecycle.forget()


def test_a_backend_nobody_is_watching_refuses_rather_than_stopping() -> None:
    assert lifecycle.can_restart() is False
    assert lifecycle.ask_to_restart() is False
    assert lifecycle.was_asked_to_restart() is False


def test_a_supervised_backend_is_asked_to_stop_the_clean_way() -> None:
    stopped: list[bool] = []
    lifecycle.stops_with(lambda: stopped.append(True))

    assert lifecycle.can_restart() is True
    assert lifecycle.ask_to_restart() is True
    assert stopped == [True]


def test_the_stop_is_remembered_so_the_exit_code_can_say_so() -> None:
    lifecycle.stops_with(lambda: None)
    lifecycle.ask_to_restart()

    assert lifecycle.was_asked_to_restart() is True


def test_a_refused_ask_is_not_remembered_as_one() -> None:
    lifecycle.ask_to_restart()

    assert lifecycle.was_asked_to_restart() is False


def test_the_two_halves_agree_on_the_number() -> None:
    shell = Path(__file__).resolve().parents[4] / "desktop" / "src" / "backend.ts"
    if not shell.is_file():
        pytest.skip("no desktop shell beside this tree")

    said = shell.read_text(encoding="utf-8")

    assert f"ASKED_TO_RESTART = {lifecycle.RESTART_EXIT_CODE}" in said
