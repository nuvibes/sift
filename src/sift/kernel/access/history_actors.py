# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access.history_line import Actor
from sift.kernel.access.sentences import SIFT, Username
from sift.kernel.access.sentences import sift_from as _sift_from
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row, in_clause


@dataclass(frozen=True, slots=True)
class _Who:
    viewer: Viewer
    names: Mapping[str, str]

    def of(self, user_id: str | None) -> tuple[Actor, str | None]:
        if user_id is None:
            return Actor.SOMEBODY, None
        if user_id == self.viewer.id:
            return Actor.YOU, None
        name = self.names.get(user_id) if self.viewer.is_admin else None
        return Actor.ANOTHER_USER, None if name is None else Username(name, user_id)


MADE_BY_BOX = "SELECT name AS name FROM stash_boxes WHERE id = ?"


async def made_by(
    database: Database, viewer: Viewer, row: Row, *, boxes: bool
) -> tuple[Actor, str | None]:
    kind = row["created_by_kind"]
    if kind == "user":
        maker = None if row["created_by_user_id"] is None else str(row["created_by_user_id"])
        names = await _names_of(database, [] if maker is None else [maker])
        return _Who(viewer=viewer, names=names).of(maker)
    if kind == "box":
        box = row["created_by_box_id"] if boxes else None
        found = None if box is None else await database.fetch_one(MADE_BY_BOX, (str(box),))
        return Actor.STASH_BOX, None if found is None else str(found["name"]) or None
    if kind == "sift":
        return Actor.SIFT, _sift_from(row["created_by_via"])
    return Actor.SOMEBODY, None


def actor_of_source(source: str | None, box: str | None = None) -> tuple[Actor, str | None]:
    if source is None:
        return Actor.SOMEBODY, None
    if source == "stash_box":
        return Actor.STASH_BOX, box
    return Actor.SIFT, SIFT


def _actor_name_of_source(source: str | None) -> str | None:
    return _sift_from(source) if actor_of_source(source)[0] is Actor.SIFT else None


def _via_of_source(source: str | None) -> str | None:
    if source == "stash_box":
        return "stash"
    if source == "folder":
        return "folder"
    if source == "filename":
        return "filename"
    if source == "metadata":
        return "metadata"
    if source == "watermark":
        return "watermark"
    return None


async def _names_of(database: Database, user_ids: Sequence[str]) -> dict[str, str]:
    wanted = sorted({one for one in user_ids if one})
    if not wanted:
        return {}
    statement, bound = in_clause("SELECT id, username FROM users WHERE id IN (?*)", wanted)
    rows = await database.fetch_all(statement, bound)
    return {str(row["id"]): str(row["username"]) for row in rows}


def _actor_of_act(
    kind: str | None, actor_id: str | None, user_id: str | None, who: _Who
) -> tuple[Actor, str | None]:
    if kind is None and user_id is not None:
        return who.of(user_id)
    if kind == "user":
        return who.of(actor_id or user_id)
    if kind == "box":
        return Actor.STASH_BOX, None
    return Actor.SIFT, _sift_from(actor_id)
