# SPDX-License-Identifier: AGPL-3.0-or-later
"""The resource watch: peaks per resource, the full ones named, and the system readers."""

from __future__ import annotations

import ctypes
import sys
from typing import Any

import pytest

from sift.slices.performance import resources
from sift.slices.performance.resources import Use, UseWatch

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the readers are the Windows ones")


def test_full_names_each_resource_at_or_over_the_line() -> None:
    use = Use(processor=90.0, card=89.9, encoder=None, card_memory=100.0)
    assert use.full() == (resources.PROCESSOR, resources.CARD_MEMORY)
    assert Use().full() == ()


def test_as_dict_rounds_the_shares_it_computes() -> None:
    assert Use(processor=12.345, card=40.0, encoder=5.0, card_memory=66.66).as_dict() == {
        "processor": 12.3,
        "card": 40.0,
        "encoder": 5.0,
        "card_memory": 66.7,
    }
    assert Use().as_dict() == {
        "processor": None,
        "card": None,
        "encoder": None,
        "card_memory": None,
    }


def test_watch_keeps_the_peak_of_each_and_skips_unread_samples() -> None:
    shares = iter([None, 30.0, None, 70.0, 50.0])
    cards = iter([(None, None, None), (60.0, None, 10.0), (20.0, 5.0, None), (40.0, 1.0, 30.0)])
    watch = UseWatch(processor=lambda: next(shares), card=lambda: next(cards))
    watch.EVERY_SECONDS = 3600.0
    watch.start()
    watch._read()
    watch._read()
    watch._read()
    assert watch.stop() == Use(processor=70.0, card=60.0, encoder=5.0, card_memory=30.0)


def test_watch_samples_on_its_thread_until_stopped() -> None:
    reads: list[int] = []

    def card() -> tuple[float | None, float | None, float | None]:
        reads.append(1)
        return 95.0, None, None

    watch = UseWatch(processor=lambda: 10.0, card=card)
    watch.EVERY_SECONDS = 0.001
    watch.start()
    while len(reads) < 3:
        assert watch._thread is not None and watch._thread.is_alive()
    use = watch.stop()
    assert use.card == 95.0 and use.full() == (resources.CARD,)
    assert watch._thread is not None and not watch._thread.is_alive()


def test_stop_without_start_reads_once() -> None:
    watch = UseWatch(processor=lambda: 5.0, card=lambda: (None, None, None))
    assert watch.stop() == Use(processor=5.0)


def test_watch_defaults_to_the_device_processor() -> None:
    assert isinstance(UseWatch()._processor, resources._Processor)


class _Kernel:
    def __init__(self, samples: list[tuple[int, int, int] | None]) -> None:
        self._samples = iter(samples)

    def GetSystemTimes(self, idle: Any, kernel: Any, user: Any) -> int:
        sample = next(self._samples)
        if sample is None:
            return 0
        idle._obj.value, kernel._obj.value, user._obj.value = sample
        return 1


def _kernel(monkeypatch: pytest.MonkeyPatch, samples: list[tuple[int, int, int] | None]) -> None:
    windll = type("WinDll", (), {"kernel32": _Kernel(samples)})()
    monkeypatch.setattr(ctypes, "windll", windll, raising=False)


def test_processor_is_the_busy_share_between_two_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel(monkeypatch, [(100, 150, 50), None, (100, 150, 50), (130, 250, 50)])
    read = resources._Processor()
    assert read() is None  # no earlier call to measure from
    assert read() is None  # the system call failed
    assert read() is None  # no time passed
    assert read() == 70.0


class _Nvml:
    def __init__(self, init: int = 0, handle: int = 0, rates: int = 0, enc: int = 0) -> None:
        self.codes = {"init": init, "handle": handle, "rates": rates, "enc": enc}
        self.memory: tuple[int, int] | None = (1000, 250)
        self.shut = 0

    def nvmlInit_v2(self) -> int:
        return self.codes["init"]

    def nvmlShutdown(self) -> int:
        self.shut += 1
        return 0

    def nvmlDeviceGetHandleByIndex_v2(self, index: int, handle: Any) -> int:
        return self.codes["handle"]

    def nvmlDeviceGetUtilizationRates(self, handle: Any, rates: Any) -> int:
        rates._obj.gpu = 80
        return self.codes["rates"]

    def nvmlDeviceGetEncoderUtilization(self, handle: Any, enc: Any, period: Any) -> int:
        enc._obj.value = 12
        return self.codes["enc"]

    def nvmlDeviceGetMemoryInfo(self, handle: Any, memory: Any) -> int:
        if self.memory is None:
            return 1
        memory._obj.total, memory._obj.used = self.memory
        return 0


def _library(monkeypatch: pytest.MonkeyPatch, nvml: _Nvml | None) -> None:
    def load(name: str) -> _Nvml:
        assert name == "nvml.dll"
        if nvml is None:
            raise OSError(name)
        return nvml

    monkeypatch.setattr(ctypes, "CDLL", load)


def test_card_reads_engine_encoder_and_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    nvml = _Nvml()
    _library(monkeypatch, nvml)
    assert resources._card() == (80.0, 12.0, 25.0)
    assert nvml.shut == 1


def test_card_leaves_out_each_share_it_cannot_read(monkeypatch: pytest.MonkeyPatch) -> None:
    nvml = _Nvml(rates=1, enc=1)
    nvml.memory = (0, 0)
    _library(monkeypatch, nvml)
    assert resources._card() == (None, None, None)
    nvml.memory = None
    assert resources._card() == (None, None, None)
    assert nvml.shut == 2


def test_card_is_unread_without_the_library_or_a_device(monkeypatch: pytest.MonkeyPatch) -> None:
    _library(monkeypatch, None)
    assert resources._card() == (None, None, None)
    nvml = _Nvml(init=1)
    _library(monkeypatch, nvml)
    assert resources._card() == (None, None, None)
    assert nvml.shut == 0
    nvml = _Nvml(handle=1)
    _library(monkeypatch, nvml)
    assert resources._card() == (None, None, None)
    assert nvml.shut == 1
