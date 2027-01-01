# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Protocol

from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.log import get_logger
from sift.kernel.ml import accel, dml, tuned
from sift.kernel.ml.offers import Offer, offers
from sift.kernel.ml.runtime import AUTO, runs_on_words, settle
from sift.slices.performance.megabytes import megabytes_of

log = get_logger(__name__)

MODELS_ALL = "models_all"


_PROGRESS_TICK = 0.5


class Switches(Protocol):
    async def get_app(self, key: str) -> Any: ...
    async def app_is_stored(self, key: str) -> bool: ...
    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None: ...


Viewers = Callable[[str], Awaitable[Viewer | None]]


@dataclass(frozen=True, slots=True)
class Gpu:
    """The GPU support the press would take, where a card needs it."""

    kind: str
    card: str
    download_bytes: int
    pinned: bool


def gpu_wanted(
    settings: Settings, hardware: HardwareReport, *, capable: bool | None = None
) -> Gpu | None:
    if hardware.cuda:
        if accel.installed(settings) or (accel.already_capable() if capable is None else capable):
            return None
        return Gpu("nvidia", hardware.gpu_name or "NVIDIA GPU", accel.TOTAL_BYTES, pinned=True)
    if hardware.dml_device is not None and not dml.installed(settings):
        return Gpu("amd", hardware.dml_card or "AMD GPU", dml.ABOUT_BYTES, pinned=dml.pinned())
    return None


def nothing_installed(settings: Settings) -> bool:
    return not any(offer.any_installed(settings) for offer in offers())


def still_to_download(offer: Offer, settings: Settings) -> int:
    return sum(one.archive_bytes or one.size_bytes for one in offer.missing(settings))


def missing_bytes(settings: Settings, gpu: Gpu | None) -> int:
    models = sum(still_to_download(offer, settings) for offer in offers())
    return models + (gpu.download_bytes if gpu is not None and gpu.pinned else 0)


def _in_order() -> list[Offer]:
    return sorted(offers(), key=lambda offer: offer.download_bytes)


async def fetch_all(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
    switches: Switches,
    viewers: Viewers,
) -> None:
    viewer = await viewers(str(context.payload.get("by", "")))
    if viewer is None or not viewer.is_admin:
        log.info("performance.models.skipped", reason="no admin pressed it")
        return
    gpu = gpu_wanted(settings, hardware)
    total = max(missing_bytes(settings, gpu), 1)
    tally = _Tally(total)
    ticker = asyncio.create_task(tally.report(context))
    fetched: list[str] = []
    try:
        for offer in _in_order():
            missing = bool(offer.missing(settings))
            if not await _one_feature(offer, settings, switches, viewer, tally):
                return
            if missing:
                fetched.append(offer.feature)
        if gpu is not None:
            await _the_gpu(gpu, settings, hardware, tally, context)
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker
    await context.set_progress(1.0)
    log.info("performance.models.finished")
    from sift.slices.performance.benchmark import ask_for_tuning

    on_card = hardware.cuda or hardware.dml_device is not None
    if fetched and on_card and gpu_wanted(settings, hardware) is None:
        await ask_for_tuning(context.queue, fetched, requested_by=viewer.id)


class _Tally:
    def __init__(self, total: int) -> None:
        self.total = total
        self.done = 0
        self.now = 0
        self.what = ""
        self.stop = False

    def note(self, received: int, _total: int) -> bool:
        self.now = received
        return not self.stop

    def finished(self, size: int) -> None:
        self.done += size
        self.now = 0

    async def report(self, context: JobContext) -> None:
        while True:
            await asyncio.sleep(_PROGRESS_TICK)
            got = min(self.done + self.now, self.total)
            await context.set_progress(min(got / self.total, 1.0))
            await context.set_note(f"{self.what}: {megabytes_of(got, self.total)}")
            try:
                await context.raise_if_canceled()
            except BaseException:
                self.stop = True
                raise


async def _one_feature(
    offer: Offer, settings: Settings, switches: Switches, viewer: Viewer, tally: _Tally
) -> bool:
    missing = offer.missing(settings)
    if missing:
        chosen = {
            key: value
            for key, value in offer.chooses.items()
            if not await switches.app_is_stored(key)
        }
        if chosen:
            await switches.apply(viewer, chosen)
    tally.what = offer.feature
    store = offer.store(settings)
    for weight in missing:
        await store.fetch(weight, progress=tally.note)
        if not store.installed(weight):
            return False
        tally.finished(weight.archive_bytes or weight.size_bytes)
    if not await switches.get_app(offer.switch):
        await switches.apply(viewer, {offer.switch: True})
    log.info("performance.models.feature_ready", feature=offer.key)
    return True


async def _the_gpu(
    gpu: Gpu, settings: Settings, hardware: HardwareReport, tally: _Tally, context: JobContext
) -> None:
    if not gpu.pinned:
        await context.set_note(GPU_NOT_YET)
        log.info("performance.models.gpu_left_out", kind=gpu.kind)
        return
    tally.what = "GPU support"
    install = accel.install if gpu.kind == "nvidia" else dml.install
    if not await install(settings, progress=tally.note):
        return
    tally.finished(gpu.download_bytes)
    problem = (
        await accel.works(settings)
        if gpu.kind == "nvidia"
        else await dml.works(settings, hardware.dml_device)
    )
    if problem is not None:
        await context.set_note(f"{problem} Faces, Smart Search and Watermarks run on the CPU.")
        log.warning("performance.models.gpu_unusable", detail=problem)


GPU_NOT_YET = (
    "This version of Sift doesn't support your GPU, so Faces, Smart Search and"
    " Watermarks use the CPU."
)


def register_handlers(
    *, settings: Settings, hardware: HardwareReport, switches: Switches, viewers: Viewers
) -> None:
    register_handler(
        MODELS_ALL,
        lambda context: fetch_all(
            context, settings=settings, hardware=hardware, switches=switches, viewers=viewers
        ),
        name="Downloading the models",
        alone=True,
    )


def available_now(settings: Settings) -> tuple[str, ...]:
    from sift.kernel.ml.child import DEVICES

    known = DEVICES.known()
    if known is not None:
        return known
    found = ["CPUExecutionProvider"]
    if accel.installed(settings):
        found.insert(0, "CUDAExecutionProvider")
    if dml.installed(settings):
        found.insert(0, "DmlExecutionProvider")
    return tuple(found)


_TOGETHER = {"picture reader": "pictures", "recognizer": "faces"}


def runs_on(device: str, settings: Settings, hardware: HardwareReport, feature: str) -> str:
    from sift.kernel.ml.child import FELL_BACK

    if device == AUTO and feature in FELL_BACK:
        return "CPU"
    settled = settle(device, hardware, available_now(settings))
    words = runs_on_words(settled, hardware)
    if settled == "cpu":
        return words
    offer = next((one for one in offers() if one.feature == feature), None)
    measured = offer.weights if offer else ()
    if device == AUTO and tuned.automatic(measured, settled, hardware) == "cpu":
        return "CPU"
    grouped = [one for one in measured if one.role in _TOGETHER]
    if not grouped:
        return words
    rows = tuned.chosen(grouped[0], settled, hardware).rows
    if rows < 2:
        return f"{words}, one {_TOGETHER[grouped[0].role][:-1]} at a time"
    return f"{words}, {rows} {_TOGETHER[grouped[0].role]} together"
