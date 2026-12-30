# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the photo-set screens send and receive: ids and names, never a path."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from sift.kernel.content.user_state import MAX_RATING, MIN_RATING
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.selections import FilesAsked
from sift.kernel.text import clean_name
from sift.kernel.wire import AdminNote, Wire

MAX_PHOTO_SET_NAME = 120

#: Bounded: the write loop holds the one write lock while it runs.
MAX_BULK_ITEMS = 500


class PhotoSetFilling(Wire):
    """A set still taking in the photos of the folder it was created from: how many are in."""

    done: int
    of: int


class PhotoSetSummary(Wire):
    """One photo set; an unseen cover is reported as none, so it is never published."""

    id: str
    name: str
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    art: str | None = None
    vault: bool = False
    item_count: int = 0
    size_bytes: int | None = None
    o_count: int = 0
    #: How this set came to exist: `manual`, `download` or `folder`, shown on the card.
    origin: str = "manual"
    origin_url: str | None = None
    notes: AdminNote = None
    created_at: int = 0
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    counts: dict[str, int] = Field(default_factory=dict)
    #: Admin only: a grant is a decision about a user, told only to whoever makes them.
    shared: bool = False
    restricted: bool = False
    #: Shared, and every guest it is shared with has sign-in turned off.
    guests_off: bool = False
    locked: bool = False
    #: Admin only, like the press: a set still being filled, so it never reads as finished.
    filling: PhotoSetFilling | None = None


class PhotoSetList(Wire):
    """One page of the Photo Sets wall, and how many there are for whoever asked."""

    items: list[PhotoSetSummary]
    total: int
    limit: int
    offset: int


class PhotoSetWrite(Wire):
    """Creating or renaming a set; concealing is its own request."""

    name: str = Field(min_length=1, max_length=MAX_PHOTO_SET_NAME)

    @field_validator("name")
    @classmethod
    def _tidy(cls, value: str) -> str:
        return clean_name(value, what="a Photo Set's name")


class ItemsWrite(FilesAsked):
    """Pictures to put in or take out, by id."""

    asset_ids: list[str] = Field(default=[], max_length=MAX_BULK_ITEMS)


class ZipChosen(Wire):
    """A ZIP file by the folder that holds it and its name there, which names one file."""

    folder_id: str
    name: str = Field(min_length=1, max_length=255)


class FoldersWrite(Wire):
    """The folders and ZIP files to create a Photo Set from, one set each."""

    folder_ids: list[str] = Field(default=[], max_length=MAX_BULK_ITEMS)
    zips: list[ZipChosen] = Field(default=[], max_length=MAX_BULK_ITEMS)

    @model_validator(mode="after")
    def _some_and_bounded(self) -> FoldersWrite:
        chosen = len(self.folder_ids) + len(self.zips)
        if not 1 <= chosen <= MAX_BULK_ITEMS:
            raise ValueError(f"choose between 1 and {MAX_BULK_ITEMS} folders or ZIP files")
        return self


class SetFromFolder(Wire):
    """One set a press created, and the folder it was created from."""

    id: str
    name: str
    folder_id: str
    #: The ZIP file's name in that folder, where the set was created from one.
    zip: str | None = None
    #: The photos it takes in, and whether they are still being put in behind the press.
    pictures: int = 0
    filling: bool = False


class FolderLeft(Wire):
    """A folder a press created no set from, and why: `already` a set, `no_photos` directly in
    it, or `not_found` (gone, or out of this viewer's reach, said alike)."""

    folder_id: str
    name: str
    why: Literal["already", "no_photos", "not_found"]
    #: Set where it was a ZIP file in that folder; `name` is then the file's name.
    zip: str | None = None


class ZipInFolder(Wire):
    """A ZIP file of pictures directly in a folder, and the Photo Set it is, if it is one."""

    folder_id: str
    name: str
    photo_set_id: str | None = None


class ZipsInFolder(Wire):
    zips: list[ZipInFolder] = Field(default=[])


class SetsFromFolders(Wire):
    """What one press came to, and the receipt that takes back the sets it created."""

    created: list[SetFromFolder] = Field(default=[])
    left: list[FolderLeft] = Field(default=[])
    receipt: str | None = None


class CoverWrite(Wire):
    """The picture the set is drawn as. Null takes the cover off."""

    asset_id: str | None = None
    at_ms: int | None = Field(default=None, ge=0)
    #: Only the upload that is already the cover, to reframe it; never beside `asset_id`.
    upload_id: str | None = None
    frame: CoverFrame | None = None


class NotesWrite(Wire):
    """Free text about the set. Null clears it."""

    notes: str | None = Field(default=None, max_length=4000)


class FavoriteWrite(Wire):
    favorite: bool


class RatingWrite(Wire):
    """Stars, or null to clear them; zero is not a rating."""

    rating: int | None = Field(default=None, ge=MIN_RATING, le=MAX_RATING)


class VaultWrite(Wire):
    vault: bool


class PhotoSetStateView(Wire):
    """What this user thinks of a set, after a write to it."""

    favorite: bool
    rating: int | None = None


class PhotoSetUndone(Wire):
    """What one Undo from a set's History put back, and the words for any part it could not."""

    put_back: int
    of: int
    said: str | None = None


class TagOnPhotoSet(Wire):
    id: str
    name: str


class PhotoSetTagWrite(Wire):
    tag_id: str
    add: bool = True
