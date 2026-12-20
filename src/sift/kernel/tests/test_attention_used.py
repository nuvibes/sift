# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person using Sift from any device steps background work back, as input on this computer does.

The beat marks `USED`; the pool's next reconfigure reads it. Driven with a clock a test moves, so
the minute is crossed in both directions without waiting for one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel import attention
from sift.kernel.attention import ATTENTION_SECONDS, Attention, Used
from sift.kernel.config import Settings

#: The module's own reading, kept before the suite's fixture swaps it for a stand-in.
_SHARED = attention.ATTENTION


class _Clock:
    def __init__(self) -> None:
        self.at = 1_000.0

    def __call__(self) -> float:
        return self.at


def _refuses() -> float | None:
    raise AssertionError("not read with the setting off or while measuring")


def test_a_beat_steps_back_at_the_next_reconfigure_and_ends_a_minute_after_the_last() -> None:
    clock = _Clock()
    used = Used(clock=clock)
    reader = Attention(lambda: None, since_used=used.seconds_since)
    assert reader.workers(8, step_back=True) == 8
    used.now()
    assert reader.workers(8, step_back=True) == 2
    assert (reader.cause, reader.holding) == ("using", True)
    clock.at += ATTENTION_SECONDS - 1
    assert reader.workers(8, step_back=True) == 2
    clock.at += 2
    assert reader.workers(8, step_back=True) == 8
    assert reader.cause is None


def test_input_comes_first_then_a_person_using_sift_then_a_clip_then_other_programs() -> None:
    since: dict[str, float | None] = {"input": 1.0, "used": 1.0}
    reader = Attention(
        lambda: since["input"], since_used=lambda: since["used"], since_played=lambda: 1.0
    )

    def cause() -> str | None:
        reader.workers(8, step_back=True, others_busy=True)
        return reader.cause

    assert cause() == "input"
    since["input"] = None
    assert cause() == "using"
    since["used"] = ATTENTION_SECONDS + 1
    assert cause() == "playing"


def test_turbo_mode_overrules_a_person_using_sift() -> None:
    reader = Attention(lambda: None, since_used=lambda: 1.0)
    reader.press(full=True)
    assert reader.workers(8, step_back=True) == 8
    assert (reader.turbo_mode, reader.holding, reader.cause) == (True, False, "using")
    reader.press(full=False)
    assert reader.workers(8, step_back=True) == 2


def test_the_setting_off_or_a_benchmark_never_reads_a_person_using_sift() -> None:
    reader = Attention(lambda: None, since_used=_refuses)
    assert reader.workers(8, step_back=False) == 8
    assert reader.workers(8, step_back=True, measuring=True) == 8
    assert reader.cause is None


def test_the_shared_reading_hears_the_beat() -> None:
    assert _SHARED._since_used is attention.seconds_since_used


def _stand_in(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, milliseconds: str | None) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    if milliseconds is None:
        monkeypatch.delenv("SIFT_ATTENTION_FAKE_USED_MS", raising=False)
    else:
        monkeypatch.setenv("SIFT_ATTENTION_FAKE_USED_MS", milliseconds)
    settings = Settings()
    monkeypatch.setattr(attention, "get_settings", lambda: settings)


def test_with_no_stand_in_the_beat_is_read(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _stand_in(monkeypatch, tmp_path, None)
    clock = _Clock()
    monkeypatch.setattr(attention, "USED", Used(clock=clock))
    assert attention.seconds_since_used() is None
    attention.USED.now()
    clock.at += 5
    assert attention.seconds_since_used() == 5.0


def test_the_stand_in_holds_the_cause_on_or_off_whatever_the_beats_say(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(attention, "USED", Used(clock=_Clock()))
    attention.USED.now()
    _stand_in(monkeypatch, tmp_path, "600000")
    assert attention.seconds_since_used() == 600.0
    assert (
        Attention(lambda: None, since_used=attention.seconds_since_used).workers(6, step_back=True)
        == 6
    )
    _stand_in(monkeypatch, tmp_path, "0")
    reader = Attention(lambda: None, since_used=attention.seconds_since_used)
    assert reader.workers(6, step_back=True) == 2
    assert reader.cause == "using"
