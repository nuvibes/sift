# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: resvg reads any file that an image element in the drawing names

from __future__ import annotations

import math
import re
import struct
import zlib
from xml.etree import ElementTree

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

LONGEST_SIDE = 1024

LOOK_SIDE = 64

_MAX_TEXT = 4 * 1024 * 1024

_WHITE = (255, 255, 255, 255)
_DARK = (32, 34, 38, 255)

_LIGHT_MARK = 0.6

_DROPPED = frozenset({"script", "foreignObject"})
_PICTURE_ELEMENTS = frozenset({"image", "feImage"})
_INLINE_PICTURE = re.compile(r"^\s*data:image/(png|jpeg|jpg|gif|webp);base64,", re.IGNORECASE)
_URL = re.compile(r"url\(\s*['\"]?\s*([^)'\"\s]*)", re.IGNORECASE)
_NUMBER = re.compile(r"((?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z%]*)")


class SvgRefused(ValueError):
    pass


def looks_like_svg(raw: bytes) -> bool:
    head = raw[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if not head.startswith(b"<"):
        return False
    return re.search(rb"<svg[\s>/]", head) is not None


def rasterise(raw: bytes) -> bytes:
    root = _made_safe(raw)
    lightness = _mean_lightness(_drawn(root, LOOK_SIDE, ground=None))
    if lightness is None:
        raise SvgRefused("it draws nothing")
    return _drawn(root, LONGEST_SIDE, ground=_DARK if lightness > _LIGHT_MARK else _WHITE)


def _drawn(
    root: ElementTree.Element, longest: int, *, ground: tuple[int, int, int, int] | None
) -> bytes:
    from resvg import render, usvg

    _sized(root, longest)
    text = ElementTree.tostring(root, encoding="unicode")
    if len(text) > _MAX_TEXT:
        raise SvgRefused("it's too large once read")
    options = usvg.Options.default()
    options.load_system_fonts()
    try:
        tree = usvg.Tree.from_str(text, options)
    except BaseException as failure:
        if not isinstance(failure, Exception) and type(failure).__name__ != "PanicException":
            raise
        raise SvgRefused("the renderer couldn't read it") from failure
    width, height = tree.int_size()
    if width <= 0 or height <= 0:  # pragma: no cover
        raise SvgRefused("it has no size")
    if max(width, height) > longest:
        raise SvgRefused("it's too large to draw")
    identity = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    if ground is None:
        return bytes(render(tree, identity))
    return bytes(render(tree, identity, bg_color=ground))


def _made_safe(raw: bytes) -> ElementTree.Element:
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError as failure:
        raise SvgRefused("it isn't text") from failure
    try:
        root = ElementTree.fromstring(source)  # noqa: S314
    except ElementTree.ParseError as failure:
        raise SvgRefused("it isn't well-formed") from failure
    if root.tag != f"{{{SVG_NS}}}svg":
        raise SvgRefused("it isn't an SVG")
    if _deeper_than(root, MOST_DEPTH):
        raise SvgRefused("it's nested too deeply")
    _strip(root)
    ElementTree.register_namespace("", SVG_NS)
    ElementTree.register_namespace("xlink", XLINK_NS)
    return root


MOST_DEPTH = 100


def _deeper_than(root: ElementTree.Element, most: int) -> bool:
    level = [root]
    for _ in range(most):
        level = [child for one in level for child in one]
        if not level:
            return False
    return True


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _strip(parent: ElementTree.Element) -> None:
    for child in list(parent):
        name = _local(child.tag)
        if name in _DROPPED or (name == "style" and _reaches_out(child.text or "")):
            parent.remove(child)
            continue
        refs = [key for key in child.attrib if _local(key) == "href"]
        if name in _PICTURE_ELEMENTS and any(
            not _INLINE_PICTURE.match(child.attrib[key]) for key in refs
        ):
            parent.remove(child)
            continue
        for key in list(child.attrib):
            value = child.attrib[key]
            outside_ref = (
                _local(key) == "href"
                and name not in _PICTURE_ELEMENTS
                and not value.strip().startswith("#")
            )
            if outside_ref or _reaches_out(value) or _local(key).startswith("on"):
                del child.attrib[key]
        _strip(child)
    for key in list(parent.attrib):
        if _reaches_out(parent.attrib[key]) or _local(key).startswith("on"):
            del parent.attrib[key]


def _reaches_out(value: str) -> bool:
    if "@import" in value.lower():
        return True
    return any(not target.startswith("#") for target in _URL.findall(value))


def _sized(root: ElementTree.Element, longest: int) -> None:
    width, height = _box_size(root.get("viewBox"))
    if width is None or height is None:
        width, height = _length(root.get("width")), _length(root.get("height"))
        if width is None or height is None:
            raise SvgRefused("it has no size")
        root.set("viewBox", f"0 0 {width:g} {height:g}")
    scale = longest / max(width, height)
    root.set("width", f"{max(1, min(longest, round(width * scale)))}")
    root.set("height", f"{max(1, min(longest, round(height * scale)))}")


def _box_size(box: str | None) -> tuple[float | None, float | None]:
    try:
        _x, _y, width, height = (float(one) for one in (box or "").replace(",", " ").split())
    except ValueError:
        return None, None
    return (width, height) if _usable(width) and _usable(height) else (None, None)


_UNITS = {
    "": 1.0,
    "px": 1.0,
    "pt": 4 / 3,
    "pc": 16.0,
    "in": 96.0,
    "cm": 96 / 2.54,
    "mm": 96 / 25.4,
    "q": 96 / 101.6,
    "em": 16.0,
    "ex": 8.0,
}

_LONGEST_LENGTH = 64


def _length(value: str | None) -> float | None:
    if value is None or len(value) > _LONGEST_LENGTH:
        return None
    found = _NUMBER.fullmatch(value.strip())
    if found is None or found.group(2).lower() not in _UNITS:
        return None
    length = float(found.group(1)) * _UNITS[found.group(2).lower()]
    return length if _usable(length) else None


def _usable(length: float) -> bool:
    return math.isfinite(length) and length > 0


def _mean_lightness(png: bytes) -> float | None:
    width, _height, rows = _rgba_rows(png)
    weight = 0.0
    total = 0.0
    for row in rows:
        for x in range(0, width * 4, 4):
            alpha = row[x + 3] / 255
            if alpha:
                red, green, blue = row[x] / 255, row[x + 1] / 255, row[x + 2] / 255
                total += alpha * (0.2126 * red + 0.7152 * green + 0.0722 * blue)
                weight += alpha
    return None if weight == 0 else total / weight


def _rgba_rows(png: bytes) -> tuple[int, int, list[bytes]]:
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise SvgRefused("the renderer answered with no picture")
    at, width, height, packed = 8, 0, 0, bytearray()
    while at + 8 <= len(png):
        (size,) = struct.unpack(">I", png[at : at + 4])
        kind, body = png[at + 4 : at + 8], png[at + 8 : at + 8 + size]
        if kind == b"IHDR":
            width, height, depth, colour, _c, _f, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or colour != 6 or interlace != 0:
                raise SvgRefused("the renderer answered with an unexpected picture")
        elif kind == b"IDAT":
            packed += body
        at += 12 + size
    data = zlib.decompress(bytes(packed))
    stride = width * 4
    rows: list[bytes] = []
    previous = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        filtering, line = data[start], bytearray(data[start + 1 : start + 1 + stride])
        _unfilter(filtering, line, previous, stride)
        rows.append(bytes(line))
        previous = line
    return width, height, rows


def _unfilter(filtering: int, line: bytearray, previous: bytearray, stride: int) -> None:
    for x in range(stride):
        left = line[x - 4] if x >= 4 else 0
        up = previous[x]
        corner = previous[x - 4] if x >= 4 else 0
        if filtering == 1:
            line[x] = (line[x] + left) & 0xFF
        elif filtering == 2:
            line[x] = (line[x] + up) & 0xFF
        elif filtering == 3:
            line[x] = (line[x] + (left + up) // 2) & 0xFF
        elif filtering == 4:
            guess = left + up - corner
            near = min(
                (abs(guess - left), 0, left),
                (abs(guess - up), 1, up),
                (abs(guess - corner), 2, corner),
            )
            line[x] = (line[x] + near[2]) & 0xFF
