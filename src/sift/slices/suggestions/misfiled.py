# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking folder-given names back off files under a folder named for somebody else.

Each folder is put right as Take back on its row of Added without asking would: its standing answer
for that person dropped, the folder refused for them so no pass files it again, and one History line
with an Undo. Only the names `misfiled_rule` lets go are taken off, a paced page per write, each page
reindexed for search in its own write. Read again from the library on every run, so a second run
finds nothing; a run cut short is finished by running it again, and writes no second line for a
folder it already recorded. A folder whose files are all gone has no row to refuse or answer for;
its line is kept under the nearest folder still there, so its Undo still puts the names back.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from sift.kernel.access import ObjectType, bump_stamps_for_object, detach_person_on
from sift.kernel.access.search_index import index_on
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import About, announce
from sift.kernel.content import folder_given
from sift.kernel.db import Connection, in_clause
from sift.kernel.db_writer import PRESS_FIRST_PAGE, PRESS_HOLD_TARGET_MS, PRESS_MOST_PAGE, PagePacer
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import Recorder
from sift.slices.suggestions.misfiled_places import Places
from sift.slices.suggestions.misfiled_rule import FolderClaim, Weighed, misfiled, weigh
from sift.slices.suggestions.naming import KnownName, fold_known
from sift.slices.suggestions.service_base import AUTOMATIC, FILED_QUEUE, SILENT, TAKEN_BACK
from sift.slices.suggestions.service_folders import _silent_sentence
from sift.slices.suggestions.service_undo import _taken_back_sentence
from sift.slices.suggestions.store import Store

_ALIASES = "SELECT person_id, alias FROM people_aliases"
_WITH_A_FACE = "SELECT DISTINCT asset_id FROM face_tracks WHERE person_id = ? AND asset_id IN (?*)"
_FILES_PER_READ = 500
#: The filing records the folder pass wrote, oldest first; a record taken back gave nothing.
_FILINGS = (
    "SELECT title, payload FROM workbench_decisions WHERE queue = ? AND reversed_at IS NULL"
    " ORDER BY decided_at, id"
)


class Proposals(Protocol):
    """The faces side's may-be cards, which a folder no longer filed under somebody takes back."""

    async def withdraw_proposals(self, folder_id: str, person_id: str) -> int: ...


@dataclass(frozen=True, slots=True)
class FolderToPutRight:
    """One folder and one person: what goes, what a face keeps, and the answer that stands."""

    #: The folder, or None when it is gone with its files.
    folder_id: str | None
    #: Where it is in its library, as a History line says a folder.
    place: str
    #: The whole path, the library's own folder first.
    shown: str
    #: Where its History line is kept: the folder, or the nearest one still there.
    held_under: str | None
    person_id: str
    person: str
    remove: tuple[str, ...]
    face_on_file: int
    face_in_archive: int
    #: Kept because another copy of the file sits where that name is right.
    kept_elsewhere: int
    standing: bool
    #: Refused already, by a run cut short: its History line is written, the rest is owed.
    resuming: bool

    @property
    def acts(self) -> bool:
        return bool(self.remove) or self.standing


@dataclass
class PutRight:
    """What a run did."""

    folders: int = 0
    removed: int = 0
    longest_hold_ms: float = 0.0


class MisfiledNames:
    """Finds the misfiled folder-given names of a library and takes them back."""

    def __init__(
        self, store: Store, *, proposals: Proposals, recorder: Recorder | None, user_id: str
    ) -> None:
        self._store = store
        self._proposals = proposals
        self._recorder = recorder
        self._user_id = user_id

    async def plan(self) -> list[FolderToPutRight]:
        """Every folder and person with a misfiled name or answer, most removals first."""
        known = fold_known(await self._store.people_names())
        spellings = await self._spellings(known)
        places = await Places.read(self._store, known, spellings)
        located: Located = {}
        rows = await folder_given.given_by(self._store.database, AUTOMATIC)
        for row in rows:
            key = (str(row["asset_id"]), str(row["person_id"]))
            located.setdefault(key, []).append(await places.claim_of(row))
        grouped = _grouped(located, spellings, *await self._filed_by())
        standing: set[tuple[tuple[str, str], str]] = set()
        for folder_id, people in (await self._store.folder_people()).items():
            place = places.place_of(folder_id)
            claim = None if place is None else await places.claim_at(place)
            for person_id in people:
                if claim is not None and misfiled(claim, person_id, spellings.get(person_id, ())):
                    standing.add((claim.place, person_id))
                    grouped.setdefault((claim.place, person_id), [])
        return await self._planned(places, grouped, standing)

    async def _filed_by(self) -> tuple[dict[tuple[str, str], int], list[str]]:
        """The filing record of a folder pass that gave each name, the earliest where several did,
        and each record's line."""
        filed: dict[tuple[str, str], int] = {}
        rows = await self._store.database.fetch_all(_FILINGS, (FILED_QUEUE,))
        titles = [str(row["title"]) for row in rows]
        for number, row in enumerate(rows):
            recorded = json.loads(str(row["payload"]))
            if not isinstance(recorded, dict) or recorded.get("kind") != SILENT:
                continue
            person_id = str(recorded.get("person_id", ""))
            for asset_id in recorded.get("assets") or []:
                filed.setdefault((str(asset_id), person_id), number)
        return filed, titles

    async def _planned(
        self,
        places: Places,
        grouped: Grouped,
        standing: set[tuple[tuple[str, str], str]],
    ) -> list[FolderToPutRight]:
        refused = await self._store.folder_refusals()
        names = dict(await self._store.people_names())
        planned = []
        for (place, person_id), entries in sorted(grouped.items()):
            files = [asset_id for asset_id, _ in entries]
            weighed = await self._weigh(person_id, files, {one for one, right in entries if right})
            folder_id = places.folder_at(place)
            planned.append(
                FolderToPutRight(
                    folder_id=folder_id,
                    place=place[1],
                    shown="/".join(places.chain_of(place)),
                    held_under=folder_id or places.nearest_folder(place),
                    person_id=person_id,
                    person=names.get(person_id, ""),
                    remove=weighed.remove,
                    face_on_file=weighed.face_on_file,
                    face_in_archive=weighed.face_in_archive,
                    kept_elsewhere=weighed.right_copy,
                    standing=(place, person_id) in standing,
                    resuming=(folder_id, person_id) in refused and bool(weighed.remove),
                )
            )
        return sorted(planned, key=lambda one: (-len(one.remove), one.shown, one.person))

    async def _spellings(self, known: Sequence[KnownName]) -> dict[str, tuple[str, ...]]:
        """Each person's name and aliases."""
        spelled: dict[str, list[str]] = {}
        for one in known:
            spelled.setdefault(one.person_id, []).append(one.name)
        for row in await self._store.database.fetch_all(_ALIASES):
            spelled.setdefault(str(row["person_id"]), []).append(str(row["alias"]))
        return {person_id: tuple(names) for person_id, names in spelled.items()}

    async def _weigh(self, person_id: str, files: Sequence[str], right: set[str]) -> Weighed:
        """Which of these files keep the name, and for which reason (`misfiled_rule.weigh`)."""
        database = self._store.database
        with_face: set[str] = set()
        archives_of: dict[str, set[tuple[str, str]]] = {}
        for at in range(0, len(files), _FILES_PER_READ):
            page = list(files[at : at + _FILES_PER_READ])
            query, bound = in_clause(_WITH_A_FACE, page)
            rows = await database.fetch_all(query, [person_id, *bound])
            with_face |= {str(row["asset_id"]) for row in rows}
            archives_of.update(await folder_given.archives_of(database, page))
        archives: set[tuple[str, str]] = set()
        if archives_of:
            archives = await folder_given.archives_with_a_face(database, person_id)
        return weigh(
            files,
            with_face=with_face,
            archives_of=archives_of,
            archives_with_face=archives,
            right_copy=right,
        )

    async def put_right(
        self, planned: Sequence[FolderToPutRight], *, said: Callable[[str], None]
    ) -> PutRight:
        """Take back every planned folder, one at a time, saying each as it finishes."""
        done = PutRight()
        acting = [one for one in planned if one.acts]
        for number, folder in enumerate(acting, 1):
            held = await self._answer(folder)
            done.longest_hold_ms = max(done.longest_hold_ms, held)
            removed, held = await self._take_off(folder)
            done.longest_hold_ms = max(done.longest_hold_ms, held)
            if folder.folder_id is not None:
                await self._proposals.withdraw_proposals(folder.folder_id, folder.person_id)
            done.folders += 1
            done.removed += removed
            said(f"{number}/{len(acting)} {folder.shown}: {folder.person}, {removed} removed")
        return done

    async def _answer(self, folder: FolderToPutRight) -> float:
        """The standing answer dropped, the folder refused and its History line, in one write."""
        async with self._store.write() as connection:
            began = time.monotonic()
            forgot = refused = False
            if folder.folder_id is not None:
                forgot = await self._store.forget_folder_person_on(
                    connection, folder_id=folder.folder_id, person_id=folder.person_id
                )
                refused = await self._store.refuse_folder_person_on(
                    connection, folder_id=folder.folder_id, person_id=folder.person_id
                )
            if not folder.resuming:
                await self._record(connection, folder, linked=forgot, refused=refused)
            announce(await _told(connection, folder.person_id), About.LIBRARY)
            return (time.monotonic() - began) * 1000

    async def _record(
        self, connection: Connection, folder: FolderToPutRight, *, linked: bool, refused: bool
    ) -> None:
        """The History line Take back writes, so its Undo puts the folder back the same way."""
        if self._recorder is None or folder.held_under is None:
            return
        name = await self._store.person_name_on(connection, folder.person_id)
        title = _taken_back_sentence(name, folder.place, len(folder.remove))
        assets = list(folder.remove)
        await self._recorder.record_on(
            connection,
            queue=FILED_QUEUE,
            user_id=self._user_id,
            title=title,
            detail=f"{title}.",
            payload=json.dumps(
                {
                    "kind": TAKEN_BACK,
                    "folder_id": folder.held_under,
                    "person_id": folder.person_id,
                    "assets": assets,
                    "linked": linked,
                    "refused": refused,
                }
            ),
            subjects=[
                Subject(kind="folder", id=folder.held_under),
                *(Subject(kind="asset", id=one) for one in assets),
                Subject(kind="person", id=folder.person_id),
            ],
            verb="removed",
            object=LedgerObject(kind="person", id=folder.person_id, name=name or None),
        )

    async def _take_off(self, folder: FolderToPutRight) -> tuple[int, float]:
        """The names off a paced page per write, each page reindexed; how many, the longest hold."""
        pacer = PagePacer(PRESS_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        removed = 0
        longest = 0.0
        start = 0
        while start < len(folder.remove):
            page = list(folder.remove[start : start + pacer.size])
            start += len(page)
            async with self._store.write() as connection:
                began = time.monotonic()
                removed += await detach_person_on(
                    connection, asset_ids=page, person_id=folder.person_id
                )
                await index_on(connection, page)
                announce(await _told(connection, folder.person_id), About.LIBRARY)
                held = (time.monotonic() - began) * 1000
            longest = max(longest, held)
            pacer.held(held)
            await asyncio.sleep(pacer.pause)
        return removed, longest


Located = dict[tuple[str, str], list[FolderClaim | None]]
#: Each misfiled name by folder and person, and whether a copy of its file sits where it is right.
Grouped = dict[tuple[tuple[str, str], str], list[tuple[str, bool]]]


def _grouped(
    located: Located,
    spellings: dict[str, tuple[str, ...]],
    filed_by: dict[tuple[str, str], int],
    titles: Sequence[str],
) -> Grouped:
    """The names with a copy under a folder named for somebody else, by folder and person.

    A file in several such folders is counted under the folder its filing record names, else
    the one that record holds most of its names in, so each folder answers for what the pass
    filed from it; a name no record lists goes where that person has most of them."""
    wrong_of: dict[tuple[str, str], list[tuple[str, str]]] = {}
    right: set[tuple[str, str]] = set()
    sizes: Counter[tuple[tuple[str, str], str]] = Counter()
    by_record: dict[int, Counter[tuple[str, str]]] = {}
    for key, found in located.items():
        spelled = spellings.get(key[1], ())
        verdicts = [one is not None and misfiled(one, key[1], spelled) for one in found]
        wrong = sorted({one.place for one, bad in zip(found, verdicts, strict=True) if one and bad})
        if not wrong:
            continue
        wrong_of[key] = wrong
        if not all(verdicts):
            right.add(key)
        record = filed_by.get(key)
        for place in wrong:
            sizes[(place, key[1])] += 1
            if record is not None:
                by_record.setdefault(record, Counter())[place] += 1
    grouped: Grouped = {}
    for (asset_id, person_id), wrong in wrong_of.items():
        record = filed_by.get((asset_id, person_id))
        title = "" if record is None else titles[record]
        counted = by_record.get(-1 if record is None else record, Counter())
        place = min(
            wrong,
            key=lambda one: (
                _silent_sentence("", one[1], 0).removeprefix("Added ") not in title,
                -counted[one],
                -sizes[(one, person_id)],
                one,
            ),
        )
        grouped.setdefault((place, person_id), []).append(
            (asset_id, (asset_id, person_id) in right)
        )
    return grouped


async def _told(connection: Connection, person_id: str) -> Audience:
    """Every admin, and each user whose view of this person moved."""
    return EVERY_ADMIN | await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
