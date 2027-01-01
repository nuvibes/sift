# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

from sift.kernel.access import Viewer
from sift.kernel.ledger import Actor

OpinionOn = Literal["person", "site", "tag"]

LinkOn = Literal["person", "site", "tag"]


class Linked(StrEnum):
    LINKED = "linked"
    ALREADY = "already"
    NO_BOX = "no_box"
    NOT_A_SITE = "not_a_site"
    KEPT_LOCAL = "kept_local"
    NOT_ASKED = "not_asked"


Seed = Callable[[Path, Path], Awaitable[None]]


class StashDoors(Protocol):
    async def mark(
        self,
        asset_id: str,
        start_ms: int,
        end_ms: int,
        *,
        name: str | None,
        tag_ids: Sequence[str],
        created_by: str,
    ) -> bool: ...

    async def opinion(
        self,
        kind: OpinionOn,
        entity_id: str,
        user_id: str,
        *,
        favorite: bool,
        rating: int | None,
    ) -> bool: ...

    async def keep_search(self, user_id: str, name: str, query: str) -> bool: ...

    async def link(
        self,
        kind: LinkOn,
        local_id: str,
        endpoint: str,
        remote_id: str,
        master_key: bytes | None,
    ) -> Linked: ...

    async def link_file(
        self, asset_id: str, endpoint: str, remote_id: str, master_key: bytes | None
    ) -> Linked: ...

    async def new_library(self, name: str, actor: Viewer, seed: Seed) -> str: ...

    async def add_to_photo_set(
        self, photo_set_id: str, asset_ids: Sequence[str], *, actor: Actor
    ) -> int | None: ...

    async def make_collection(self, name: str, owner_id: str, *, actor: Actor) -> str | None: ...

    async def add_to_collection(
        self, collection_id: str, asset_ids: Sequence[str], *, actor: Actor
    ) -> int | None: ...

    async def picture(
        self, kind: OpinionOn, entity_id: str, blob: bytes, *, actor: Actor
    ) -> bool: ...
