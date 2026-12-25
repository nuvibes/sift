# SPDX-License-Identifier: AGPL-3.0-or-later
"""A video's decoded and shown sizes, and the step that makes its pixels square."""

from __future__ import annotations

import json
import zlib
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.media_seek import seek_once_graph
from sift.kernel.media_shape import Shape, shape_of, shown_apart, unequal_shape
from sift.testing.tools import stand_in_tool

pytestmark = pytest.mark.unit

_SOURCE = Path("/pictures/clip.mp4")
_STEP = "scale=1024:576,setsar=1,"
_WIDE = Shape(decoded=(720, 576), shown=(1024, 576))
_SQUARE = Shape(decoded=(720, 576), shown=(720, 576))


def _video(
    ratio: str | None, *, turn: int = 0, size: tuple[int, int] = (720, 576)
) -> dict[str, Any]:
    stream: dict[str, Any] = {"codec_type": "video", "width": size[0], "height": size[1]}
    if ratio is not None:
        stream["sample_aspect_ratio"] = ratio
    if turn:
        stream["side_data_list"] = [{"rotation": turn}]
    return stream


def _kept(*streams: dict[str, Any], container: str = "mov,mp4,m4a,3gp,3g2,mj2") -> bytes:
    said = {"format": {"format_name": container}, "streams": list(streams)}
    return zlib.compress(json.dumps(said, sort_keys=True, separators=(",", ":")).encode())


@pytest.mark.parametrize(
    ("ratio", "size", "shown"),
    [
        ("64:45", (720, 576), (1024, 576)),
        ("16:15", (720, 576), (768, 576)),
        ("16:11", (704, 576), (1024, 576)),
        ("32:27", (720, 480), (854, 480)),
        ("8:9", (720, 480), (640, 480)),
        ("4:3", (1440, 1080), (1920, 1080)),
        ("2:1", (960, 1080), (1920, 1080)),
    ],
)
def test_a_video_is_shown_at_its_stated_ratio(
    ratio: str, size: tuple[int, int], shown: tuple[int, int]
) -> None:
    shape = shape_of(_video(ratio, size=size))
    assert shape == Shape(decoded=size, shown=shown)


@pytest.mark.parametrize("turn", [90, -90, 270])
def test_the_ratio_is_applied_before_the_quarter_turn(turn: int) -> None:
    shape = shape_of(_video("64:45", turn=turn))
    assert shape == Shape(decoded=(576, 720), shown=(576, 1024))
    assert shape_of(_video("64:45", turn=180)) == _WIDE


def test_a_turn_is_found_behind_side_data_that_states_none() -> None:
    """An HDR phone clip lists its light levels beside the matrix that turns it."""
    light = {"side_data_type": "Content light level metadata", "max_content": 1000}
    matrix = {"side_data_type": "Display Matrix", "rotation": -90}
    upright = {**_video("64:45"), "side_data_list": [light]}
    assert shape_of(upright) == _WIDE
    turned = {**_video("64:45"), "side_data_list": [light, matrix]}
    assert shape_of(turned) == Shape(decoded=(576, 720), shown=(576, 1024))


@pytest.mark.parametrize(
    "ratio",
    [None, "1:1", "0:1", "1:0", "0:0", "N/A", "", "-4:3", "64/45", "1:100", "100:1", "1280:1281"],
)
def test_a_ratio_that_is_absent_square_or_nonsense_changes_nothing(ratio: str | None) -> None:
    shape = shape_of(_video(ratio))
    assert shape == _SQUARE
    assert shape is not None and shape.square and shape.drawn_at() == ""


@pytest.mark.parametrize("size", [(None, 576), (0, 576), ("wide", 576), (-2, 576)])
def test_a_stream_with_no_size_has_no_shape(size: tuple[Any, Any]) -> None:
    assert shape_of(_video("64:45", size=size)) is None


@pytest.mark.parametrize(
    "container",
    [
        {"format_name": "gif"},
        {"format_name": "image2"},
        {"format_name": "png_pipe"},
        {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "tags": {"major_brand": "avif"}},
    ],
)
def test_a_picture_is_drawn_as_it_is_stored(container: dict[str, Any]) -> None:
    assert shape_of(_video("64:45"), container) == _SQUARE


def test_an_odd_width_of_square_pixels_is_left_odd() -> None:
    assert shape_of(_video("1:1", size=(721, 577))) == Shape((721, 577), (721, 577))


def test_a_kept_answer_is_read_for_the_picture_and_never_for_its_cover() -> None:
    cover = {**_video("64:45", size=(600, 600)), "disposition": {"attached_pic": 1}}
    assert unequal_shape(_kept(_video("64:45"))) == _WIDE
    assert unequal_shape(_kept(cover, _video("1:1"))) is None
    assert unequal_shape(_kept(_video("1:1"))) is None


def test_a_file_reads_as_wrongly_sized_only_while_another_size_is_stored() -> None:
    body = _kept(_video("64:45"))
    assert shown_apart(body, 720, 576) == 1
    assert shown_apart(body, 1024, 576) == 0
    assert shown_apart(_kept(_video("1:1")), 1, 1) == 0


@pytest.mark.parametrize(
    "body",
    [
        None,
        b"",
        b"not compressed",
        zlib.compress(b'"sample_aspect_ratio":"64:45" and no more'),
        zlib.compress(b'{"sample_aspect_ratio":"64:45"}'),
        zlib.compress(b'{"streams":7,"sample_aspect_ratio":"64:45"}'),
        zlib.compress(b'\xff"sample_aspect_ratio":"64:45"'),
        _kept({"codec_type": "video", "sample_aspect_ratio": "64:45"}),
    ],
)
def test_an_answer_that_cannot_be_read_never_says_a_file_is_wrong(body: bytes | None) -> None:
    assert shown_apart(body, 720, 576) == 0


def test_square_files_are_never_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_text: bytes) -> Any:
        raise AssertionError("parsed")

    monkeypatch.setattr(json, "loads", refuse)
    assert shown_apart(_BODY, 720, 576) == 0


_BODY = _kept(_video("1:1"))


def _tile(shown: bool) -> media.FrameFiles:
    return media.FrameFiles(
        (media.Moment(("-ss", "0.000000")),),
        filters="scale=160:-2",
        suffix=".jpg",
        output=(),
        shown=shown,
    )


def _raw(cut_in: tuple[int, int] | None) -> media.RawFrames:
    return media.RawFrames(
        (media.Moment(("-ss", "0.000000")),),
        filters="crop=10:10:0:0",
        pixel_format="gray",
        frame_bytes=100,
        size=(10, 10),
        cut_in=cut_in,
    )


def test_only_a_picture_to_look_at_or_cut_in_shown_pixels_is_made_square() -> None:
    clock = media.FrameClock(1, 25, 0)
    asked: list[media.FrameRequest] = [
        _tile(True),
        _tile(False),
        _raw((1024, 576)),
        _raw(None),
        _raw((720, 576)),
    ]
    graph = media.decode_once_graph(asked, clock=clock, shape=_WIDE)
    assert graph.count(_STEP) == 2
    assert f"{_STEP}scale=160:-2" in graph and f"{_STEP}crop=10:10:0:0" in graph
    for shape in (None, _SQUARE):
        square = media.decode_once_graph(
            [_tile(True), _tile(False), _raw(None), _raw((720, 576))], clock=clock, shape=shape
        )
        plain = media.decode_once_graph(
            [_tile(False), _tile(False), _raw(None), _raw(None)], clock=clock
        )
        assert square == plain


def test_one_seek_per_moment_makes_the_same_pictures_square() -> None:
    asked = [_raw((1024, 576)), _raw(None)]
    graph = seek_once_graph([media.Moment(("-ss", "0.000000"))], asked, shape=_WIDE)
    assert graph.count(_STEP) == 1
    assert seek_once_graph(
        (media.Moment(("-ss", "0.000000")),), [_raw((720, 576)), _raw(None)], shape=_SQUARE
    ) == (seek_once_graph([media.Moment(("-ss", "0.000000"))], [_raw(None), _raw(None)]))


async def test_filters_and_the_step_come_from_the_kept_reading(
    settings: Settings, tmp_path: Path
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    said = {"format": {"format_name": "mov"}, "streams": [{**_video("64:45"), "time_base": "1/25"}]}
    await media.remember_reading(clip, said)
    assert await media.square_pixels(clip, settings=settings) == _STEP
    asked = _raw((1024, 576))
    assert await media.filters_for(clip, asked, settings=settings) == f"{_STEP}crop=10:10:0:0"


@pytest.mark.parametrize(
    ("shown", "filters"), [(True, f"{_STEP}scale=160:-2"), (False, "scale=160:-2")]
)
async def test_pictures_to_look_at_are_written_square_and_pictures_to_measure_as_stored(
    settings: Settings, tmp_path: Path, shown: bool, filters: str
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    said = {"format": {"format_name": "mov"}, "streams": [{**_video("64:45"), "time_base": "1/25"}]}
    await media.remember_reading(clip, said)
    tool = stand_in_tool(
        tmp_path / "bin",
        "ffmpeg",
        """
        import sys
        from pathlib import Path
        argv = sys.argv[1:]
        Path(argv[-1]).write_text(argv[argv.index("-vf") + 1])
        """,
    )
    into = tmp_path / "out"
    into.mkdir()
    (tile,) = await media.moments_to_files(
        clip,
        [media.Moment(("-ss", "1.000"))],
        into=into,
        suffix=".jpg",
        filters="scale=160:-2",
        output=[],
        shown=shown,
        settings=settings.model_copy(update={"ffmpeg_path": tool}),
        time_limit=30,
    )
    assert tile is not None
    assert tile.read_text() == filters
