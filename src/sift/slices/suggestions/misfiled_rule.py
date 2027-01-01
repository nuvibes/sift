# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from sift.slices.suggestions.naming import fold

SHARED_WORD = 4

WRITTEN_INSIDE = 6

_NOT_A_LETTER = re.compile(r"[\W_]+")


def squashed(text: str) -> str:
    return _NOT_A_LETTER.sub("", fold(text))


def account_shaped(name: str) -> bool:
    return name == name.lower()


def same_person_written(person_names: Iterable[str], chain: Sequence[str]) -> bool:
    parts = [fold(part).split() for part in chain]
    squashed_parts = [squashed(part) for part in chain]
    for name in person_names:
        hers = fold(name).split()
        for words in parts:
            if not words:
                continue
            shorter = set(words) <= set(hers) and any(len(one) >= SHARED_WORD for one in words)
            family = len(words[-1]) >= SHARED_WORD and words[-1] in hers[1:]
            if shorter or family:
                return True
        whole = squashed(name)
        if len(whole) >= WRITTEN_INSIDE and any(whole in part for part in squashed_parts):
            return True
    return False


def written_inside(name: str, spellings: Iterable[str]) -> bool:
    inside = squashed(name)
    return any(
        len(whole) >= WRITTEN_INSIDE and whole in inside for whole in map(squashed, spellings)
    )


@dataclass(frozen=True, slots=True)
class FolderClaim:
    place: tuple[str, str]
    names: tuple[str, ...]
    named_by: frozenset[str]
    chain: tuple[str, ...]


def misfiled(claim: FolderClaim, person_id: str, person_names: Collection[str]) -> bool:
    if not claim.names or person_id in claim.named_by:
        return False
    return not same_person_written(person_names, claim.chain)


@dataclass(frozen=True, slots=True)
class Weighed:
    remove: tuple[str, ...]
    face_on_file: int
    face_in_archive: int
    right_copy: int


def weigh(
    files: Sequence[str],
    *,
    with_face: Collection[str],
    archives_of: dict[str, set[tuple[str, str]]],
    archives_with_face: Collection[tuple[str, str]],
    right_copy: Collection[str],
) -> Weighed:
    remove: list[str] = []
    on_file = in_archive = elsewhere = 0
    faced = set(archives_with_face)
    for asset_id in files:
        if asset_id in with_face:
            on_file += 1
        elif archives_of.get(asset_id, set()) & faced:
            in_archive += 1
        elif asset_id in right_copy:
            elsewhere += 1
        else:
            remove.append(asset_id)
    return Weighed(
        remove=tuple(remove), face_on_file=on_file, face_in_archive=in_archive, right_copy=elsewhere
    )
