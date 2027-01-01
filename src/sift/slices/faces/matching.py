# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from sift.slices.faces import tuning
from sift.slices.faces.clustering import agglomerate
from sift.slices.faces.models import Attribution, Match, Origin, Reference, Vector

_BLOCK = 1024


@dataclass(frozen=True, slots=True)
class AlikePair:
    person_id: str
    other_person_id: str
    likeness: float


@dataclass(frozen=True, slots=True)
class Gallery:
    people: tuple[str, ...]
    vectors: np.ndarray
    starters_only: frozenset[str] = frozenset()
    look_alikes: frozenset[str] = frozenset()
    alike_pairs: tuple[AlikePair, ...] = ()

    def __len__(self) -> int:
        return len(self.people)


def describe(references: Sequence[Reference], *, groups: int = tuning.MATCH_GROUPS) -> list[Vector]:
    return describe_vectors([reference.vector for reference in references], groups=groups)


def describe_vectors(vectors: Sequence[Vector] | np.ndarray, *, groups: int) -> list[Vector]:
    if len(vectors) == 0:
        return []
    if groups <= 1:
        return [_blend(vectors)]
    clustered = agglomerate(
        vectors, join_above=tuning.PILE_JOIN, most=min(groups, tuning.MAX_MATCH_GROUPS)
    )
    return [_blend([vectors[index] for index in members]) for members in clustered]


def _blend(vectors: Sequence[Vector] | np.ndarray) -> Vector:
    stacked = np.asarray(vectors, dtype=np.float32)
    middle = stacked.mean(axis=0)
    length = float(np.linalg.norm(middle))
    if length > 0:
        middle = middle / length
    return tuple(middle.tolist())


def build_gallery(
    by_person: Mapping[str, Sequence[Reference]], *, groups: int = tuning.MATCH_GROUPS
) -> Gallery:
    people: list[str] = []
    rows: list[Vector] = []
    starters: set[str] = set()
    for person_id, references in sorted(by_person.items()):
        if references and all(one.origin is Origin.SEED for one in references):
            starters.add(person_id)
        for description in describe(references, groups=groups):
            people.append(person_id)
            rows.append(description)
    if not rows:
        return Gallery(people=(), vectors=np.zeros((0, 0), dtype=np.float32))
    return Gallery(
        people=tuple(people),
        vectors=np.asarray(rows, dtype=np.float32),
        starters_only=frozenset(starters),
    )


def build_gallery_rows(
    rows: Sequence[tuple[str, str, bytes]], *, groups: int = tuning.MATCH_GROUPS
) -> Gallery:
    if not rows:
        return Gallery(people=(), vectors=np.zeros((0, 0), dtype=np.float32))
    matrix = np.frombuffer(b"".join(blob for _, _, blob in rows), dtype="<f4").reshape(
        len(rows), -1
    )
    members: dict[str, list[int]] = {}
    for at, (person_id, _origin, _blob) in enumerate(rows):
        members.setdefault(person_id, []).append(at)
    people: list[str] = []
    described: list[Vector] = []
    starters: set[str] = set()
    for person_id in sorted(members):
        where = members[person_id]
        if all(rows[at][1] == Origin.SEED.value for at in where):
            starters.add(person_id)
        for description in describe_vectors(matrix[where], groups=groups):
            people.append(person_id)
            described.append(description)
    return Gallery(
        people=tuple(people),
        vectors=np.asarray(described, dtype=np.float32),
        starters_only=frozenset(starters),
    )


def folded(
    rows: Sequence[tuple[str, str, bytes]], going: Mapping[str, str]
) -> list[tuple[str, str, bytes]]:
    if not going:
        return list(rows)
    kept = [(going.get(person, person), origin, blob) for person, origin, blob in rows]
    known = {person for person, origin, _blob in kept if origin != Origin.SEED.value}
    return [row for row in kept if row[0] and (row[1] != Origin.SEED.value or row[0] not in known)]


@dataclass(frozen=True, slots=True)
class PersonBlock:
    vectors: np.ndarray
    starters_only: bool
    own: int


def gallery_blocks(
    rows: Sequence[tuple[str, str, bytes]], *, groups: int = tuning.MATCH_GROUPS
) -> dict[str, PersonBlock]:
    built = build_gallery_rows(rows, groups=groups)
    own: dict[str, int] = {}
    for person_id, origin, _blob in rows:
        own[person_id] = own.get(person_id, 0) + (origin != Origin.SEED.value)
    at: dict[str, list[int]] = {}
    for index, person_id in enumerate(built.people):
        at.setdefault(person_id, []).append(index)
    return {
        person_id: PersonBlock(
            vectors=built.vectors[where],
            starters_only=person_id in built.starters_only,
            own=own[person_id],
        )
        for person_id, where in at.items()
    }


def alike_pairs(people: Sequence[str], vectors: np.ndarray) -> tuple[AlikePair, ...]:
    if len(people) == 0:
        return ()
    who = np.unique(np.asarray(people), return_inverse=True)[1]
    found: dict[tuple[str, str], float] = {}
    for start in range(0, len(people), _BLOCK):
        scores = vectors[start : start + _BLOCK] @ vectors.T
        near = scores >= tuning.LOOK_ALIKE
        near &= who[start : start + _BLOCK, None] < who[None, :]
        for place in np.flatnonzero(near):
            row, column = divmod(int(place), len(people))
            pair = (people[start + row], people[column])
            found[pair] = max(found.get(pair, -1.0), float(scores[row, column]))
    return tuple(
        AlikePair(one, other, likeness)
        for (one, other), likeness in sorted(found.items(), key=lambda pair: (-pair[1], pair[0]))
    )


def look_alikes(pairs: Sequence[AlikePair]) -> frozenset[str]:
    return frozenset(one for pair in pairs for one in (pair.person_id, pair.other_person_id))


def assembled(blocks: Mapping[str, PersonBlock]) -> tuple[Gallery, dict[str, int]]:
    order = sorted(blocks)
    if not order:
        return Gallery(people=(), vectors=np.zeros((0, 0), dtype=np.float32)), {}
    people = tuple(person for person in order for _ in range(len(blocks[person].vectors)))
    vectors = np.concatenate([blocks[person].vectors for person in order])
    pairs = alike_pairs(people, vectors)
    gallery = Gallery(
        people=people,
        vectors=vectors,
        starters_only=frozenset(person for person in order if blocks[person].starters_only),
        look_alikes=look_alikes(pairs),
        alike_pairs=pairs,
    )
    return gallery, {person: blocks[person].own for person in order if blocks[person].own}


def best_match(
    vector: Vector,
    gallery: Gallery,
    *,
    rejected: Iterable[str] = (),
    floor: float = tuning.SUGGEST_CONFIDENCE,
) -> Match | None:
    if len(gallery) == 0 or not vector:
        return None
    scores = gallery.vectors @ np.asarray(vector, dtype=np.float32)

    excluded = set(rejected)
    if excluded:
        keep = np.array([person not in excluded for person in gallery.people], dtype=bool)
        if not keep.any():
            return None
        scores = np.where(keep, scores, -2.0)

    best = int(scores.argmax())
    confidence = float(scores[best])
    if confidence < floor:
        return None
    return Match(person_id=gallery.people[best], confidence=confidence)


def rows_by_person(gallery: Gallery) -> dict[str, np.ndarray]:
    rows: dict[str, list[int]] = {}
    for index, person_id in enumerate(gallery.people):
        rows.setdefault(person_id, []).append(index)
    return {person_id: np.asarray(found, dtype=np.intp) for person_id, found in rows.items()}


def likeness(vector: Vector, gallery: Gallery, rows: np.ndarray | None) -> float | None:
    if rows is None or len(rows) == 0 or not vector:
        return None
    scores = gallery.vectors[rows] @ np.asarray(vector, dtype=np.float32)
    return float(scores.max())


def verdict(
    match: Match | None,
    *,
    attach_above: float = tuning.AUTO_APPLY_CONFIDENCE,
    ask_above: float = tuning.SUGGEST_CONFIDENCE,
) -> Attribution | None:
    if match is None:
        return None
    if attach_above < tuning.ALWAYS_ASK and match.confidence >= attach_above:
        return Attribution.MATCHED
    return Attribution.SUGGESTED if match.confidence >= ask_above else None
