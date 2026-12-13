# SPDX-License-Identifier: AGPL-3.0-or-later
"""The watermark read's picture work, as two preparation steps run in the step pool, never in the
server: the finder's inputs from a stacked frame, then the reader's batch from what it found. The
models themselves run in the model process, between the two."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from sift.kernel.ml.steps import Infer, share
from sift.slices.watermarks import read


def _pieces(picture: np.ndarray | Path | None, params: Mapping[str, Any]) -> list[read.Piece]:
    if not isinstance(picture, np.ndarray):
        raise TypeError("the watermark read is handed the decoded frame")
    layout = [(str(name), int(width), int(height)) for name, width, height in params["layout"]]
    return read.pieces_of(picture, layout)


def finder_inputs(
    picture: np.ndarray | Path | None, params: Mapping[str, Any], infer: Infer
) -> dict[str, Any]:
    """Each crop of the stacked frame (`params["layout"]`: name, width and height, top down)
    stretched and fitted for the finder, each left in a block of its own, with the tables that
    stretched it."""
    blobs = []
    tables = []
    for piece in _pieces(picture, params):
        table = read.stretch_tables(piece.pixels)
        tables.append(table)
        blobs.append(share(read.for_detector(read.apply_tables(piece.pixels, table))))
    return {"blobs": blobs, "tables": tables}


def reader_input(
    picture: np.ndarray | Path | None, params: Mapping[str, Any], infer: Infer
) -> dict[str, Any]:
    """The strips the finder found (`params["answers"]`, its answer per crop) cut from the stretched
    crops as one batch for the reader, with each strip's crop; no batch when none is worth
    reading, so a file with no text never loads the reader."""
    taken: list[np.ndarray] = []
    whose: list[str] = []
    pieces = _pieces(picture, params)
    for piece, table, answer in zip(pieces, params["tables"], params["answers"], strict=True):
        # The stretch is per pixel, so a cut of the stretched crop is the stretched cut.
        # The finder answers one map per picture and channel; there is one of each.
        for cut in read.cuts(piece.pixels, np.asarray(answer)[0, 0]):
            taken.append(read.apply_tables(cut, np.asarray(table)))
            whose.append(piece.name)
    if not taken:
        return {"batch": None, "whose": []}
    return {"batch": share(read.for_reader(taken)), "whose": whose}
