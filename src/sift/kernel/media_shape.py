# SPDX-License-Identifier: AGPL-3.0-or-later
"""The size a video is decoded at and the size it is shown at, from one ffprobe answer.

They differ where a stream's pixels are not square: 720 by 576 pixels at 64:45 are shown 1024 wide.
"""

from __future__ import annotations

import json
import re
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sift.kernel.media_frames import the_moving_picture

#: The ratios believed; outside them a file states nonsense. Real files run from 8:9 to 2:1.
_NARROWEST, _WIDEST = 0.25, 4.0

#: A ratio this near one is a scaler's rounding (1280:1281), which nobody sees.
_ROUNDING = 0.01

#: Pictures, which a browser draws pixel for pixel whatever ratio their header states.
_PICTURE_BRANDS = frozenset({"avif", "avis", "heic", "heix", "hevc", "mif1", "msf1"})

_RATIO = re.compile(r"(\d{1,9}):(\d{1,9})")
_STATED = re.compile(rb'"sample_aspect_ratio":"(\d{1,9}):(\d{1,9})"')


@dataclass(frozen=True, slots=True)
class Shape:
    """One video stream's two sizes, both after the quarter turn it is drawn with."""

    decoded: tuple[int, int]
    """The pixels a filter is handed: what a crop or a sample of the frame is counted in."""

    shown: tuple[int, int]
    """What a player draws, its width even: what a tile, a filter by size or a card wants."""

    @property
    def square(self) -> bool:
        return self.decoded == self.shown

    def drawn_at(self, size: tuple[int, int] | None = None) -> str:
        """The step that goes before a picture's own filters so its pixels come out square, at
        `size` where those filters cut in one; nothing where the frame already is that size."""
        width, height = size or self.shown
        return "" if (width, height) == self.decoded else f"scale={width}:{height},setsar=1,"


def _unequal(across: int, down: int) -> bool:
    """Whether a stated ratio is one to act on: sane, and further from square than a rounding."""
    if across <= 0 or down <= 0:
        return False
    ratio = across / down
    return _NARROWEST <= ratio <= _WIDEST and abs(ratio - 1) > _ROUNDING


def shape_of(
    video: dict[str, Any], container: object = None, frame: dict[str, Any] | None = None
) -> Shape | None:
    """Both sizes of one stream, or None where it states none. `container` is the answer's
    `format`; `frame` the first frame of a still, which holds its turn."""
    width, height = _whole(video.get("width")), _whole(video.get("height"))
    if not width or not height or width < 0 or height < 0:
        return None
    shown = width
    stated = _RATIO.fullmatch(str(video.get("sample_aspect_ratio") or ""))
    if stated is not None and not _is_a_picture(container):
        across, down = int(stated[1]), int(stated[2])
        if _unequal(across, down):
            # The nearest even width, in whole numbers.
            shown = max(2, 2 * ((width * across + down) // (2 * down)))
    if quarter_turned(video, frame):
        return Shape(decoded=(height, width), shown=(height, shown))
    return Shape(decoded=(width, height), shown=(shown, height))


def _whole(raw: object) -> int | None:
    try:
        return int(raw) if isinstance(raw, str | int | float) else None
    except (ValueError, OverflowError):
        return None


def _is_a_picture(container: object) -> bool:
    if not isinstance(container, dict):
        return False
    name = str(container.get("format_name") or "")
    if name in ("image2", "gif", "apng") or name.endswith("_pipe"):
        return True
    tags = container.get("tags")
    return isinstance(tags, dict) and str(tags.get("major_brand")).strip() in _PICTURE_BRANDS


def quarter_turned(video: dict[str, Any], frame: dict[str, Any] | None = None) -> bool:
    """Whether the picture is drawn a quarter turn from how it is stored, by ffmpeg's own turn."""
    for holder in (frame, video):
        for side in (holder or {}).get("side_data_list") or []:
            angle = side.get("rotation") if isinstance(side, dict) else None
            if isinstance(angle, int | float) and not isinstance(angle, bool):
                return round(abs(angle)) % 180 == 90
    return False


def shape_in(streams: Sequence[dict[str, Any]], container: object = None) -> Shape | None:
    """Both sizes of the file whose streams these are."""
    video = the_moving_picture(streams)
    return None if video is None else shape_of(video, container)


def unequal_shape(body: bytes | None) -> Shape | None:
    """The shape in a kept, compressed ffprobe answer whose pixels are not square; None for every
    other answer, none kept, and one that cannot be read.

    The stated ratios are looked for in the text first: nearly every file states square ones, and
    parsing the whole answer costs several times the search.
    """
    if not body:
        return None
    try:
        text = zlib.decompress(body)
        if not any(_unequal(int(one[1]), int(one[2])) for one in _STATED.finditer(text)):
            return None
        said = json.loads(text)
        streams = [one for one in said["streams"] if isinstance(one, dict)]
        shape = shape_in(streams, said.get("format"))
    except (zlib.error, ValueError, KeyError, TypeError, AttributeError):
        return None
    return None if shape is None or shape.square else shape


def shown_apart(body: bytes | None, width: int | None, height: int | None) -> int:
    """For SQL: 1 where a kept answer shows pixels that are not square and the stored size is not
    the size the file is shown at."""
    shape = unequal_shape(body)
    return int(shape is not None and shape.shown != (width, height))
