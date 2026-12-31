# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shapes the sharing panel sends and receives."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from sift.kernel.access import ConcealerType, Effect, ObjectType
from sift.kernel.selections import SelectionAsked
from sift.kernel.wire import Wire

# Bounded so nothing absurd reaches a query; absent for the global object, which names nothing.
_ObjectId = Field(default=None, max_length=64)
_UserId = Field(min_length=1, max_length=64)


class GrantWrite(Wire):
    """One share or restrict, made or taken back."""

    object_type: ObjectType
    object_id: str | None = _ObjectId
    subject_user_id: str = _UserId
    effect: Effect


#: The most things one share may name; a larger selection is sent a page at a time.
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

    #: The task a whole selection was handed to, or the files a large press left to take; None
    #: where all was done before this answered.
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
    #: Made to the user themselves; false where only a group gives it.
    direct: bool
    #: Each group the user is in that gives it.
    through: list[GroupName]


class GrantsNow(Wire):
    """Who a thing is shared with, or restricted from, once a press on it is made."""

    grants: list[GrantResponse]
    #: The task taking what is left of the guest's files, where the press left many.
    job_id: str | None = None


class GroupThingResponse(Wire):
    """One thing a group was given: no id, name or place where the caller's Hidden holds it."""

    kind: ObjectType
    id: str | None
    name: str | None
    place: str | None
    effect: Effect
    #: The guest who would lose it were the group removed, where that is what was asked.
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
    #: The one thing it was given, where it was given one.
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
    #: How many guests would lose a shared thing, and how many things, were the group removed.
    losing_guests: int
    losing_things: int


class GroupMembersNow(GroupDetailResponse):
    """One group once a guest was put in it or taken out."""

    #: The task taking what is left of a guest's files, where the press left many.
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

    #: The task taking what is left of the guests' files, where the press left many.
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
    #: A loser (a share beaten by a restrict) is shown but must not read as in force.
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
    #: Their sign-in is turned off, so they see nothing whatever is shared with them.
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
    #: Files they can see with their Hidden shut, and the ones their own hides keep back.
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
    #: Made to the User themselves, and the groups that give it, by name.
    direct: bool
    through: list[str]


class GrantedThings(Wire):
    """One page of one kind's things for one User, newest grant first."""

    items: list[GrantedThingResponse]
