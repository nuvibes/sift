# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from sift.kernel.access import ConcealerType, Effect, ObjectType
from sift.kernel.selections import SelectionAsked
from sift.kernel.wire import Wire

_ObjectId = Field(default=None, max_length=64)
_UserId = Field(min_length=1, max_length=64)


class GrantWrite(Wire):
    """One share or restrict, made or taken back."""

    object_type: ObjectType
    object_id: str | None = _ObjectId
    subject_user_id: str = _UserId
    effect: Effect


MAX_SHARED_AT_ONCE = 500


class SharedThing(Wire):
    """One thing of a selection, as a grant names it."""

    object_type: ObjectType
    object_id: str | None = _ObjectId


class ThingsAsked(Wire):
    """The things a Share sheet is open on."""

    things: list[SharedThing] = Field(min_length=1, max_length=MAX_SHARED_AT_ONCE)


class SelectionGrantWrite(Wire):
    """One share or restrict of many things, made or taken back: a list of them, or every file of
    a selection Sift keeps."""

    things: list[SharedThing] = Field(default=[], max_length=MAX_SHARED_AT_ONCE)
    selection: SelectionAsked | None = None
    subject_user_id: str = _UserId
    effect: Effect

    @model_validator(mode="after")
    def _one_of_them(self) -> Self:
        if bool(self.things) == (self.selection is not None):
            raise ValueError("name some things or a selection, and not both")
        return self


class SelectionGrantStarted(Wire):
    """The reply to a share or restrict of many things."""

    job_id: str | None = None


class GroupName(Wire):
    """A group of guests, as a grant names the one that gives it."""

    group_id: str
    name: str


class GrantResponse(Wire):
    """One grant as the panel draws it."""

    subject_user_id: str
    username: str
    effect: Effect
    created_at: int
    direct: bool
    through: list[GroupName]


class GrantsNow(Wire):
    """Who a thing is shared with, or restricted from, once a press on it is made."""

    grants: list[GrantResponse]
    job_id: str | None = None


class GroupThingResponse(Wire):
    """One thing a group was given: no id, name or place where the caller's Hidden holds it."""

    kind: ObjectType
    id: str | None
    name: str | None
    place: str | None
    effect: Effect
    guest: str | None = None


class GroupThingsResponse(Wire):
    """A page of what a group was given, or of who would lose what were it removed."""

    total: int
    items: list[GroupThingResponse]


class GroupResponse(Wire):
    """One group of guests: how many are in it and how many things it was given."""

    id: str
    name: str
    members: int
    things: int
    only: GroupThingResponse | None = None


class GroupMemberResponse(Wire):
    user_id: str
    username: str


class GroupDetailResponse(Wire):
    """One group with its guests, and what removing it would take from them."""

    id: str
    name: str
    things: int
    members: list[GroupMemberResponse]
    losing_guests: int
    losing_things: int


class GroupMembersNow(GroupDetailResponse):
    """One group once a guest was put in it or taken out."""

    job_id: str | None = None


class GroupGone(Wire):
    """A group is deleted; the task taking what is left of its guests' files, where many were."""

    job_id: str | None = None


class GroupWrite(Wire):
    name: str = Field(min_length=1, max_length=60)


class GroupMembersWrite(Wire):
    user_ids: list[str] = Field(min_length=1, max_length=200)


class GroupGrantWrite(Wire):
    """One share or restrict for a group, made or taken back."""

    group_id: str = _UserId
    object_type: ObjectType
    object_id: str | None = _ObjectId
    effect: Effect


class GroupSelectionWrite(Wire):
    """One share or restrict of several things for a group, made or taken back."""

    group_id: str = _UserId
    things: list[SharedThing] = Field(min_length=1, max_length=MAX_SHARED_AT_ONCE)
    effect: Effect


class GroupGrantResponse(Wire):
    """One group a thing is shared with or kept from, and how many guests that is."""

    group_id: str
    name: str
    effect: Effect
    members: int


class SharePanel(Wire):
    """Everybody a thing is shared with or kept from: guests, and groups of them."""

    grants: list[GrantResponse]
    groups: list[GroupGrantResponse]


class SharePanelNow(SharePanel):
    """The panel once a press on a group is made."""

    job_id: str | None = None


class CarriedResponse(Wire):
    """The place a file left, where Sift kept its restrict or hide; `id` is null once it is gone."""

    kind: Literal["folder", "root"] | None
    id: str | None
    name: str | None


class GrantSourceResponse(Wire):
    """One grant that reaches this thing, and what it was made on."""

    subject_user_id: str
    username: str
    effect: Effect
    source_type: ObjectType
    source_id: str | None
    source_name: str | None
    here: bool
    decides: bool
    carried: CarriedResponse | None = None


class VaultSourceResponse(Wire):
    """One thing the caller has hidden that is concealing this, and what to call it."""

    source_type: ConcealerType
    source_id: str | None
    source_name: str | None
    here: bool
    carried: CarriedResponse | None = None


class ShareableUserResponse(Wire):
    """A user the share control can offer."""

    id: str
    username: str
    role: str
    disabled: bool


class GrantedKind(Wire):
    """How many things of one kind are shared with one User, and how many are restricted."""

    kind: ObjectType
    shared: int
    restricted: int


class GrantedReport(Wire):
    """What one User has been granted, by kind, and how many files that comes to."""

    user_id: str
    username: str
    role: str
    files: int
    hidden_files: int
    kinds: list[GrantedKind]


class GrantedThingResponse(Wire):
    """One thing shared with, or restricted for, one User, and what they can see of it. No id,
    name, `within` or `place` where the admin asking has it in a locked Hidden."""

    id: str | None
    name: str | None
    within: str | None
    place: str | None
    created_at: int
    files: int
    hidden_files: int
    hidden: bool
    restricted: bool
    direct: bool
    through: list[str]


class GrantedThings(Wire):
    """One page of one kind's things for one User, newest grant first."""

    items: list[GrantedThingResponse]
