# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from enum import StrEnum
from pathlib import Path

from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger

log = get_logger("sift.kernel.media")


class FFmpegError(Exception):
    pass


class Encoder(StrEnum):
    CPU = "libx264"
    NVENC = "h264_nvenc"
    QSV = "h264_qsv"
    VAAPI = "h264_vaapi"


ENCODER_PREFERENCE: tuple[Encoder, ...] = (Encoder.NVENC, Encoder.QSV, Encoder.VAAPI)


def choose_encoder(report: HardwareReport) -> Encoder:
    usable = set(report.transcode_encoders)
    for encoder in ENCODER_PREFERENCE:
        if encoder.value in usable:
            return encoder
    return Encoder.CPU


def decode_flags(report: HardwareReport) -> tuple[str, ...]:
    # quirk: ffmpeg's hwaccel auto silently does nothing for AV1
    return ("-hwaccel", "cuda") if report.cuda else ()


GIVE_UP_AFTER = 3


# quirk: A graphics card's video decoder refuses a frame with a very short side
CARD_SMALLEST_SIDE = 160


class Accelerator:
    def __init__(self, report: HardwareReport, *, patience: int = GIVE_UP_AFTER) -> None:
        self._encoder = choose_encoder(report)
        self._decode = decode_flags(report)
        self._patience = max(1, patience)
        self._failures = 0
        self._given_up = False

    @property
    def offers_hardware(self) -> bool:
        return not self._given_up and (self._encoder is not Encoder.CPU or bool(self._decode))

    @property
    def state(self) -> str:
        if self._given_up:
            return "latched_off"
        if self._encoder is Encoder.CPU and not self._decode:
            return "off"
        return "on"

    @property
    def encoder(self) -> Encoder:
        return Encoder.CPU if self._given_up else self._encoder

    @property
    def decode(self) -> tuple[str, ...]:
        return () if self._given_up else self._decode

    async def run[T](
        self,
        attempt: Callable[[Encoder, tuple[str, ...]], Awaitable[T]],
        *,
        frame: tuple[int | None, int | None] | None = None,
    ) -> T:
        refusal: Exception | None = None
        if self.offers_hardware and not _too_small_for_the_card(frame):
            try:
                result = await attempt(self.encoder, self.decode)
            except (FFmpegError, ValueError) as exc:
                refusal = exc
            else:
                self._failures = 0
                return result

        result = await attempt(Encoder.CPU, ())
        if refusal is not None:
            self._blame(refusal)
        return result

    def _blame(self, refusal: Exception) -> None:
        self._failures += 1
        log.warning(
            "media.accelerator_fell_back",
            encoder=self._encoder.value,
            hardware_decode=bool(self._decode),
            failures=self._failures,
            reason=str(refusal),
        )
        if self._failures < self._patience:
            return

        self._given_up = True
        log.warning(
            "media.accelerator_given_up",
            encoder=self._encoder.value,
            hardware_decode=bool(self._decode),
            failures=self._failures,
            detail=(
                "The graphics card refused this work several times in a row and the processor "
                "did it instead. Sift will stop asking the card until it is restarted."
            ),
        )


def _too_small_for_the_card(frame: tuple[int | None, int | None] | None) -> bool:
    if frame is None:
        return False
    return any(side is not None and 0 < side < CARD_SMALLEST_SIDE for side in frame)


def render_node() -> str | None:
    try:
        nodes = sorted(
            entry for entry in Path("/dev/dri").iterdir() if entry.name.startswith("renderD")
        )
    except OSError:
        return None
    return str(nodes[0]) if nodes else None
