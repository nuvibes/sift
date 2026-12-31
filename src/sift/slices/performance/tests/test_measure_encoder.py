# SPDX-License-Identifier: AGPL-3.0-or-later
"""The GPU's previews, measured with the preview's own command: where it is not measured, the
ladder and its stops, a width whose encodes fail, and the previews it advises."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import media, sampling
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.media import Encoder
from sift.slices.performance import measure_encoder as me
from sift.slices.performance.measure_models import NO_SOURCE
from sift.slices.performance.models import card_view


def a_machine(*, card: bool = True) -> HardwareReport:
    return HardwareReport(
        cpu_count=8,
        total_ram_bytes=None,
        worker_concurrency=4,
        cuda=card,
        rocm=False,
        transcode_encoders=("h264_nvenc",) if card else (),
        warnings=(),
    )


def a_settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


def a_command(
    source: Path,
    destination: Path,
    *,
    pieces: Sequence[sampling.Piece],
    encoder: Encoder,
    device: str | None = None,
    decode: Sequence[str] = (),
    settings: Settings,
) -> list[str]:
    return [
        settings.ffmpeg_path,
        *decode,
        "-i",
        str(source),
        "-c:v",
        encoder.value,
        str(destination),
    ]


class Quiet:
    def start(self) -> None:
        pass

    def stop(self) -> int | None:
        return 7_000_000


async def _measure(tmp_path: Path, *, cap: int = 4, **given: Any) -> me.CardCurve:
    """A ladder whose previews a second grow with the width up to `cap`, then stay there. A
    preview cut from part of its pieces costs that part of a whole one's time."""
    clock = [0.0]
    whole = len(me.preview_pieces())
    cut: list[int] = given.get("cut", [])

    async def encode(_preview: Any, *, index: int, **kwargs: Any) -> bool:
        part = (kwargs.get("pieces") or whole) / whole
        cut.append(kwargs.get("pieces") or whole)
        # Width n takes n / min(n, cap) seconds in all: one second, then 1 / cap per preview.
        clock[0] += part * (1.0 if index == 0 else (0.0 if index < cap else 1 / cap))
        return index not in given.get("failing", ())

    async def wait(seconds: float) -> None:
        clock[0] += seconds

    return await me.measure_card(
        source=tmp_path / "clip.mp4",
        workspace=tmp_path,
        settings=a_settings(tmp_path),
        hardware=given.get("hardware", a_machine()),
        preview=a_command,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
        busy=given.get("busy", lambda: False),
        watch=Quiet,
        encode=encode,
        clock=lambda: clock[0],
        sleep=wait,
        fell_behind=given.get("fell_behind", lambda: 0),
        deadline=given.get("deadline"),
        videos=given.get("videos", (me.Video(tmp_path / "v.mp4", 30_000),)),
    )


async def test_no_gpu_encoder_is_not_measured_and_says_why(tmp_path: Path) -> None:
    curve = await me.measure_card(
        source=tmp_path,
        workspace=tmp_path,
        settings=a_settings(tmp_path),
        hardware=a_machine(card=False),
        preview=a_command,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
    )
    assert curve.failed == me.NO_CARD and curve.encoder == "libx264"
    assert curve.said() == [f"Previews on the GPU weren't measured: {me.NO_CARD}."]
    assert me.recommend_previews(curve, tasks=8, current={}, key="k", label="l") is None


async def test_no_clip_is_not_measured(tmp_path: Path) -> None:
    curve = await me.measure_card(
        source=None,
        workspace=tmp_path,
        settings=a_settings(tmp_path),
        hardware=a_machine(),
        preview=a_command,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
    )
    assert curve.failed == NO_SOURCE and curve.decodes_on_card


async def test_the_widths_are_read_in_turns_and_the_smallest_at_the_top_is_chosen(
    tmp_path: Path,
) -> None:
    curve = await _measure(tmp_path, cap=4)
    assert [level.at_once for level in curve.levels] == list(me.CARD_LEVELS)
    assert [round(level.throughput, 2) for level in curve.levels] == [1, 2, 3, 4, 4, 4]
    assert curve.chosen == 4 and curve.sure and curve.best is not None
    assert curve.best.at_once == 4
    assert curve.levels[0].card_memory_bytes == 7_000_000
    assert curve.said() == []


async def test_a_width_whose_encodes_fail_is_not_counted_and_nothing_wider_is_tried(
    tmp_path: Path,
) -> None:
    curve = await _measure(tmp_path, cap=16, failing=frozenset({5}))
    assert [level.at_once for level in curve.levels] == [1, 2, 3, 4, 6]
    six = curve.levels[-1]
    assert six.finished == 5 and not six.counted
    assert curve.best is not None and curve.best.at_once == 4
    assert curve.said() == [
        "1 of 6 previews failed when the GPU generated them at the same time, so Sift didn't test "
        "a higher number."
    ]
    found = me.recommend_previews(curve, tasks=12, current={"k": 8}, key="k", label="Previews")
    assert found is not None and (found.current, found.suggested) == (8, 4)
    assert "higher numbers failed or slowed Sift down" in found.reason


async def test_a_width_read_while_other_programs_were_busy_is_taken_again(
    tmp_path: Path,
) -> None:
    answers = iter([False, True] + [False] * 200)
    curve = await _measure(tmp_path, cap=1, busy=lambda: next(answers))
    busy = [level.busy for level in curve.levels]
    assert busy[0] and not any(busy[1:]) and len(busy) >= 2
    assert curve.chosen == 1
    assert curve.said() == [
        "The GPU at 1 at the same time was measured while other programs were busy."
    ]


async def test_previews_are_advised_from_the_gpu_and_never_above_the_tasks(tmp_path: Path) -> None:
    curve = await _measure(tmp_path, cap=16)
    found = me.recommend_previews(curve, tasks=5, current={}, key="k", label="Previews")
    assert found is not None and (found.current, found.suggested) == (0, 5)
    assert "(h264_nvenc, decoding on the GPU): 8 at the same time" in found.reason
    assert "Sift didn't test a higher number" in found.reason
    assert "than the number of tasks, which is 5" in found.reason
    assert "Sift tested each number" in found.reason
    flat = await _measure(tmp_path, cap=2)
    advised = me.recommend_previews(flat, tasks=8, current={}, key="k", label="Previews")
    assert advised is not None and advised.suggested == 2
    assert "was less than 5% faster" in advised.reason
    assert me.recommend_previews(None, tasks=8, current={}, key="k", label="l") is None


async def test_a_card_that_cannot_tell_keeps_the_careful_number_and_says_so(
    tmp_path: Path,
) -> None:
    curve = await _measure(tmp_path, cap=4, busy=lambda: True)
    assert (curve.chosen, curve.sure, curve.why) == (me.CAREFUL_PREVIEWS, False, "busy")
    assert me.recommend_previews(curve, tasks=8, current={}, key="k", label="l") is None


async def test_the_processor_compared_on_the_same_command_drops_the_gpus_decoder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[list[str]] = []

    async def run(argv: list[str], **_kwargs: Any) -> bytes:
        ran.append(argv)
        if "-hwaccel" in argv and len(ran) > 1:
            raise media.FFmpegError("no session")
        return b""

    monkeypatch.setattr(media, "run", run)
    settings = a_settings(tmp_path)
    source = await me.build_source(tmp_path, settings)
    assert source.name == "self-test-1080p.mp4" and "testsrc2=size=1920x1080" in " ".join(ran[0])
    done = await me._encode(
        a_command, source, tmp_path, 3, encoder=Encoder.CPU, decode=(), settings=settings
    )
    assert done and "-hwaccel" not in ran[-1] and ran[-1][-1].endswith("card-3.mp4")
    failed = await me._encode(
        a_command,
        source,
        tmp_path,
        0,
        encoder=Encoder.NVENC,
        decode=("-hwaccel", "cuda"),
        settings=settings,
    )
    assert not failed
    curve = await me.measure_card(
        source=source,
        workspace=tmp_path,
        settings=settings,
        hardware=a_machine(),
        preview=a_command,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
        encoder=Encoder.CPU,
        levels=(1,),
        repeats=1,
        busy=lambda: False,
        watch=Quiet,
    )
    assert curve.encoder == "libx264" and not curve.decodes_on_card and curve.levels[0].counted


def test_the_wire_carries_the_gpus_ladder() -> None:
    curve = me.CardCurve(
        encoder="h264_nvenc",
        decodes_on_card=True,
        levels=(
            me.CardLevel(at_once=1, seconds=2.0, finished=1, card_memory_bytes=1_128_000_000),
            me.CardLevel(at_once=2, seconds=0.0, finished=1, worst_lag_seconds=1.0),
        ),
    )
    view = card_view(curve)
    assert view is not None and view.best_at_once == 1
    assert view.levels[0].card_megabytes == 1128 and view.levels[0].per_second == 0.5
    assert view.levels[1].per_second == 0.0 and not view.levels[1].responsive
    assert card_view(None) is None


async def test_a_width_where_the_server_fell_behind_is_not_counted(tmp_path: Path) -> None:
    calls = [0]

    def stalls() -> int:
        # Asked before and after each reading: it rises by two during the first at 2.
        calls[0] += 1
        return 0 if calls[0] <= 3 else 2

    curve = await _measure(tmp_path, fell_behind=stalls)
    assert [(one.at_once, one.fell_behind, one.counted) for one in curve.levels] == [
        (1, 0, True),
        (2, 2, False),
    ]


async def test_previews_are_counted_in_pieces_so_a_slow_card_reads_in_the_same_seconds(
    tmp_path: Path,
) -> None:
    """Each batch is cut to about `CARD_UNIT_SECONDS`, and counted in whole previews' worth, so
    the answer is the one whole previews give."""
    cut: list[int] = []
    curve = await _measure(tmp_path, cap=4, cut=cut)
    assert [round(level.throughput, 2) for level in curve.levels] == [1, 2, 3, 4, 4, 4]
    whole = len(me.preview_pieces())
    assert cut[0] == me.CARD_FIRST_PIECES and all(
        me.CARD_FEWEST_PIECES <= one <= whole for one in cut
    )
    assert any(one < whole for one in cut), "the batches were cut to the unit's seconds"


def test_a_preview_cut_from_part_of_its_pieces_takes_them_across_the_clip() -> None:
    whole = me.preview_pieces()
    assert me.spread_pieces(0) == whole and me.spread_pieces(len(whole) + 3) == whole
    two = me.spread_pieces(2)
    assert two == (whole[0], whole[len(whole) // 2])
    assert len({piece.start_ms for piece in me.spread_pieces(4)}) == 4


def test_a_batch_is_sized_from_its_width_s_last_batch_or_a_narrower_one_s() -> None:
    async def never(**_kwargs: Any) -> bool:
        return True

    run = me._CardRun(never, lambda: 0.0, lambda: 0.0, lambda: 0, Quiet, lambda: 0.0)
    whole = len(me.preview_pieces())
    assert run.pieces_for(1) == me.CARD_FIRST_PIECES
    run.piece_seconds[1] = 0.25
    assert run.pieces_for(1) == 8 if whole >= 8 else whole
    # Twice the width on a card shared evenly: half the pieces each.
    assert run.pieces_for(2) == max(me.CARD_FEWEST_PIECES, 4)
    run.piece_seconds[2] = 10.0
    assert run.pieces_for(2) == me.CARD_FEWEST_PIECES, "never fewer than the fewest"


@pytest.mark.parametrize("at_once", [1, 2, 3, 4, 6, 8])
async def test_every_pass_at_every_width_builds_the_same_videos(
    tmp_path: Path, at_once: int
) -> None:
    """The cause of the card's wide spreads: a reading drew whichever videos came next, so a narrow
    width read a different few each time. Now a pass builds every video the same number of times,
    from the first, at every width."""
    built: list[Path] = []

    async def encode(**kwargs: Any) -> bool:
        built.append(kwargs["source"])
        return True

    videos = tuple(me.Video(tmp_path / f"{n}.mkv", 30_000) for n in range(8))
    run = me._CardRun(encode, lambda: 0.0, lambda: 0.0, lambda: 0, Quiet, lambda: 0.0, videos)
    for left_at in (0, 5):
        # Where a pass cut short by a failure left the turn: the next still starts from the first.
        built.clear()
        run.turn = left_at
        await run.work(at_once)
        counts = {video.path: built.count(video.path) for video in videos}
        assert len(set(counts.values())) == 1 and built[0] == videos[0].path
        assert len(built) == math.lcm(8, at_once)


async def test_the_previews_are_built_from_the_library_s_videos_in_turn(tmp_path: Path) -> None:
    """Each preview from a library video, cut by its own length; every video used."""
    used: list[tuple[Path, int]] = []
    clock = [0.0]

    async def encode(_preview: Any, *, index: int, **kwargs: Any) -> bool:
        used.append((kwargs["source"], kwargs["duration_ms"]))
        clock[0] += 0.5
        return True

    videos = tuple(me.Video(tmp_path / f"{n}.mkv", 10_000 * (n + 1)) for n in range(3))
    curve = await me.measure_card(
        source=None,
        workspace=tmp_path,
        settings=a_settings(tmp_path),
        hardware=a_machine(),
        preview=a_command,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
        watch=Quiet,
        encode=encode,
        clock=lambda: clock[0],
        busy=lambda: False,
        videos=videos,
    )
    assert curve.from_library and curve.said() == []
    assert {path for path, _ in used} == {video.path for video in videos}
    assert all(dict((v.path, v.duration_ms) for v in videos)[path] == ms for path, ms in used)


async def test_no_library_video_falls_back_to_the_made_clip_and_says_so(tmp_path: Path) -> None:
    curve = await _measure(tmp_path, videos=())
    assert not curve.from_library
    assert curve.said()[0] == f"On the GPU, {me.NO_LIBRARY_VIDEOS}."


async def test_the_library_s_videos_are_chosen_local_first_in_its_mix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.performance.selftest_reads import Seen

    def seen(name: str, size: int, folder: str) -> Seen:
        return Seen(Path(folder) / name, size, Path(name).suffix, folder)

    listed = [seen(f"{n}.mp4", 50_000_000, "D/a") for n in range(6)]
    listed += [seen(f"{n}.mkv", 900_000_000, "D/b") for n in range(3)]
    listed += [seen(f"{n}.mov", 10_000_000, "nas") for n in range(9)]
    listed += [seen("x.jpg", 1000, "D/a"), seen("broken.mp4", 40_000_000, "D/c")]

    async def read(path: Path, _settings: Settings) -> me.Video | None:
        return None if path.name == "broken.mp4" else me.Video(path, 60_000)

    monkeypatch.setattr(me, "_read_video", read)
    found = await me.library_videos(
        [Path("D"), Path("nas")],
        a_settings(tmp_path),
        wanted=4,
        walk=lambda _roots: (listed, len(listed)),
        remote=lambda path: path.parts[0] == "nas",
    )
    suffixes = [video.path.suffix for video in found]
    assert len(found) == 4 and ".mov" not in suffixes and "broken.mp4" not in str(found)
    assert {".mp4", ".mkv"} <= set(suffixes)
    assert await me.library_videos([], a_settings(tmp_path)) == ()
