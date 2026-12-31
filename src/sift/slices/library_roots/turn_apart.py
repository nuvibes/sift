# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a browser and ffmpeg turn a photograph apart, read as a scan takes the file in."""

from __future__ import annotations

from functools import partial
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.ingress import IngressResult
from sift.kernel.long_paths import system_path


async def turn_apart(checked: IngressResult) -> bool | None:
    """Whether a browser and ffmpeg turn this JPEG photograph apart, read here from the head of
    the copy the take-in holds so no pass reads it again; None for any other file."""
    # Here, not at the top: nothing at start needs it.
    from sift.kernel import jpeg_turn

    if not jpeg_turn.looked_at(checked.media.mime, str(checked.media.kind)):
        return None
    head = await lanes.read(checked.path, partial(_head_of, checked.path, jpeg_turn.HEAD_BYTES))
    return jpeg_turn.drawn_apart_in(head)


def _head_of(path: Path, size: int) -> bytes:
    with open(system_path(path), "rb") as source:
        return source.read(size)
