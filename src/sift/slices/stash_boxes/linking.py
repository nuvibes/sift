# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from sift.kernel.access.catalog import (
    EnrichmentRun,
    EntityMaker,
    mark_pmv_creator,
)
from sift.kernel.access.catalog import (
    enrichment_of as enrichment_of_subject,
)
from sift.kernel.access.catalog import (
    made_by as maker_of_entity,
)
from sift.kernel.access.catalog import (
    record_enrichment_on as write_enrichment_run_on,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.db import point_read
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.log import get_logger
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.vocabulary import Subject as DecisionSubject
from sift.slices.stash_boxes.adapter import (
    EXACT as EXACT,
)
from sift.slices.stash_boxes.adapter import (
    StashBoxUnreachable,
    as_json,
    from_json,
)
from sift.slices.stash_boxes.asking import AskingBoxes
from sift.slices.stash_boxes.configured import _ONE, _TABLES, Linked

log = get_logger(__name__)


_NAMED_SUBJECT: Mapping[Subject, str] = {
    Subject.PERSON: "SELECT rtrim(name) AS name FROM people WHERE id = ?",
    Subject.SITE: "SELECT rtrim(name) AS name FROM sites WHERE id = ?",
    Subject.TAG: "SELECT name FROM tags WHERE id = ?",
}

_BOX_NAME = "SELECT name FROM stash_boxes WHERE id = ?"


def _as_applied(applied: Mapping[str, int] | Sequence[str]) -> dict[str, int] | list[str]:
    return dict(applied) if isinstance(applied, Mapping) else list(applied)


_FIELDS_GIVEN = point_read(
    "stash_boxes.fields_given",
    "SELECT CASE json_type(r.applied) WHEN 'array' THEN j.value ELSE j.key END AS key,"
    " r.box_id AS box_id FROM enrichment_runs r, json_each(r.applied) j"
    " WHERE r.subject = ? AND r.local_id = ? AND r.applied IS NOT NULL AND json_valid(r.applied)"
    " ORDER BY r.at DESC, r.id DESC",
)

_CLEAR_UNDECIDED = "DELETE FROM stash_box_undecided WHERE subject = ? AND local_id = ?"
_LINKED_PEOPLE = (
    "SELECT person_id AS local_id, box_id, payload, fetched_at FROM person_stash_box_links"
)

_LINKED_SITES = "SELECT site_id AS local_id, box_id, payload, fetched_at FROM site_stash_box_links"

_LINKED_TAGS = "SELECT tag_id AS local_id, box_id, payload, fetched_at FROM tag_stash_box_links"

_LINKED_OF: Mapping[Subject, str] = {
    Subject.PERSON: _LINKED_PEOPLE,
    Subject.SITE: _LINKED_SITES,
    Subject.TAG: _LINKED_TAGS,
}

_ANY_LINK = (
    "SELECT 1 FROM person_stash_box_links"
    " UNION ALL SELECT 1 FROM site_stash_box_links"
    " UNION ALL SELECT 1 FROM tag_stash_box_links LIMIT 1"
)


class LinkingBoxes(AskingBoxes):
    async def link(
        self,
        subject: Subject,
        local_id: str,
        box_id: str,
        remote_id: str,
        master_key: bytes | None,
    ) -> Linked | None:
        table = _TABLES.get(subject)
        if table is None:
            raise ValueError(f"a stash-box cannot be linked to a {subject.value}")
        box = await self._unsealed(box_id, master_key)
        if box is None:
            log.info("stashbox.link.failed", box_id=box_id, subject=subject.value, why="sealed")
            row = await self._db.fetch_one(_ONE, (box_id,))
            named = str(row["name"]) if row is not None else "That stash-box"
            raise StashBoxUnreachable(
                f"{named} couldn't be asked. {await self._sealed_sentence(box_id)}"
            )
        try:
            found = await self._fetched(box, subject, remote_id, about=(subject, local_id))
        except StashBoxUnreachable as failure:
            log.info("stashbox.link.failed", box=box.name, subject=subject.value, why=str(failure))
            raise
        if found is None:
            log.info("stashbox.link.failed", box=box.name, subject=subject.value, why="not known")
            return None
        now = self._now()
        await self._say(
            table.write,
            (local_id, box_id, found.remote_id, as_json([found]), now),
            About.LIBRARY,
        )
        if subject is Subject.PERSON and box.studios_are_people:
            await mark_pmv_creator(self._db, local_id)
        await self._say(_CLEAR_UNDECIDED, (subject.value, local_id), About.LIBRARY)
        log.info("stashbox.linked", box=box.name, subject=subject.value)
        return Linked(box_id, box.name, found.remote_id, found, now)

    async def made_by(self, subject: Subject, local_id: str, viewer: Viewer) -> EntityMaker | None:
        return await maker_of_entity(self._db, viewer, subject.value, local_id)

    async def enrichment_of(self, subject: Subject, local_id: str) -> list[EnrichmentRun]:
        return await enrichment_of_subject(self._db, subject.value, local_id)

    async def record_enrichment(
        self,
        subject: Subject,
        local_id: str,
        box_id: str,
        *,
        automatic: bool,
        applied: Mapping[str, int] | Sequence[str] | None = None,
        pressed_by: str | None = None,
    ) -> None:
        async with telling(
            self._db, whoever_sees(subject.value, local_id), About.LIBRARY
        ) as connection:
            if not await write_enrichment_run_on(
                connection,
                subject.value,
                local_id,
                box_id,
                automatic=automatic,
                at=self._now(),
                applied=applied,
            ):
                return
            named = _NAMED_SUBJECT.get(subject)
            if named is None:
                return
            rows = list(await connection.execute_fetchall(named, (local_id,)))
            boxes = list(await connection.execute_fetchall(_BOX_NAME, (box_id,)))
            await record_event(
                connection,
                actor=(
                    Actor.user(pressed_by)
                    if pressed_by is not None and not automatic
                    else Actor.box(box_id)
                ),
                verb="enriched",
                subject=DecisionSubject(
                    kind=subject.value,
                    id=local_id,
                    name=str(rows[0]["name"]) if rows else None,
                ),
                object=Object(kind="box", id=box_id, name=str(boxes[0]["name"]) if boxes else None),
                payload=None if applied is None else json.dumps(_as_applied(applied)),
            )

    async def fields_given(self, subject: Subject, local_id: str) -> dict[str, str]:
        given: dict[str, str] = {}
        for row in await self._db.fetch_all(_FIELDS_GIVEN, (subject.value, local_id)):
            given.setdefault(str(row["key"]), str(row["box_id"]))
        return given

    async def links_of(self, subject: Subject, local_id: str) -> list[Linked]:
        table = _TABLES.get(subject)
        if table is None:
            return []
        names = {box.id: box.name for box in await self.boxes()}
        out: list[Linked] = []
        for row in await self._db.fetch_all(table.read, (local_id,)):
            records = from_json(str(row["payload"]))
            if not records:
                continue
            box_id = str(row["box_id"])
            out.append(
                Linked(
                    source_id=box_id,
                    source_name=names.get(box_id, box_id),
                    remote_id=str(row["remote_id"]),
                    record=records[0],
                    fetched_at=int(row["fetched_at"]),
                )
            )
        return out

    async def forget_link(self, subject: Subject, local_id: str, box_id: str) -> bool:
        table = _TABLES.get(subject)
        if table is None:
            return False
        if await self._db.fetch_one(table.read_one, (local_id, box_id)) is None:
            return False
        await self._say(table.forget, (local_id, box_id), About.LIBRARY)
        return True

    async def refresh(
        self, subject: Subject, local_id: str, box_id: str, master_key: bytes | None
    ) -> Linked | None:
        table = _TABLES.get(subject)
        if table is None:
            return None
        row = await self._db.fetch_one(table.read_one, (local_id, box_id))
        if row is None:
            return None
        return await self.link(subject, local_id, box_id, str(row["remote_id"]), master_key)

    async def linked_people(self, *, with_picture_lists: bool = False) -> list[str]:
        rows = await self._db.fetch_all(
            "SELECT person_id FROM person_stash_box_links "
            "WHERE box_id IN (SELECT id FROM stash_boxes WHERE enabled = 1) "
            "AND (? = 0 OR json_extract(payload, '$[0].pictures') IS NOT NULL) "
            "GROUP BY person_id ORDER BY MIN(fetched_at), person_id",
            (int(with_picture_lists),),
        )
        return [str(row["person_id"]) for row in rows]

    async def any_link(self) -> bool:
        return await self._db.fetch_one(_ANY_LINK) is not None

    async def linked_subjects(self) -> list[tuple[Subject, str, str, FoundRecord]]:
        out: list[tuple[Subject, str, str, FoundRecord]] = []
        for subject, statement in _LINKED_OF.items():
            for row in await self._db.fetch_all(statement):
                records = from_json(str(row["payload"]))
                if records:
                    out.append((subject, str(row["local_id"]), str(row["box_id"]), records[0]))
        return out
