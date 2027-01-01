# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sift.kernel.media_frames import the_moving_picture

_NARROWEST, _WIDEST = 0.25, 4.0

_ROUNDING = 0.01

# quirk: A browser draws a picture pixel for pixel whatever ratio its header states
_PICTURE_BRANDS = frozenset({"avif", "avis", "heic", "heix", "hevc", "mif1", "msf1"})

_RATIO = re.compile(r"(\d{1,9}):(\d{1,9})")
_STATED = re.compile(rb'"sample_aspect_ratio":"(\d{1,9}):(\d{1,9})"')


@dataclass(frozen=True, slots=True)
class Shape:
    decoded: tuple[int, int]

    shown: tuple[int, int]

    @property
    def square(self) -> bool:
        return self.decoded == self.shown

    def drawn_at(self, size: tuple[int, int] | None = None) -> str:
        width, height = size or self.shown
        return "" if (width, height) == self.decoded else f"scale={width}:{height},setsar=1,"


def _unequal(across: int, down: int) -> bool:
    if across <= 0 or down <= 0:
        return False
    ratio = across / down
    return _NARROWEST <= ratio <= _WIDEST and abs(ratio - 1) > _ROUNDING


def shape_of(
    video: dict[str, Any], container: object = None, frame: dict[str, Any] | None = None
) -> Shape | None:
    width, height = _whole(video.get("width")), _whole(video.get("height"))
    if not width or not height or width < 0 or height < 0:
        return None
    shown = width
    stated = _RATIO.fullmatch(str(video.get("sample_aspect_ratio") or ""))
    if stated is not None and not _is_a_picture(container):
        across, down = int(stated[1]), int(stated[2])
        if _unequal(across, down):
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
    for holder in (frame, video):
        for side in (holder or {}).get("side_data_list") or []:
            angle = side.get("rotation") if isinstance(side, dict) else None
            if isinstance(angle, int | float) and not isinstance(angle, bool):
                return round(abs(angle)) % 180 == 90
    return False


def shape_in(streams: Sequence[dict[str, Any]], container: object = None) -> Shape | None:
    video = the_moving_picture(streams)
    return None if video is None else shape_of(video, container)


def unequal_shape(body: bytes | None) -> Shape | None:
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
    shape = unequal_shape(body)
    return int(shape is not None and shape.shown != (width, height))
