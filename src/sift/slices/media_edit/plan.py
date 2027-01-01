# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.sizes import size_said
from sift.slices.media_edit import tuning
from sift.slices.media_edit.tuning import Rung


@dataclass(frozen=True, slots=True)
class SourceFacts:
    width: int | None
    height: int | None
    duration_ms: int | None
    fps: float | None
    size_bytes: int | None
    vcodec: str | None
    acodec: str | None
    container: str | None
    hdr: bool = False

    @property
    def duration_seconds(self) -> float | None:
        if self.duration_ms is None or self.duration_ms <= 0:
            return None
        return self.duration_ms / 1000.0

    @property
    def has_audio(self) -> bool:
        return bool(self.acodec)

    @property
    def measurable(self) -> bool:
        return (
            self.duration_seconds is not None
            and self.width is not None
            and self.width > 0
            and self.height is not None
            and self.height > 0
        )


def floor_height(source: SourceFacts) -> int:
    if source.height is None or source.height <= 0:
        return tuning.MINIMUM_HEIGHT
    return min(tuning.MINIMUM_HEIGHT, source.height)


def output_height(rung: Rung, source: SourceFacts) -> int:
    source_height = source.height if source.height and source.height > 0 else 0
    if rung.height is None:
        return source_height
    if source_height <= 0:
        return rung.height
    return min(rung.height, source_height)


def output_width(rung: Rung, source: SourceFacts) -> int:
    # quirk: A video encoder refuses an odd width or height
    if not source.width or not source.height or source.height <= 0:
        return 0
    scaled = round(source.width * output_height(rung, source) / source.height)
    return max(2, scaled - (scaled % 2))


def output_fps(rung: Rung, source: SourceFacts) -> float:
    source_fps = source.fps if source.fps and source.fps > 0 else 30.0
    if rung.fps is None:
        return source_fps
    return min(rung.fps, source_fps)


def allowed_rungs(source: SourceFacts) -> tuple[Rung, ...]:
    limit = floor_height(source)
    return tuple(rung for rung in tuning.RUNGS if output_height(rung, source) >= limit)


def predicted_bytes(rung: Rung, source: SourceFacts) -> int | None:
    seconds = source.duration_seconds
    if not source.measurable or seconds is None:
        return None
    pixels = output_width(rung, source) * output_height(rung, source)
    video_bits = rung.bits_per_pixel * pixels * output_fps(rung, source)
    audio_bits = tuning.ASSUMED_AUDIO_BITS_PER_SECOND if source.has_audio else 0
    total_bits = (video_bits + audio_bits) * seconds * (1 + tuning.CONTAINER_OVERHEAD)
    return int(total_bits / 8)


def estimate_unsure(source: SourceFacts) -> bool:
    seconds = source.duration_seconds
    if seconds is None or not source.measurable or not source.size_bytes:
        return False
    pixels = (source.width or 0) * (source.height or 0) * output_fps(tuning.RUNGS[0], source)
    return source.size_bytes * 8 / seconds > tuning.HIGHEST_BITS_PER_PIXEL * pixels


def whole_over_sample(source: SourceFacts) -> float | None:
    seconds = source.duration_seconds
    if seconds is None:
        return None
    return seconds / min(tuning.SAMPLE_SECONDS, seconds * (1 - tuning.SAMPLE_AT_FRACTION))


def sound_bytes(source: SourceFacts) -> int:
    seconds = source.duration_seconds
    if seconds is None or not source.has_audio:
        return 0
    return int(tuning.ASSUMED_AUDIO_BITS_PER_SECOND * seconds / 8)


def smallest_reachable_bytes(source: SourceFacts) -> int | None:
    rungs = allowed_rungs(source)
    if not rungs:
        return None
    return predicted_bytes(rungs[-1], source)


def best_rung_under(target_bytes: int, source: SourceFacts) -> int | None:
    rungs = allowed_rungs(source)
    for index, rung in enumerate(rungs):
        predicted = predicted_bytes(rung, source)
        if predicted is not None and predicted <= target_bytes:
            return index
    return None


@dataclass(frozen=True, slots=True)
class Verdict:
    reachable: bool
    predicted_bytes: int | None = None
    smallest_reachable_bytes: int | None = None
    reason: str | None = None
    copy_only: bool = False
    estimate_unsure: bool = False


def _describe(source: SourceFacts) -> str:
    seconds = int(source.duration_seconds or 0)
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    if hours:
        length = f"{hours}h {minutes}m"
    elif minutes:
        length = f"{minutes}m"
    else:
        length = f"{seconds}s"
    return f"{length} of {source.width}x{source.height} video"


def judge(
    source: SourceFacts,
    *,
    target_bytes: int | None,
    compatibility: bool,
    name: str = "The file",
) -> Verdict:
    needs_encode = compatibility and not _already_compatible(source)
    if target_bytes is None:
        if not needs_encode:
            return Verdict(reachable=True, copy_only=True, predicted_bytes=source.size_bytes)
        return Verdict(reachable=True, predicted_bytes=source.size_bytes)

    if source.size_bytes is not None and source.size_bytes <= target_bytes and not needs_encode:
        return Verdict(reachable=True, copy_only=True, predicted_bytes=source.size_bytes)

    if not source.measurable:
        return Verdict(reachable=True)

    index = best_rung_under(target_bytes, source)
    if index is not None:
        rungs = allowed_rungs(source)
        return Verdict(
            reachable=True,
            predicted_bytes=predicted_bytes(rungs[index], source),
            estimate_unsure=estimate_unsure(source),
        )

    smallest = smallest_reachable_bytes(source)
    return Verdict(
        reachable=False,
        smallest_reachable_bytes=smallest,
        reason=_unreachable_reason(source, name, target_bytes=target_bytes, smallest=smallest),
    )


def _unreachable_reason(
    source: SourceFacts, name: str, *, target_bytes: int, smallest: int | None
) -> str:
    described = _describe(source)
    wanted = size_said(target_bytes)
    if smallest is None:  # pragma: no cover
        return f"{name} is {described}, which Sift can't compress to {wanted}."
    return (
        f"{name} is {described}. The smallest copy Sift can create is about "
        f"{size_said(smallest)}, because {wanted} needs a resolution below "
        f"{tuning.MINIMUM_HEIGHT}p."
    )


def _already_compatible(source: SourceFacts) -> bool:
    return (
        source.container == tuning.COMPATIBLE_CONTAINER
        and source.vcodec == tuning.COMPATIBLE_VCODEC
        and (not source.has_audio or source.acodec in tuning.COMPATIBLE_ACODECS)
    )


def needs_audio_conversion(source: SourceFacts) -> bool:
    return source.has_audio and source.acodec not in tuning.COMPATIBLE_ACODECS


def rewrap_is_enough(source: SourceFacts, *, target_bytes: int | None) -> bool:
    if source.vcodec != tuning.COMPATIBLE_VCODEC or needs_audio_conversion(source):
        return False
    if target_bytes is None:
        return True
    return source.size_bytes is not None and source.size_bytes <= target_bytes


@dataclass(frozen=True, slots=True)
class Attempt:
    index: int
    size_bytes: int


def next_attempt(
    attempts: tuple[Attempt, ...],
    *,
    target_bytes: int,
    source: SourceFacts,
) -> int | None:
    rungs = allowed_rungs(source)
    if not rungs:
        return None
    if len(attempts) >= tuning.MAX_ATTEMPTS:
        return None

    if not attempts:
        picked = best_rung_under(target_bytes, source)
        return len(rungs) - 1 if picked is None else picked

    fitting = [each.index for each in attempts if each.size_bytes <= target_bytes]
    over = [each.index for each in attempts if each.size_bytes > target_bytes]
    tried = {each.index for each in attempts}

    upper = min(fitting) if fitting else len(rungs)
    lower = max(over) + 1 if over else 0

    candidate = (lower + upper - 1) // 2 if lower < upper else None
    if candidate is not None and not fitting and len(attempts) == tuning.MAX_ATTEMPTS - 1:
        candidate = len(rungs) - 1
    if candidate is None or candidate in tried or not 0 <= candidate < len(rungs):
        return None
    return candidate


def best_result(attempts: tuple[Attempt, ...], *, target_bytes: int) -> Attempt | None:
    fitting = [each for each in attempts if each.size_bytes <= target_bytes]
    if not fitting:
        return None
    return min(fitting, key=lambda each: each.index)
