# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shapes the sharing panel sends and receives."""

from __future__ import annotations

from pydantic import Field

from sift.kernel.access import ConcealerType, Effect, ObjectType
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


class GrantResponse(Wire):
    """One grant as the panel draws it."""

    subject_user_id: str
    username: str
    effect: Effect
    created_at: int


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


class VaultSourceResponse(Wire):
    """One thing the caller has hidden that is concealing this, and what to call it."""

    source_type: ConcealerType
    source_id: str | None
    source_name: str | None
    here: bool


class ShareableUserResponse(Wire):
    """A user the share control can offer."""

    id: str
    username: str
    role: str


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
    """One thing shared with, or restricted for, one User, and what they can see of it."""

    id: str
    name: str | None
    within: str | None
    place: str | None
    created_at: int
    files: int
    hidden_files: int
    hidden: bool
    restricted: bool


class GrantedThings(Wire):
    """One page of one kind's things for one User, newest grant first."""

    items: list[GrantedThingResponse]
