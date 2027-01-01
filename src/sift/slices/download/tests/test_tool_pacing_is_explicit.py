# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

import pytest

from sift.slices.download.sources.argv import (
    CONCERNS,
    Shape,
    build_gallerydl_argv,
    build_ytdlp_argv,
)
from sift.slices.download.sources.policy import READ_OFF_A_SETTING
from sift.slices.download.sources.tuning import (
    PACING,
    POLICY,
    Filters,
    Pacing,
    RunPolicy,
)

_BUILDERS = {"ytdlp": build_ytdlp_argv, "gallerydl": build_gallerydl_argv}


def _leaves(shape: type, prefix: str = "") -> set[str]:
    found: set[str] = set()
    for field in fields(shape):
        path = f"{prefix}{field.name}"
        inner: Any = field.type
        if inner in (Pacing, Filters) or (isinstance(inner, type) and is_dataclass(inner)):
            found |= _leaves(inner, f"{path}.")
        elif field.name in ("pacing", "filters"):
            found |= _leaves(Pacing if field.name == "pacing" else Filters, f"{path}.")
        else:
            found.add(path)
    return found


def test_every_value_sift_decides_is_handed_to_the_tools() -> None:
    named = {concern.value for concern in CONCERNS}
    assert _leaves(RunPolicy) - {"quality"} - READ_OFF_A_SETTING.keys() == named
    assert not READ_OFF_A_SETTING.keys() & named, "a value read off a setting is not told twice"


@pytest.mark.parametrize("tool", sorted(_BUILDERS))
def test_every_command_carries_every_concern_that_has_a_value(tool: str, tmp_path: Path) -> None:
    command = _BUILDERS[tool]("https://example.com/x", tmp_path)
    for concern in CONCERNS:
        flag = getattr(concern, tool)
        if flag is None:
            continue
        if concern.shape in (Shape.SWITCH, Shape.OPTIONAL, Shape.SIZE):
            continue
        assert flag in command, f"{tool} runs without {concern.value} being set"


@pytest.mark.parametrize("tool", sorted(_BUILDERS))
def test_a_different_policy_reaches_the_command(tool: str, tmp_path: Path) -> None:
    slower = RunPolicy(
        pacing=Pacing(
            seconds_between_requests=9.5,
            retries=1,
            timeout_seconds=99.0,
            wait_after_too_many_requests=5.0,
            bytes_per_second=512_000,
        ),
        filters=Filters(at_least_bytes=2048, at_most_bytes=4096),
        verbose=True,
    )
    command = _BUILDERS[tool]("https://example.com/x", tmp_path, policy=slower)
    for concern in CONCERNS:
        flag = getattr(concern, tool)
        if flag is None:
            continue
        assert flag in command
        if concern.shape is not Shape.SWITCH:
            value = command[command.index(flag) + 1]
            assert value not in ("", "None")


def test_the_pacing_is_a_real_pause_rather_than_none() -> None:
    assert PACING.seconds_between_requests > 0
    assert PACING.wait_after_too_many_requests > 0
    assert PACING.retries <= 3


def test_nothing_is_filtered_or_capped_out_of_the_box() -> None:
    assert POLICY.pacing.bytes_per_second is None
    assert POLICY.filters.at_least_bytes is None
    assert POLICY.filters.at_most_bytes is None
    assert POLICY.verbose is False
