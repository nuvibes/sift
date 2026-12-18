# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which folder-given names sit under a folder named for somebody else, and which of those stay.

Misfiled: the folder names somebody who is not this person, by name or alias. Left alone as the
same person written differently: a folder name that is a shorter form of hers, one whose family
name is in hers, and one with her name written inside it. A folder named like an account names
only the people written inside it (`misfiled_places`). Kept, in this order: her face on the file,
her face elsewhere in its archive, a copy of the file where the name is right.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from sift.slices.suggestions.naming import fold

#: A word this short is a particle or an initial ("the", "a"), not a name.
SHARED_WORD = 4

#: A name found inside a folder name counts from this many letters.
WRITTEN_INSIDE = 6

_NOT_A_LETTER = re.compile(r"[\W_]+")


def squashed(text: str) -> str:
    """Only the letters and digits, folded."""
    return _NOT_A_LETTER.sub("", fold(text))


def account_shaped(name: str) -> bool:
    """A name written with no capital letter, which reads as an account name, not a person's."""
    return name == name.lower()


def same_person_written(person_names: Iterable[str], chain: Sequence[str]) -> bool:
    """Whether a folder on the way down names this person in another spelling (see the module)."""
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
    """Whether one of these spellings, long enough to count, is written inside `name`."""
    inside = squashed(name)
    return any(
        len(whole) >= WRITTEN_INSIDE and whole in inside for whole in map(squashed, spellings)
    )


@dataclass(frozen=True, slots=True)
class FolderClaim:
    """What one folder's name says, as the folder pass reads it."""

    #: `(root_id, rel_path)` of the folder the reading is about.
    place: tuple[str, str]
    names: tuple[str, ...]
    named_by: frozenset[str]
    #: The folder names from the top down to that folder.
    chain: tuple[str, ...]


def misfiled(claim: FolderClaim, person_id: str, person_names: Collection[str]) -> bool:
    """Whether a name this folder gave `person_id` was given under somebody else's folder."""
    if not claim.names or person_id in claim.named_by:
        return False
    return not same_person_written(person_names, claim.chain)


@dataclass(frozen=True, slots=True)
class Weighed:
    """Misfiled names split into those taken off and those kept, by the first reason that keeps."""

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
    """Split misfiled names into those that go and those kept, file by file, in the module's order."""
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
