# SPDX-License-Identifier: AGPL-3.0-or-later
"""The arithmetic of grouping and re-matching the unnamed faces, run beside the server, away from
the requests: each step takes every unnamed face's description as one block, a row per face
(`sift.kernel.ml.steps`), and answers arrays. Nothing here reads the library or a setting."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from sift.kernel.ml.steps import Infer
from sift.slices.faces import clustering, matching


def middle(block: np.ndarray) -> np.ndarray:
    """The middle of some descriptions at unit length, to the last bit as `tracking.centroid` has
    it: rows added in turn in float64, squares added by Python's `sum`, each value divided by the
    length. As four-byte floats, as a middle is stored and compared."""
    total = np.zeros(block.shape[1], dtype=np.float64)
    for row in block:
        total += row
    values = total.tolist()
    length = sum(value * value for value in values) ** 0.5
    if length == 0:
        return np.asarray(values, dtype="<f4")
    return np.asarray([value / length for value in values], dtype="<f4")


def grouped(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    """Pile up the faces of `picture` (a row per face) and carry the old piles' identities.
    `previous` holds the old piles' middles; `smallest` is the fewest faces a pile shown holds.
    Answers `members` (every pile's face rows in turn), `sizes` (rows per pile), `middles` (a row
    per pile) and `carried` (pairs of pile and old pile positions keeping the old identity)."""
    vectors = np.asarray(picture, dtype=np.float32)
    width = vectors.shape[1] if vectors.ndim == 2 else 0
    smallest = int(params["smallest"])
    piles = [members for members in clustering.pile_up(vectors) if len(members) >= smallest]
    middles = np.zeros((len(piles), width), dtype="<f4")
    for position, members in enumerate(piles):
        middles[position] = middle(vectors[np.asarray(members, dtype=np.intp)])
    previous = np.asarray(params["previous"], dtype=np.float32)
    carried = clustering.carry_identities(previous, middles)
    return {
        "members": np.asarray([one for members in piles for one in members], dtype=np.int64),
        "sizes": np.asarray([len(members) for members in piles], dtype=np.int64),
        "middles": middles,
        "carried": np.asarray(sorted(carried.items()), dtype=np.int64).reshape(-1, 2),
    }


def matched(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    """Each face of `picture` against the gallery (`people` naming its `vectors`), by
    `matching.best_match`, with `rejected` (face row, people refused) pairs and nobody under
    `floor`. Answers `best`, the matched person's gallery row or -1, and `confidence`."""
    faces = np.asarray(picture, dtype=np.float32)
    gallery = matching.Gallery(
        people=tuple(str(one) for one in params["people"]),
        vectors=np.asarray(params["vectors"], dtype=np.float32),
    )
    refused: dict[int, Sequence[str]] = {int(row): people for row, people in params["rejected"]}
    row_of = {person: row for row, person in enumerate(gallery.people)}
    floor = float(params["floor"])
    best = np.full(len(faces), -1, dtype=np.int64)
    confidence = np.zeros(len(faces), dtype=np.float64)
    for row, vector in enumerate(faces):
        match = matching.best_match(
            tuple(vector.tolist()), gallery, rejected=refused.get(row, ()), floor=floor
        )
        if match is None:
            continue
        # A row of the person matched: the answer names her, not which of her rows won.
        best[row] = row_of[match.person_id]
        confidence[row] = match.confidence
    return {"best": best, "confidence": confidence}
