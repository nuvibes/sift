# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.access.catalog import (
    kept_local as subject_kept_local,
)
from sift.kernel.access.catalog import (
    kept_local_over as file_or_its_filings_kept_local,
)
from sift.kernel.access.catalog import (
    set_kept_local_on as write_kept_local_on,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.changes import About, announce_now, who_may_see_this_thing
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.refused import Answered
from sift.kernel.vocabulary import Subject as DecisionSubject
from sift.slices.stash_boxes.adapter import (
    EXACT as EXACT,
)
from sift.slices.stash_boxes.adapter import (
    Box,
    StashBoxUnreachable,
    as_json,
    from_json,
    ranked,
)
from sift.slices.stash_boxes.configured import _ONE, _TABLES, Answer, ConfiguredBoxes

log = get_logger(__name__)

CACHE_DAYS = 30

KEPT_LOCAL = "Lookups are off for this item. Choose Allow enrichment first."

KEPT_LOCAL_WHY = "Kept local"

KEPT_LOCAL_INHERITED_WHY = "Lookups are off for something this file belongs to"

_KEPT_BY: Mapping[str, str] = {
    "folder": "the folder",
    "person": "the Person",
    "site": "the Site",
    "tag": "the Tag",
}


def kept_local_by(named: Sequence[tuple[str, str]]) -> str:
    if not named:
        return KEPT_LOCAL_INHERITED_WHY
    kind, name = named[0]
    more = f" and {len(named) - 1} more" if len(named) > 1 else ""
    return f"Kept local by {_KEPT_BY.get(kind, 'the')} {name}{more}"


class KeptLocal(Answered):
    status = 409
    says = KEPT_LOCAL

    def __init__(self, message: str = KEPT_LOCAL) -> None:
        super().__init__(message)


_READ_CACHE = (
    "SELECT payload, fetched_at FROM stash_box_answers WHERE box_id = ? AND kind = ? AND ask = ?"
)

_WRITE_CACHE = (
    "INSERT INTO stash_box_answers (box_id, kind, ask, payload, fetched_at) VALUES (?, ?, ?, ?, ?)"
    " ON CONFLICT(box_id, kind, ask) DO UPDATE SET payload = excluded.payload,"
    " fetched_at = excluded.fetched_at"
)


def _ask_of(hashes: Mapping[str, str]) -> str:
    return "|".join(f"{name}={value}" for name, value in sorted(hashes.items()))


class AskingBoxes(ConfiguredBoxes):
    async def kept_local(self, subject: Subject, local_id: str) -> bool:
        if subject is Subject.ASSET:
            return await file_or_its_filings_kept_local(self._db, local_id)
        return await subject_kept_local(self._db, subject.value, local_id)

    async def kept_local_here(self, subject: Subject, local_id: str) -> bool:
        return await subject_kept_local(self._db, subject.value, local_id)

    async def set_kept_local(
        self, viewer: Viewer, subject: Subject, local_id: str, kept: bool, *, name: str | None
    ) -> bool:
        async with self._db.write() as connection:
            if not await write_kept_local_on(connection, subject.value, local_id, kept):
                return False
            told = await who_may_see_this_thing(connection, subject.value, local_id)
            await record_event(
                connection,
                actor=Actor.user(viewer.id),
                verb="kept_local" if kept else "allowed",
                subject=DecisionSubject(kind=subject.value, id=local_id, name=name),
            )
        announce_now(told, About.LIBRARY)
        return True

    async def nothing_applied(self, subject: Subject, local_id: str) -> None:
        if await self.kept_local(subject, local_id):
            raise KeptLocal

    async def _nothing_leaves(self, about: tuple[Subject, str] | None) -> None:
        if about is not None and await self.kept_local(*about):
            raise KeptLocal

    async def _asked(
        self,
        box: Box,
        kind: str,
        ask: str,
        hashes: Mapping[str, str] | None,
        *,
        about: tuple[Subject, str] | None,
    ) -> list[FoundRecord]:
        await self._nothing_leaves(about)
        if kind == "recognise" and hashes is not None:
            return await self._adapter.recognise(box, hashes)
        if kind == f"search:{Subject.SITE.value}":
            return await self._adapter.search_sites(box, ask)
        if kind == f"search:{Subject.TAG.value}":
            return await self._adapter.search_tags(box, ask)
        return await self._adapter.search(box, ask)

    async def _fetched(
        self, box: Box, subject: Subject, remote_id: str, *, about: tuple[Subject, str] | None
    ) -> FoundRecord | None:
        await self._nothing_leaves(about)
        if subject is Subject.ASSET:
            return await self._adapter.scene(box, remote_id)
        if subject is Subject.SITE:
            return await self._adapter.site(box, remote_id)
        if subject is Subject.TAG:
            return await self._adapter.tag(box, remote_id)
        return await self._adapter.person(box, remote_id)

    async def _one(
        self,
        box_id: str,
        kind: str,
        ask: str,
        master_key: bytes | None,
        *,
        hashes: Mapping[str, str] | None = None,
        about: tuple[Subject, str] | None = None,
    ) -> Answer:
        await self._nothing_leaves(about)
        row = await self._db.fetch_one(_ONE, (box_id,))
        name = str(row["name"]) if row is not None else box_id

        await self._answers_read_now()
        cached = await self._db.fetch_one(_READ_CACHE, (box_id, kind, ask))
        if cached is not None and self._now() - int(cached["fetched_at"]) < CACHE_DAYS * 86400:
            records = from_json(str(cached["payload"]))
            if kind.startswith("search:"):
                records = ranked(records, ask)
            return Answer(
                source_id=box_id,
                source_name=name,
                records=records,
                fetched_at=int(cached["fetched_at"]),
                fresh=False,
            )

        box = await self._unsealed(box_id, master_key)
        if box is None:
            return Answer(box_id, name, [], self._now(), False, await self._sealed_sentence(box_id))

        try:
            records = await self._asked(box, kind, ask, hashes, about=about)
        except StashBoxUnreachable as failure:
            return Answer(box_id, name, [], self._now(), False, str(failure))

        now = self._now()
        await self._db.execute(_WRITE_CACHE, (box_id, kind, ask, as_json(records), now))
        return Answer(box_id, name, records, now, True)

    async def check(self, box_id: str, master_key: bytes | None) -> str | None:
        box = await self._unsealed(box_id, master_key)
        if box is None:
            return "You haven't added that stash-box, or its key is locked."
        try:
            await self._adapter.search(box, "sift connection check")
        except StashBoxUnreachable as failure:
            return str(failure)
        return None

    async def search(
        self,
        term: str,
        master_key: bytes | None,
        *,
        subject: Subject = Subject.PERSON,
        about: str | None = None,
        only: str | None = None,
    ) -> list[Answer]:
        if subject not in _TABLES:
            raise ValueError(f"a stash-box cannot be searched for a {subject.value}")
        asking = None if about is None else (subject, about)
        return [
            await self._one(
                box_id,
                f"search:{subject.value}",
                term.strip().lower(),
                master_key,
                about=asking,
            )
            for box_id in await self._enabled_ids(only)
        ]

    async def recognise(
        self,
        asset_id: str,
        hashes: Mapping[str, str],
        master_key: bytes | None,
        *,
        only: str | None = None,
    ) -> list[Answer]:
        ask = _ask_of(hashes)
        return [
            await self._one(
                box_id, "recognise", ask, master_key, hashes=hashes, about=(Subject.ASSET, asset_id)
            )
            for box_id in await self._enabled_ids(only)
        ]

    async def picture(
        self, box_id: str, url: str, master_key: bytes | None, *, vector: bool = False
    ) -> tuple[bytes, str] | None:
        box = await self._unsealed(box_id, master_key)
        if box is None:
            return None
        if vector:
            return await self._adapter.picture(box, url, vector=True)
        return await self._adapter.picture(box, url)

    async def site_picture(
        self,
        box_id: str,
        remote_id: str,
        master_key: bytes | None,
        *,
        about: tuple[Subject, str] | None,
    ) -> bytes | None:
        box = await self._unsealed(box_id, master_key)
        if box is None:
            return None
        try:
            found = await self._fetched(box, Subject.SITE, remote_id, about=about)
        except StashBoxUnreachable as failure:
            log.info("stashbox.site_picture.failed", box=box.name, why=str(failure))
            return None
        if found is None or not found.image_url:
            return None
        got = await self.picture(box_id, found.image_url, master_key, vector=True)
        return None if got is None else got[0]
