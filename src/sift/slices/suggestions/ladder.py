# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from sift.kernel.attribution import FolderFaces
from sift.slices.suggestions.naming import Reading

DOMINANT_SHARE = 0.6

DOMINANT_SHARE_WITH_A_LEAD = 0.5

DOMINANT_LEAD = 10

DOMINANT_FLOOR = 3


class Action(StrEnum):
    ATTRIBUTE = "attribute"

    OFFER = "offer"

    WAIT = "wait"

    NOTHING = "nothing"


class Evidence(StrEnum):
    NAMED_GROUP = "named_group"
    KNOWN_NAME = "known_name"
    FACE_GROUP = "face_group"
    FILENAMES = "filenames"
    USERNAME_FOLDER = "username_folder"
    KNOWN_IN_FILENAMES = "known_in_filenames"

    BY_HAND = "by_hand"

    NAME_ONLY = "name_only"


@dataclass(frozen=True, slots=True)
class Verdict:
    action: Action = Action.NOTHING
    evidence: Evidence | None = None

    person_id: str | None = None

    name: str = ""

    group_id: str | None = None


def dominant(counts: Mapping[str, int], *, with_faces: int) -> str | None:
    if with_faces <= 0 or not counts:
        return None
    leader, seen = max(counts.items(), key=lambda pair: (pair[1], pair[0]))
    if seen < DOMINANT_FLOOR:
        return None
    runner_up = sorted(counts.values(), reverse=True)[1] if len(counts) > 1 else 0
    alone = seen >= with_faces * DOMINANT_SHARE
    led = seen >= with_faces * DOMINANT_SHARE_WITH_A_LEAD and seen >= DOMINANT_LEAD * runner_up
    if not (alone or led):
        return None
    if sum(1 for count in counts.values() if count == seen) > 1:
        return None
    return leader


def decide(
    reading: Reading,
    faces: FolderFaces,
    *,
    files: int,
    named_by: Sequence[str],
    looking: bool,
    rejected: bool,
    owned_inside: Collection[str] = (),
    by_name_only: bool = False,
) -> Verdict:
    already_named = None if by_name_only else dominant(faces.named, with_faces=faces.with_faces)
    named_otherwise = bool(reading.name) and not rejected and already_named not in named_by
    if (
        already_named is not None
        and not named_otherwise
        and not set(owned_inside) - {already_named}
    ):
        return Verdict(
            action=Action.ATTRIBUTE, evidence=Evidence.NAMED_GROUP, person_id=already_named
        )

    if not reading.name or rejected:
        return Verdict()

    if len(named_by) == 1:
        return Verdict(
            action=Action.ATTRIBUTE,
            evidence=Evidence.KNOWN_NAME,
            person_id=named_by[0],
            name=reading.name,
        )
    if len(named_by) > 1:
        return Verdict()

    group = dominant(faces.piles, with_faces=faces.with_faces)
    if group is not None:
        return Verdict(
            action=Action.OFFER,
            evidence=Evidence.FACE_GROUP,
            name=reading.name,
            group_id=group,
        )

    if not looking:
        return Verdict(action=Action.OFFER, evidence=Evidence.NAME_ONLY, name=reading.name)
    if faces.looked_at < files:
        return Verdict(action=Action.WAIT)
    if faces.with_faces == 0:
        return Verdict(action=Action.OFFER, evidence=Evidence.NAME_ONLY, name=reading.name)

    return Verdict()
