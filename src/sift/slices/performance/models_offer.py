# SPDX-License-Identifier: AGPL-3.0-or-later
"""One press that downloads every model, and the GPU support where a card Sift can drive is here.

Suggested once, on a new install, to the admin: the face, Smart Search and watermark models,
each said with what it is for, and GPU support when the startup probe found a card that needs
it. Every file is checked as each feature's own download checks it (`WeightStore.fetch`, the
pinned digests of `accel`). It is a job, so it survives a reload and a restart, and a press after
a failure fetches only what is still missing: a resumed file costs only its rest.

Each feature is turned on once its files are in, by the admin who pressed, as if they had
pressed its switch: a switch queues no pass over files already in the library, so nothing here
does either.
"""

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
    """The settings the press reads and writes, as the admin who pressed."""

    async def get_app(self, key: str) -> Any: ...
    async def app_is_stored(self, key: str) -> bool: ...
    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None: ...


#: Who pressed, read again inside the job: the press acts as them.
Viewers = Callable[[str], Awaitable[Viewer | None]]


@dataclass(frozen=True, slots=True)
class Gpu:
    """The GPU support the press would take, where a card needs it."""

    kind: str
    """`nvidia` or `amd`, the device it serves."""
    card: str
    download_bytes: int
    pinned: bool
    """Whether this version of Sift knows exactly what it would fetch; False means it is left out
    and said so, never fetched unchecked."""


def gpu_wanted(
    settings: Settings, hardware: HardwareReport, *, capable: bool | None = None
) -> Gpu | None:
    """The GPU support this machine would use and does not have yet, or None.

    Only a card the probe found: a chip built into the processor is never a reason to download
    anything. Asking whether the runtime Sift carries already drives an NVIDIA card costs a model
    process, so it is asked only where there is such a card, and waited for only by the download
    itself: a screen hands in the answer it knows (`capable`)."""
    if hardware.cuda:
        if accel.installed(settings) or (accel.already_capable() if capable is None else capable):
            return None
        return Gpu("nvidia", hardware.gpu_name or "NVIDIA GPU", accel.TOTAL_BYTES, pinned=True)
    if hardware.dml_device is not None and not dml.installed(settings):
        return Gpu("amd", hardware.dml_card or "AMD GPU", dml.ABOUT_BYTES, pinned=dml.pinned())
    return None


def nothing_installed(settings: Settings) -> bool:
    """Whether no feature has a model here yet: the install the suggestion is for."""
    return not any(offer.any_installed(settings) for offer in offers())


def still_to_download(offer: Offer, settings: Settings) -> int:
    """What one feature's part still downloads: its files not yet here, as they travel."""
    return sum(one.archive_bytes or one.size_bytes for one in offer.missing(settings))


def missing_bytes(settings: Settings, gpu: Gpu | None) -> int:
    """What the press would still download: each feature's `still_to_download` and the GPU's."""
    models = sum(still_to_download(offer, settings) for offer in offers())
    return models + (gpu.download_bytes if gpu is not None and gpu.pinned else 0)


def _in_order() -> list[Offer]:
    """Smallest first, so the first feature is on as soon as it can be."""
    return sorted(offers(), key=lambda offer: offer.download_bytes)


async def fetch_all(
    context: JobContext,
    *,
    settings: Settings,
    hardware: HardwareReport,
    switches: Switches,
    viewers: Viewers,
) -> None:
    """Each feature's missing files, then its switch on; then the GPU support, proved."""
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
    # The new models timed on the GPU, in a short run of their own.
    from sift.slices.performance.benchmark import ask_for_tuning

    on_card = hardware.cuda or hardware.dml_device is not None
    if fetched and on_card and gpu_wanted(settings, hardware) is None:
        await ask_for_tuning(context.queue, fetched, requested_by=viewer.id)


class _Tally:
    """Bytes in across every piece, read by a ticker: a transfer's callback cannot wait."""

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
                # A flag, not a teardown: a partial file stays whole for the next press.
                self.stop = True
                raise


async def _one_feature(
    offer: Offer, settings: Settings, switches: Switches, viewer: Viewer, tally: _Tally
) -> bool:
    """One feature's files, then its switch; False when the press was stopped."""
    missing = offer.missing(settings)
    if missing:
        # The set fetched is the set used: chosen only where nobody chose already.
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
    """The GPU support, then the proof that it runs a model; a GPU that fails leaves the CPU."""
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


#: Said where an AMD GPU is here and this version cannot fetch its support yet.
GPU_NOT_YET = (
    "The models are downloaded. This version of Sift doesn't have GPU support for your GPU, so "
    "Faces, Smart Search and Watermarks run on the CPU."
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
    """What the runtime offers, without starting a process: the kept answer where a model process
    has given one, else what the installed builds say they carry."""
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


#: The models a feature reads several of together on a card (`ml.gather`), and what it reads.
_TOGETHER = {"picture reader": "pictures", "recognizer": "faces"}


def runs_on(device: str, settings: Settings, hardware: HardwareReport, feature: str) -> str:
    """What a feature's device setting settles on here, in a screen's words, with how many
    pictures it reads together there: `GPU: <card>, 8 pictures together`."""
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
