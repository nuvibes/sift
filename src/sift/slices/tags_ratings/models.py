# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from sift.kernel.content.user_state import MAX_RATING, MIN_RATING
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.reach import FilesAddedStarted
from sift.kernel.selections import FilesAsked
from sift.kernel.text import clean_name
from sift.kernel.wire import ReaderRecord, Wire

MAX_TAG_NAME = 64

MAX_TAG_DESCRIPTION = 2000
MAX_TAG_ALIASES = 50

MAX_BULK_ASSETS = 500

MAX_BULK_TAGS = 50


class CoverWrite(Wire):
    """The still a tag is drawn as, or None to go back to having none."""

    asset_id: str | None = None
    at_ms: int | None = Field(default=None, ge=0)
    upload_id: str | None = None
    frame: CoverFrame | None = None


class TagView(Wire):
    """A tag, and how many assets the person asking can see under it."""

    id: str
    name: str
    asset_count: int = 0
    size_bytes: int | None = None
    o_count: int = 0
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    art: str | None = None
    shared: bool = False
    restricted: bool = False
    guests_off: bool = False
    locked: bool = False
    record: ReaderRecord = None
    hidden: bool = False
    favorite: bool = False
    rating: int | None = None
    pinned: bool = False
    counts: dict[str, int] = Field(default_factory=dict)
    keep_local: bool = False
    keep_from_swaps: bool = False
    parent_id: str | None = None
    parent_name: str | None = None


class TagList(Wire):
    """One page of the Tags wall, and how many there are for whoever asked."""

    items: list[TagView]
    total: int
    limit: int
    offset: int


class VaultWrite(Wire):
    """Put a tag in the vault, or take it back out."""

    vault: bool


class TagWrite(Wire):
    """Creating a tag, or renaming one."""

    name: str = Field(min_length=1, max_length=MAX_TAG_NAME)
    description: str | None = Field(default=None, max_length=MAX_TAG_DESCRIPTION)
    category: str | None = Field(default=None, max_length=MAX_TAG_NAME)
    aliases: list[str] | None = Field(default=None, max_length=MAX_TAG_ALIASES)
    parent: str | None = Field(default=None, max_length=MAX_TAG_NAME)

    @field_validator("name")
    @classmethod
    def _tidy(cls, value: str) -> str:
        return clean_name(value, what="a tag's name")


class TagAssignment(FilesAsked):
    """Which assets, which tags, and whether they are going on or coming off."""

    asset_ids: list[str] = Field(default=[], max_length=MAX_BULK_ASSETS)
    tag_ids: list[str] = Field(default=[], max_length=MAX_BULK_TAGS)
    add: bool = True
    new_name: str | None = Field(default=None, max_length=MAX_TAG_NAME)
    decision_ids: list[str] = Field(default=[], max_length=MAX_BULK_TAGS)

    @field_validator("new_name")
    @classmethod
    def _tidy(cls, value: str | None) -> str | None:
        return None if value is None else clean_name(value, what="a tag's name")

    @model_validator(mode="after")
    def _some_tag(self) -> Self:
        if not self.tag_ids and self.new_name is None:
            raise ValueError("name a tag")
        if self.new_name is not None and (not self.add or self.selection is not None):
            raise ValueError("a new name is put on files named one by one")
        return self


class TagPut(Wire):
    """Which tag a typed name turned out to be."""

    id: str
    name: str
    made: bool


class TagsAssigned(FilesAddedStarted):
    """The reply of `TagAssignment`, with what the Undo of tags put on needs."""

    decision_ids: list[str] = Field(default_factory=list)
    tag: TagPut | None = None


class RatingWrite(Wire):
    """Whole stars, or null to clear; zero is refused so it never sorts as a real rating."""

    rating: int | None = Field(default=None, ge=MIN_RATING, le=MAX_RATING)


O_UP = "up"
O_DOWN = "down"
O_RESET = "reset"


class OCountWrite(Wire):
    """One press of the O mark, one press taken back, or the tally cleared."""

    change: Literal["up", "down", "reset"]


class FavoriteWrite(Wire):
    """The heart, independent of the rating."""

    favorite: bool


class FavoriteMany(FilesAsked):
    """The heart over a whole selection, one target state for all of them."""

    asset_ids: list[str] = Field(default=[], max_length=MAX_BULK_ASSETS)
    favorite: bool


class RatingMany(FilesAsked):
    """One rating across a selection, or null to clear it across all of them."""

    asset_ids: list[str] = Field(default=[], max_length=MAX_BULK_ASSETS)
    rating: int | None = Field(default=None, ge=MIN_RATING, le=MAX_RATING)


class PinMany(FilesAsked):
    """The pin over a whole selection, one target state for all of them."""

    asset_ids: list[str] = Field(default=[], max_length=MAX_BULK_ASSETS)
    pinned: bool


class TagStateView(Wire):
    """One person's opinion of one tag, handed back so an optimistic control can settle."""

    favorite: bool = False
    rating: int | None = None
