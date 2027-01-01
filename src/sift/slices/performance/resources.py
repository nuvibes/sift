# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ctypes
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

FULL = 90.0

PROCESSOR = "the CPU"
CARD = "the GPU"
CARD_ENCODER = "the GPU's encoder"
CARD_MEMORY = "the GPU's memory"


@dataclass(frozen=True)
class Use:
    processor: float | None = None
    card: float | None = None
    encoder: float | None = None
    card_memory: float | None = None

    def full(self) -> tuple[str, ...]:
        named = (
            (PROCESSOR, self.processor),
            (CARD, self.card),
            (CARD_ENCODER, self.encoder),
            (CARD_MEMORY, self.card_memory),
        )
        return tuple(name for name, share in named if share is not None and share >= FULL)

    def as_dict(self) -> dict[str, float | None]:
        return {
            "processor": None if self.processor is None else round(self.processor, 1),
            "card": self.card,
            "encoder": self.encoder,
            "card_memory": None if self.card_memory is None else round(self.card_memory, 1),
        }


Reading = Callable[[], Use]


class _Processor:
    def __init__(self) -> None:
        self._last: tuple[int, int] | None = None

    def __call__(self) -> float | None:
        if sys.platform != "win32":  # pragma: no cover
            return None
        idle, kernel, user = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        total = kernel.value + user.value
        busy = total - idle.value
        last, self._last = self._last, (busy, total)
        if last is None or total <= last[1]:
            return None
        return 100.0 * (busy - last[0]) / (total - last[1])


def _card() -> tuple[float | None, float | None, float | None]:
    if sys.platform != "win32":  # pragma: no cover
        return None, None, None
    try:
        nvml: Any = ctypes.CDLL("nvml.dll")
    except OSError:
        return None, None, None

    class Rates(ctypes.Structure):
        _fields_ = (("gpu", ctypes.c_uint), ("memory", ctypes.c_uint))

    class Memory(ctypes.Structure):
        _fields_ = (
            ("total", ctypes.c_ulonglong),
            ("free", ctypes.c_ulonglong),
            ("used", ctypes.c_ulonglong),
        )

    if nvml.nvmlInit_v2() != 0:
        return None, None, None
    try:
        handle = ctypes.c_void_p()
        if nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0:
            return None, None, None
        rates, memory = Rates(), Memory()
        encoder, period = ctypes.c_uint(), ctypes.c_uint()
        gpu = (
            float(rates.gpu)
            if nvml.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(rates)) == 0
            else None
        )
        enc = (
            float(encoder.value)
            if nvml.nvmlDeviceGetEncoderUtilization(
                handle, ctypes.byref(encoder), ctypes.byref(period)
            )
            == 0
            else None
        )
        used = (
            100.0 * memory.used / memory.total
            if nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)) == 0 and memory.total
            else None
        )
        return gpu, enc, used
    finally:
        nvml.nvmlShutdown()


def _peak(a: float | None, b: float | None) -> float | None:
    if a is None:
        return b
    return a if b is None else max(a, b)


class UseWatch:
    EVERY_SECONDS = 0.5

    def __init__(
        self,
        processor: Callable[[], float | None] | None = None,
        card: Callable[[], tuple[float | None, float | None, float | None]] = _card,
    ) -> None:
        self._processor = processor or _Processor()
        self._card = card
        self._done = threading.Event()
        self._thread: threading.Thread | None = None
        self._use = Use()

    def start(self) -> None:
        self._processor()
        self._thread = threading.Thread(target=self._sample, name="benchmark-use", daemon=True)
        self._thread.start()

    def _sample(self) -> None:
        while not self._done.wait(self.EVERY_SECONDS):
            self._read()

    def _read(self) -> None:
        gpu, encoder, memory = self._card()
        use = self._use
        self._use = Use(
            processor=_peak(use.processor, self._processor()),
            card=_peak(use.card, gpu),
            encoder=_peak(use.encoder, encoder),
            card_memory=_peak(use.card_memory, memory),
        )

    def stop(self) -> Use:
        self._done.set()
        if self._thread is not None:
            self._thread.join()
        self._read()
        return self._use
