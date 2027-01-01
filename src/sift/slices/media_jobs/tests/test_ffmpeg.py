# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.kernel import media, media_share
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.sampling import Piece
from sift.kernel.subprocess import Priority
from sift.slices.media_jobs import ffmpeg, tuning
from sift.slices.media_jobs.tests.support import one_frame_args

pytestmark = pytest.mark.unit

SOURCE = Path("/library/holiday.mp4")
DESTINATION = Path("/cache/ab/cd/01HX/thumb.jpg")
FRAMES = Path("/work/frame-%04d.jpg")

SOURCE_PROBED = str(SOURCE.resolve())
SOURCE_ARG = str(SOURCE)
FRAMES_ARG = str(FRAMES)


WORKERS = 2


def _share_for(workers: int) -> str:
    was = media_share._jobs_at_once
    media_share._jobs_at_once = None
    try:
        return str(media.background_threads(Settings(worker_concurrency=workers)))
    finally:
        media_share._jobs_at_once = was


SHARE = _share_for(WORKERS)


@pytest.fixture(autouse=True)
def _the_pool_has_not_spoken(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media_share, "_jobs_at_once", WORKERS)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", worker_concurrency=WORKERS
    )


def report(*encoders: str) -> HardwareReport:
    return HardwareReport(
        cpu_count=4,
        total_ram_bytes=8 * 1024**3,
        worker_concurrency=3,
        cuda=bool(encoders),
        rocm=False,
        transcode_encoders=encoders,
        warnings=(),
    )


def test_a_machine_with_no_hardware_encoder_uses_the_cpu() -> None:
    assert ffmpeg.choose_encoder(report()) is ffmpeg.Encoder.CPU


def test_the_report_decides_and_nothing_else_does() -> None:
    assert ffmpeg.choose_encoder(report("h264_nvenc")) is ffmpeg.Encoder.NVENC
    assert ffmpeg.choose_encoder(report("h264_vaapi")) is ffmpeg.Encoder.VAAPI
    assert ffmpeg.choose_encoder(report("h264_qsv")) is ffmpeg.Encoder.QSV


def test_the_preference_order_holds_when_several_are_usable() -> None:
    assert (
        ffmpeg.choose_encoder(report("h264_vaapi", "h264_qsv", "h264_nvenc"))
        is ffmpeg.Encoder.NVENC
    )
    assert ffmpeg.choose_encoder(report("h264_vaapi", "h264_qsv")) is ffmpeg.Encoder.QSV


def test_an_encoder_sift_does_not_build_previews_with_is_not_chosen() -> None:
    assert ffmpeg.choose_encoder(report("hevc_nvenc", "av1_vaapi")) is ffmpeg.Encoder.CPU


def test_the_probe_command(settings: Settings) -> None:
    assert ffmpeg.probe_args(SOURCE, settings=settings) == [
        settings.ffprobe_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        SOURCE_PROBED,
    ]


def test_the_probe_never_counts_frames(settings: Settings) -> None:
    assert "-count_frames" not in ffmpeg.probe_args(SOURCE, settings=settings)


def test_a_still_is_asked_for_its_first_frame_and_a_video_is_not(settings: Settings) -> None:
    still = ffmpeg.probe_args(SOURCE, settings=settings, still=True)
    assert still[still.index("-show_frames") + 1 : still.index("-show_frames") + 3] == [
        "-read_intervals",
        "%+#1",
    ]
    assert still[-1] == SOURCE_PROBED
    assert "-show_frames" not in ffmpeg.probe_args(SOURCE, settings=settings)


def _turned(angle: float) -> list[dict[str, object]]:
    return [{"side_data_type": "Display Matrix", "rotation": angle}]


@pytest.mark.parametrize(
    ("angle", "size"), [(-90, (240, 320)), (90, (240, 320)), (180, (320, 240))]
)
def test_a_video_turned_a_quarter_is_recorded_the_way_it_plays(
    angle: float, size: tuple[int, int]
) -> None:
    probed = ffmpeg.parse_probe(
        {
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "width": 320,
                    "height": 240,
                    "side_data_list": _turned(angle),
                }
            ]
        }
    )
    assert (probed.width, probed.height) == size


def test_a_photographs_turn_is_read_off_its_own_first_frame() -> None:
    stream = {"index": 1, "codec_type": "video", "width": 600, "height": 800}
    ours = {"stream_index": 1, "side_data_list": _turned(-90)}
    another = {"stream_index": 0, "side_data_list": _turned(180)}

    turned = ffmpeg.parse_probe({"streams": [stream], "frames": [another, ours]})
    assert (turned.width, turned.height) == (800, 600)

    only_another = ffmpeg.parse_probe({"streams": [stream], "frames": [another]})
    assert (only_another.width, only_another.height) == (600, 800)


def test_a_note_ffmpeg_does_not_act_on_leaves_the_size_alone() -> None:
    stream = {"index": 0, "codec_type": "video", "width": 600, "height": 800}
    tagged = {"stream_index": 0, "tags": {"Orientation": "    6"}}
    assert ffmpeg.parse_probe({"streams": [stream], "frames": [tagged]}).width == 600
    nonsense = {**stream, "side_data_list": [{"rotation": "sideways"}, "not a dict"]}
    assert ffmpeg.parse_probe({"streams": [nonsense]}).width == 600


def test_the_frame_command_seeks_before_it_opens(settings: Settings) -> None:
    argv = one_frame_args(SOURCE, 90_000, size=32, settings=settings)
    assert argv.index("-ss") < argv.index("-i")
    assert argv == [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-max_alloc",
        "1073741824",
        "-threads",
        SHARE,
        "-filter_threads",
        SHARE,
        "-ss",
        "90.000",
        "-i",
        SOURCE_ARG,
        "-frames:v",
        "1",
        "-vf",
        "scale=32:32:flags=bilinear",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


def test_the_all_frames_command_decodes_once_with_no_seek(settings: Settings) -> None:
    argv = ffmpeg.all_frames_args(SOURCE, size=32, settings=settings)
    assert "-ss" not in argv
    assert "-frames:v" not in argv
    assert argv == [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-max_alloc",
        "1073741824",
        "-threads",
        SHARE,
        "-filter_threads",
        SHARE,
        "-i",
        SOURCE_ARG,
        "-vf",
        "scale=32:32:flags=bilinear",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


def test_the_all_tiles_command_decodes_once_with_no_seek(settings: Settings) -> None:
    argv = ffmpeg.all_tiles_args(SOURCE, FRAMES, width=160, quality=5, settings=settings)
    assert "-ss" not in argv
    assert "-frames:v" not in argv
    assert argv == [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-max_alloc",
        "1073741824",
        "-threads",
        SHARE,
        "-filter_threads",
        SHARE,
        "-i",
        SOURCE_ARG,
        "-vf",
        "scale=min(160\\,iw):-2",
        "-q:v",
        "5",
        FRAMES_ARG,
    ]


def test_a_timestamp_is_never_written_in_scientific_notation(settings: Settings) -> None:
    argv = one_frame_args(SOURCE, 1, size=32, settings=settings)
    assert argv[argv.index("-ss") + 1] == "0.001"


def test_the_beginning_is_asked_for_by_not_seeking_to_it(settings: Settings) -> None:
    for argv in (
        one_frame_args(SOURCE, 0, size=32, settings=settings),
        ffmpeg.thumbnail_args(SOURCE, DESTINATION, timestamp_ms=0, settings=settings),
        ffmpeg.still_args(
            SOURCE, DESTINATION, timestamp_ms=0, height=80, quality=5, settings=settings
        ),
    ):
        assert "-ss" not in argv

    assert "-ss" in one_frame_args(SOURCE, 90_000, size=32, settings=settings)
    assert "-ss" in ffmpeg.still_args(
        SOURCE, DESTINATION, timestamp_ms=90_000, height=80, quality=5, settings=settings
    )


def test_the_thumbnail_command(settings: Settings) -> None:
    argv = ffmpeg.thumbnail_args(SOURCE, DESTINATION, timestamp_ms=0, settings=settings)
    assert argv == [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-max_alloc",
        "1073741824",
        "-threads",
        SHARE,
        "-filter_threads",
        SHARE,
        "-i",
        SOURCE_ARG,
        "-frames:v",
        "1",
        "-vf",
        f"scale=-2:min({tuning.THUMBNAIL_HEIGHT}\\,ih)",
        "-q:v",
        str(tuning.THUMBNAIL_QUALITY),
        str(DESTINATION),
    ]


def test_a_small_picture_is_never_scaled_up(settings: Settings) -> None:
    argv = ffmpeg.thumbnail_args(SOURCE, DESTINATION, timestamp_ms=0, settings=settings)
    assert f"min({tuning.THUMBNAIL_HEIGHT}\\,ih)" in argv[argv.index("-vf") + 1]


def test_a_still_is_sized_on_exactly_one_axis(settings: Settings) -> None:
    with pytest.raises(ValueError, match="not both and not neither"):
        ffmpeg.still_args(SOURCE, DESTINATION, timestamp_ms=0, quality=5, settings=settings)
    with pytest.raises(ValueError, match="not both and not neither"):
        ffmpeg.still_args(
            SOURCE, DESTINATION, timestamp_ms=0, height=480, width=160, quality=5, settings=settings
        )


WHOLE = (Piece(0, 3000),)

ACROSS = (Piece(0, 2000), Piece(12_000, 2000), Piece(24_000, 2000))


def test_a_preview_is_never_asked_for_at_an_odd_height(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=WHOLE, encoder=ffmpeg.Encoder.CPU, settings=settings
    )
    graph = argv[argv.index("-filter_complex") + 1]

    assert "trunc(" in graph, "the height has to be rounded down to an even number"
    assert "/2)*2" in graph


def test_a_preview_is_drawn_at_the_size_the_thumbnail_is() -> None:
    assert tuning.PREVIEW_HEIGHT == tuning.THUMBNAIL_HEIGHT


def test_a_preview_of_no_moments_is_refused_rather_than_encoded(settings: Settings) -> None:
    with pytest.raises(ValueError, match="at least one moment"):
        ffmpeg.preview_args(
            SOURCE, DESTINATION, pieces=(), encoder=ffmpeg.Encoder.CPU, settings=settings
        )


def test_the_preview_command_on_the_cpu(settings: Settings) -> None:
    assert ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=WHOLE, encoder=ffmpeg.Encoder.CPU, settings=settings
    ) == [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-max_alloc",
        "1073741824",
        "-threads",
        SHARE,
        "-filter_threads",
        SHARE,
        "-t",
        "3.000",
        "-i",
        SOURCE_ARG,
        "-filter_complex",
        f"[0:v]fps={tuning.PREVIEW_FPS},scale=-2:trunc(min({tuning.PREVIEW_HEIGHT}\\,ih)/2)*2"
        ",setsar=1,format=yuv420p[p0]",
        "-map",
        "[p0]",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(tuning.PREVIEW_CRF),
        "-threads",
        SHARE,
        "-movflags",
        "+faststart",
        str(DESTINATION),
    ]


def test_the_preview_command_for_moments_across_a_video(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=ACROSS, encoder=ffmpeg.Encoder.CPU, settings=settings
    )
    shaped = (
        f"fps={tuning.PREVIEW_FPS},scale=-2:trunc(min({tuning.PREVIEW_HEIGHT}\\,ih)/2)*2"
        ",setsar=1,format=yuv420p"
    )

    assert argv.count("-i") == 3
    assert argv[argv.index("-t") : argv.index("-t") + 4] == ["-t", "2.000", "-i", SOURCE_ARG]
    assert "-ss" not in argv[: argv.index("-i")]
    assert argv.count("-ss") == 2
    seeks = [argv[n + 1] for n, arg in enumerate(argv) if arg == "-ss"]
    assert seeks == ["12.000", "24.000"]

    assert argv[argv.index("-filter_complex") + 1] == (
        f"[0:v]{shaped}[p0];[1:v]{shaped}[p1];[2:v]{shaped}[p2];[p0][p1][p2]concat=n=3:v=1:a=0[cut]"
    )
    assert argv[argv.index("-map") + 1] == "[cut]"


def test_the_preview_is_cut_from_the_stream_that_moves(settings: Settings) -> None:
    pieces = (Piece(0, 2000), Piece(12_000, 2000))
    moving = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=pieces, encoder=ffmpeg.Encoder.CPU, stream=1, settings=settings
    )
    graph = moving[moving.index("-filter_complex") + 1]
    assert graph.startswith("[0:v:1]")
    assert "[1:v:1]" in graph
    assert "[0:v]" not in graph

    plain = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=pieces, encoder=ffmpeg.Encoder.CPU, settings=settings
    )
    assert plain[plain.index("-filter_complex") + 1].startswith("[0:v]fps=")

    with pytest.raises(ValueError, match="counted from zero"):
        ffmpeg.preview_args(
            SOURCE, DESTINATION, pieces=pieces, encoder=ffmpeg.Encoder.CPU, stream=-1,
            settings=settings,
        )  # fmt: skip


def test_the_preview_command_puts_the_decoder_before_every_input(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE,
        DESTINATION,
        pieces=ACROSS,
        encoder=ffmpeg.Encoder.CPU,
        decode=("-hwaccel", "cuda"),
        settings=settings,
    )

    inputs = [n for n, arg in enumerate(argv) if arg == "-i"]
    assert len(inputs) == 3
    assert argv.count("-hwaccel") == 3

    starts = [0, *[n + 2 for n in inputs[:-1]]]
    for start, end in zip(starts, inputs, strict=True):
        assert "-hwaccel" in argv[start:end]


def test_the_preview_command_asks_for_nothing_extra_when_there_is_no_card(
    settings: Settings,
) -> None:
    plain = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=ACROSS, encoder=ffmpeg.Encoder.CPU, settings=settings
    )
    empty = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=ACROSS, encoder=ffmpeg.Encoder.CPU, decode=(), settings=settings
    )

    assert plain == empty
    assert "-hwaccel" not in plain


def test_the_preview_forces_eight_bit_colour_for_every_software_frame(
    settings: Settings,
) -> None:
    for encoder in (ffmpeg.Encoder.CPU, ffmpeg.Encoder.NVENC, ffmpeg.Encoder.QSV):
        argv = ffmpeg.preview_args(
            SOURCE, DESTINATION, pieces=ACROSS, encoder=encoder, settings=settings
        )
        graph = argv[argv.index("-filter_complex") + 1]

        assert graph.count("format=yuv420p") == len(ACROSS), encoder
        assert "-pix_fmt" not in argv, encoder


def test_vaapi_converts_on_the_way_to_the_card_instead(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE,
        DESTINATION,
        pieces=ACROSS,
        encoder=ffmpeg.Encoder.VAAPI,
        device="/dev/dri/renderD128",
        settings=settings,
    )
    graph = argv[argv.index("-filter_complex") + 1]

    assert "format=yuv420p" not in graph
    assert graph.count("format=nv12") == 1


def test_the_preview_command_on_nvenc(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=ACROSS, encoder=ffmpeg.Encoder.NVENC, settings=settings
    )
    assert argv[argv.index("-c:v") :] == [
        "-c:v",
        "h264_nvenc",
        "-preset",
        "p4",
        "-rc",
        "vbr",
        "-cq",
        str(tuning.PREVIEW_CRF),
        "-threads",
        SHARE,
        "-movflags",
        "+faststart",
        str(DESTINATION),
    ]
    assert argv[argv.index("-map") + 1] == "[cut]"


def test_the_preview_command_on_quick_sync(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE, DESTINATION, pieces=ACROSS, encoder=ffmpeg.Encoder.QSV, settings=settings
    )
    assert argv[argv.index("-c:v") :] == [
        "-c:v",
        "h264_qsv",
        "-global_quality",
        str(tuning.PREVIEW_CRF),
        "-threads",
        SHARE,
        "-movflags",
        "+faststart",
        str(DESTINATION),
    ]
    assert argv[argv.index("-map") + 1] == "[cut]"


def test_the_preview_command_on_vaapi(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE,
        DESTINATION,
        pieces=ACROSS,
        encoder=ffmpeg.Encoder.VAAPI,
        device="/dev/dri/renderD128",
        settings=settings,
    )
    graph = argv[argv.index("-filter_complex") + 1]

    assert argv[argv.index("-vaapi_device") + 1] == "/dev/dri/renderD128"
    assert graph.count("hwupload") == 1, "one upload, of the finished picture"
    assert graph.endswith(";[cut]format=nv12,hwupload[out]")
    assert argv[argv.index("-map") + 1] == "[out]"
    assert argv[argv.index("-c:v") + 1] == "h264_vaapi"


def test_vaapi_without_a_device_is_refused_rather_than_guessed(settings: Settings) -> None:
    with pytest.raises(ValueError, match="render node"):
        ffmpeg.preview_args(
            SOURCE, DESTINATION, pieces=WHOLE, encoder=ffmpeg.Encoder.VAAPI, settings=settings
        )


@pytest.mark.parametrize("encoder", list(ffmpeg.Encoder))
@pytest.mark.parametrize("pieces", [WHOLE, ACROSS], ids=["one-piece", "montage"])
def test_every_preview_opens_on_the_first_frame_and_carries_its_index_at_the_front(
    encoder: ffmpeg.Encoder, pieces: tuple[Piece, ...], settings: Settings
) -> None:
    argv = ffmpeg.preview_args(
        SOURCE,
        DESTINATION,
        pieces=pieces,
        encoder=encoder,
        device="/dev/dri/renderD128",
        settings=settings,
    )
    first_input = argv.index("-i")

    assert "-ss" not in argv[:first_input], "the first moment is the beginning, so it does not seek"
    assert argv[argv.index("-movflags") + 1] == "+faststart"
    assert "-an" in argv


def test_the_sheet_is_shaped_to_hold_every_tile() -> None:
    assert ffmpeg.sprite_grid(30) == (6, 5)
    assert ffmpeg.sprite_grid(12) == (6, 2)
    assert ffmpeg.sprite_grid(1) == (1, 1)
    assert ffmpeg.sprite_grid(7) == (6, 2)


def test_a_short_video_does_not_get_a_row_of_blanks() -> None:
    assert ffmpeg.sprite_grid(4) == (4, 1)


def test_the_tile_command(settings: Settings) -> None:
    pattern = "/staging/tile-%04d.jpg"
    argv = ffmpeg.tile_args(pattern, DESTINATION, columns=6, rows=5, settings=settings)
    assert argv == [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-max_alloc",
        "1073741824",
        "-threads",
        SHARE,
        "-filter_threads",
        SHARE,
        "-start_number",
        "0",
        "-i",
        pattern,
        "-vf",
        "tile=6x5",
        "-frames:v",
        "1",
        "-q:v",
        str(tuning.SPRITE_QUALITY),
        str(DESTINATION),
    ]


def test_the_container_does_not_come_from_here() -> None:
    assert not hasattr(ffmpeg.parse_probe({"format": {"format_name": "mov,mp4"}}), "container")


def test_a_duration_that_is_not_a_duration_is_not_one() -> None:
    for raw in ("N/A", "", "-1", None, 0):
        probed = ffmpeg.parse_probe({"format": {"duration": raw}, "streams": []})
        assert probed.duration_ms is None, raw


def test_a_duration_is_read_off_the_stream_when_the_container_has_none() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "matroska,webm"},
            "streams": [{"codec_type": "video", "duration": "12.5", "codec_name": "h264"}],
        }
    )
    assert probed.duration_ms == 12_500


def test_the_streams_are_read_by_kind_not_by_position() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "mp4", "duration": "3.0"},
            "streams": [
                {"codec_type": "audio", "codec_name": "aac"},
                {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
            ],
        }
    )
    assert (probed.vcodec, probed.acodec) == ("h264", "aac")
    assert (probed.width, probed.height) == (1920, 1080)


def test_a_file_with_no_audio_reports_no_audio_rather_than_failing() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "mp4"},
            "streams": [{"codec_type": "video", "codec_name": "h264"}],
        }
    )
    assert probed.acodec is None
    assert probed.vcodec == "h264"


def test_nonsense_from_ffprobe_does_not_raise() -> None:
    assert ffmpeg.parse_probe({}).width is None
    assert ffmpeg.parse_probe({"streams": "not a list"}).vcodec is None
    assert ffmpeg.parse_probe({"streams": [{"codec_type": "video", "width": "wide"}]}).width is None


async def test_everything_this_slice_spawns_runs_at_the_low_priority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[Priority] = []

    async def record(argv: list[str], **kwargs: object) -> bytes:
        asked.append(kwargs["priority"])  # type: ignore[arg-type]
        return b""

    async def record_json(argv: list[str], **kwargs: object) -> dict[str, object]:
        asked.append(kwargs["priority"])  # type: ignore[arg-type]
        return {}

    monkeypatch.setattr(ffmpeg, "_run", record)
    monkeypatch.setattr(ffmpeg, "_run_json", record_json)

    await ffmpeg.run(["ffmpeg", "-i", "in.mp4", "out.jpg"])
    await ffmpeg.run_json(["ffprobe", "in.mp4"])

    assert asked == [Priority.BACKGROUND, Priority.BACKGROUND]


async def test_the_playback_path_is_left_at_full_speed(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Priority] = []

    async def record(argv: list[str], **kwargs: object) -> object:
        asked.append(kwargs["priority"])  # type: ignore[arg-type]
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("sift.kernel.media.subprocess.run", record)

    await media.run(["ffmpeg", "-i", "in.mp4", "out.mp4"], time_limit=30)

    assert asked == [Priority.NORMAL]


def test_every_background_command_caps_its_threads(settings: Settings) -> None:
    commands = {
        "frame": one_frame_args(SOURCE, 0, size=64, settings=settings),
        "all_frames": ffmpeg.all_frames_args(SOURCE, size=64, settings=settings),
        "still": ffmpeg.still_args(
            SOURCE, DESTINATION, timestamp_ms=0, height=180, quality=4, settings=settings
        ),
        "all_tiles": ffmpeg.all_tiles_args(
            SOURCE, DESTINATION, width=160, quality=4, settings=settings
        ),
        "thumbnail": ffmpeg.thumbnail_args(SOURCE, DESTINATION, timestamp_ms=0, settings=settings),
        "tile": ffmpeg.tile_args("f%03d.jpg", DESTINATION, columns=2, rows=2, settings=settings),
    }
    for name, argv in commands.items():
        assert "-threads" in argv, f"{name} lets ffmpeg take the whole machine"
        assert "-filter_threads" in argv, f"{name} lets the filter graph take the whole machine"


def test_the_preview_caps_the_encoder_and_not_only_the_decoder(settings: Settings) -> None:
    argv = ffmpeg.preview_args(
        SOURCE,
        DESTINATION,
        pieces=ACROSS,
        encoder=media.Encoder.CPU,
        device=None,
        settings=settings,
    )
    assert argv.count("-threads") == 2, "the encoder is running unrestricted"
    assert argv.index("-threads") < argv.index("-i") < argv.index("-threads", argv.index("-i"))


def test_the_transfer_characteristics_are_read_and_lowercased_where_the_stream_states_them() -> (
    None
):
    hdr = ffmpeg.parse_probe(
        {
            "streams": [
                {"codec_type": "video", "pix_fmt": "yuv420p10le", "color_transfer": "SMPTE2084"}
            ],
            "format": {},
        }
    )
    assert hdr.color_transfer == "smpte2084"
    plain = ffmpeg.parse_probe(
        {"streams": [{"codec_type": "video", "pix_fmt": "yuv420p"}], "format": {}}
    )
    assert plain.color_transfer is None
    blank = ffmpeg.parse_probe(
        {
            "streams": [{"codec_type": "video", "pix_fmt": "yuv420p", "color_transfer": "  "}],
            "format": {},
        }
    )
    assert blank.color_transfer is None


def test_bit_depth_is_read_where_the_stream_states_it() -> None:
    probed = ffmpeg.parse_probe(
        {
            "streams": [
                {"codec_type": "video", "bits_per_raw_sample": "12", "pix_fmt": "yuv420p10le"}
            ],
            "format": {},
        }
    )

    assert probed.bit_depth == 12, "the pixel format was read over the stream's own statement"


def test_a_stated_depth_that_is_nonsense_falls_back_to_the_pixel_format() -> None:
    for nonsense in ("0", "-4", "512", "not a number"):
        probed = ffmpeg.parse_probe(
            {
                "streams": [
                    {"codec_type": "video", "bits_per_raw_sample": nonsense, "pix_fmt": "yuv420p"}
                ],
                "format": {},
            }
        )

        assert probed.bit_depth == 8, f"{nonsense} was taken as a colour depth"


def test_bit_depth_comes_from_the_pixel_format_where_the_stream_does_not_state_it() -> None:
    probed = ffmpeg.parse_probe(
        {"streams": [{"codec_type": "video", "pix_fmt": "yuv444p12le"}], "format": {}}
    )

    assert probed.bit_depth == 12


def test_an_ordinary_pixel_format_carries_eight() -> None:
    probed = ffmpeg.parse_probe(
        {"streams": [{"codec_type": "video", "pix_fmt": "yuv420p"}], "format": {}}
    )

    assert probed.bit_depth == 8


def test_the_subsampling_is_not_mistaken_for_the_depth() -> None:
    probed = ffmpeg.parse_probe(
        {"streams": [{"codec_type": "video", "pix_fmt": "yuv422p10le"}], "format": {}}
    )

    assert probed.bit_depth == 10


def test_bit_depth_is_unknown_where_nothing_says() -> None:
    probed = ffmpeg.parse_probe({"streams": [{"codec_type": "video"}], "format": {}})

    assert probed.bit_depth is None


def test_the_average_rate_is_preferred_over_the_highest_the_timebase_can_express() -> None:
    rate = ffmpeg._frame_rate({"avg_frame_rate": "30000/1001", "r_frame_rate": "90000/1"})

    assert rate is not None
    assert 29.9 < rate < 30.0


def test_a_rate_that_is_not_a_number_is_passed_over_rather_than_raising() -> None:
    assert ffmpeg._frame_rate({"avg_frame_rate": "many/1", "r_frame_rate": "25/1"}) == 25.0
    assert ffmpeg._frame_rate({"avg_frame_rate": "0/0", "r_frame_rate": "24/1"}) == 24.0
    assert ffmpeg._frame_rate({"avg_frame_rate": "many/1", "r_frame_rate": "0/0"}) is None


def test_a_rate_in_the_wrong_shape_entirely_is_passed_over() -> None:
    assert ffmpeg._frame_rate({"avg_frame_rate": 30, "r_frame_rate": "no-slash"}) is None


def test_a_whole_number_of_seconds_carries_no_decimal_point() -> None:
    assert ffmpeg.stash_box_seconds(12.0) == "12"


def test_a_fraction_of_a_second_keeps_exactly_the_digits_that_read_back() -> None:
    assert ffmpeg.stash_box_seconds(12.5) == "12.5"
    assert float(ffmpeg.stash_box_seconds(1.7976931348623157)) == 1.7976931348623157


def test_cover_art_is_not_read_as_the_picture() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "mp4", "duration": "300.0"},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "mjpeg",
                    "width": 600,
                    "height": 600,
                    "nb_frames": "1",
                    "duration": "9999.0",
                    "disposition": {"attached_pic": 1},
                },
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                    "nb_frames": "7200",
                    "duration": "300.0",
                },
            ],
        }
    )

    assert (probed.width, probed.height) == (1920, 1080)
    assert probed.vcodec == "h264"


def test_a_GIF_whose_still_COVER_comes_first_is_read_as_the_GIF() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "av1",
                    "width": 1440,
                    "height": 1800,
                    "nb_frames": "1",
                    "avg_frame_rate": "1/1",
                },
                {
                    "codec_type": "video",
                    "codec_name": "av1",
                    "width": 1440,
                    "height": 1800,
                    "nb_frames": "213",
                    "duration": "7.1",
                    "avg_frame_rate": "30/1",
                },
            ],
        }
    )

    assert probed.duration_ms == 7_100
    assert probed.fps == 30.0


def test_the_moving_picture_is_named_by_its_place_among_the_pictures() -> None:
    cover = {"codec_type": "video", "codec_name": "av1", "nb_frames": "1"}
    frames = {"codec_type": "video", "codec_name": "av1", "nb_frames": "270", "duration": "9.0"}
    sound = {"codec_type": "audio", "codec_name": "aac"}

    assert ffmpeg.parse_probe({"streams": [cover, frames]}).picture_stream == 1
    assert ffmpeg.parse_probe({"streams": [sound, cover, frames]}).picture_stream == 1
    assert ffmpeg.parse_probe({"streams": [frames]}).picture_stream == 0
    assert ffmpeg.parse_probe({"streams": [sound]}).picture_stream == 0


def test_a_stream_with_no_frame_count_is_ranked_by_how_long_it_runs() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "matroska,webm"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "duration": "0.5", "width": 320},
                {"codec_type": "video", "codec_name": "hevc", "duration": "42.0", "width": 3840},
            ],
        }
    )

    assert probed.vcodec == "hevc"
    assert probed.width == 3840


def test_streams_that_cannot_be_told_apart_come_back_the_same_one_every_time() -> None:
    alike = {"codec_type": "video", "codec_name": "h264"}
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "mp4"},
            "streams": [{**alike, "width": 111}, {**alike, "width": 222}],
        }
    )

    assert probed.width == 111


def test_a_container_carrying_no_picture_at_all_reports_none() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "mp4"},
            "streams": [{"codec_type": "audio", "codec_name": "aac"}],
        }
    )

    assert probed.vcodec is None
    assert probed.width is None


def test_the_sound_of_a_file_is_read_off_its_first_audio_track() -> None:
    probed = ffmpeg.parse_probe(
        {
            "format": {"format_name": "mp4"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920},
                {"codec_type": "audio", "codec_name": "aac", "channels": 6, "sample_rate": "48000"},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2, "sample_rate": "44100"},
            ],
        }
    )

    assert probed.audio_channels == 6
    assert probed.audio_sample_rate == 48000


def test_a_file_with_no_sound_says_nothing_about_it() -> None:
    probed = ffmpeg.parse_probe(
        {"format": {"format_name": "mp4"}, "streams": [{"codec_type": "video", "width": 640}]}
    )

    assert probed.audio_channels is None
    assert probed.audio_sample_rate is None


def test_where_the_camera_was_standing_is_not_kept() -> None:
    answer = {
        "format": {
            "format_name": "mp4",
            "tags": {
                "title": "Holiday",
                "encoder": "Lavf60.16.100",
                "location": "+51.5074-000.1278/",
                "location-eng": "+51.5074-000.1278/",
                "com.apple.quicktime.location.ISO6709": "+51.5074-000.1278/",
            },
        },
        "streams": [{"codec_type": "video", "tags": {"GPSLatitude": "51.5", "encoder": "x264"}}],
    }

    stripped = ffmpeg.strip_places(answer)

    assert stripped["format"]["tags"] == {"title": "Holiday", "encoder": "Lavf60.16.100"}
    assert stripped["streams"][0]["tags"] == {"encoder": "x264"}


def test_what_is_kept_comes_back_the_way_it_went_in() -> None:
    answer = {"format": {"format_name": "mp4", "tags": {"title": "Holiday"}}, "streams": []}

    body = ffmpeg.probe_body(answer)

    assert body != b""
    assert ffmpeg.read_kept_probe(body) == answer


def test_a_kept_body_that_will_not_decompress_is_refused_as_unreadable() -> None:
    with pytest.raises(ValueError, match="does not decompress"):
        ffmpeg.read_kept_probe(b"not a compressed reading")


async def test_a_tool_that_will_not_say_its_version_answers_empty_and_is_asked_once(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    launches: list[list[str]] = []

    async def refuses(command: list[str], **kwargs: object) -> bytes:
        launches.append(command)
        raise ffmpeg.FFmpegError("ffprobe could not be run")

    monkeypatch.setattr(ffmpeg, "run", refuses)
    monkeypatch.setattr(ffmpeg, "_TOOL_VERSIONS", {})

    assert await ffmpeg.probe_tool(settings=settings) == ""
    assert await ffmpeg.probe_tool(settings=settings) == ""
    assert len(launches) == 1


def test_the_same_reading_of_the_same_file_is_the_same_bytes() -> None:
    one = {"format": {"a": 1, "b": 2}, "streams": []}
    other = {"streams": [], "format": {"b": 2, "a": 1}}

    assert ffmpeg.probe_body(one) == ffmpeg.probe_body(other)


def test_the_repair_is_built_from_the_same_flags_every_other_job_driven_launch_is(
    settings: Settings,
) -> None:
    repaired = Path("/library/repaired.mp4")
    argv = ffmpeg.remux_args(SOURCE, repaired, settings=settings)

    assert argv == [
        settings.ffmpeg_path,
        *media.background_flags(settings),
        "-i",
        SOURCE_ARG,
        "-map",
        "0",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(repaired),
    ]
    assert "-max_alloc" in argv
    assert argv.index("-max_alloc") < argv.index("-i")
