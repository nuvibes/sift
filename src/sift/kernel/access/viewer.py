# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    GUEST = "guest"


class Effect(StrEnum):
    """What a grant does. No row is private, which a share elsewhere can override; RESTRICT never
    can be."""

    SHARE = "share"
    RESTRICT = "restrict"


class ObjectType(StrEnum):
    """What a grant can be attached to. Physical objects nest and inherit; logical ones do not, but
    a network Site reaches its labels."""

    GLOBAL = "global"
    ROOT = "root"
    FOLDER = "folder"
    ITEM = "item"

    TAG = "tag"
    PERSON = "person"
    COLLECTION = "collection"
    SITE = "site"
    PHOTO_SET = "photo_set"
    SONG = "song"


class ConcealerType(StrEnum):
    """What kind of thing is hiding something: what a hide can attach to, which is not what a grant
    can name."""

    ROOT = "root"
    FOLDER = "folder"
    ITEM = "item"

    TAG = "tag"
    PERSON = "person"
    COLLECTION = "collection"
    SITE = "site"
    PHOTO_SET = "photo_set"
    SONG = "song"


PHYSICAL_TYPES = frozenset({ObjectType.GLOBAL, ObjectType.ROOT, ObjectType.FOLDER, ObjectType.ITEM})
LOGICAL_TYPES = frozenset(
    {
        ObjectType.TAG,
        ObjectType.PERSON,
        ObjectType.COLLECTION,
        ObjectType.SITE,
        ObjectType.PHOTO_SET,
        ObjectType.SONG,
    }
)


class Concealment(StrEnum):
    FULLY_GONE = "fully_gone"
    PLACEHOLDER = "placeholder"


@dataclass(frozen=True, slots=True)
class Viewer:
    id: str
    role: Role
    show_hidden: bool = False
    concealment: Concealment = Concealment.FULLY_GONE

    cache_stamp: int = 0

    @property
    def is_admin(self) -> bool:
        return self.role is Role.ADMIN


def reveals_existence(viewer: Viewer) -> bool:
    return viewer.show_hidden or viewer.concealment is Concealment.PLACEHOLDER
