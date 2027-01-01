# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping, Sequence

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.content import FolderNode
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.slices.suggestions.ladder import Evidence
from sift.slices.suggestions.naming import (
    PARSER_VERSION,
    KnownName,
    Reading,
    fold_known,
    never_a_person,
    read_chain,
)
from sift.slices.suggestions.service_base import Arrivals, FolderPass
from sift.slices.suggestions.service_filenames import FilenameRuleMixin
from sift.slices.suggestions.service_folders import FolderRuleMixin, PassReads
from sift.slices.suggestions.settings import FILE_FROM_FILENAMES_KEY

log = get_logger(__name__)


def _signature(folder: FolderNode, stamp: object) -> str:
    faces = stamp.as_text() if stamp is not None and hasattr(stamp, "as_text") else "-"
    return f"v{PARSER_VERSION}:{folder.files}:{folder.newest}:{faces}"


def _places(folder: FolderNode) -> Iterator[tuple[str, str]]:
    for depth in range(len(folder.chain)):
        yield folder.root_id, "/".join(folder.chain[1 : depth + 1])


def _never_retired(looking: bool) -> set[str]:
    return {Evidence.BY_HAND.value} | (set() if looking else {Evidence.FACE_GROUP.value})


def _read_all(
    folders: Sequence[FolderNode], sites: Sequence[str], known: Sequence[KnownName]
) -> list[Reading]:
    return [read_chain(folder.chain, sites=sites, known=known) for folder in folders]


class PassMixin(FolderRuleMixin, FilenameRuleMixin):
    async def rebuild(self) -> int:
        changed, wrote = await self._pass()
        if wrote:
            announce_now(EVERY_ADMIN, About.LIBRARY)
        return changed

    async def _pass(self) -> tuple[int, bool]:
        read_at = int(time.time())
        planned = await self.plan()
        folders = list(planned.folders)
        if not folders:
            return 0, False
        numbered, filed, grouped = await self._by_names(planned.by_names)
        moved = list(planned.moved)
        if not moved:
            return 0, bool(numbered or filed or grouped)
        changed, retired, cards = await self._consider_moved(
            folders, moved, planned.stamps, read_at
        )
        log.info(
            "suggestions.pass",
            folders=len(moved),
            changed=changed,
            retired=retired,
            numbered=numbered,
        )
        return changed + retired, bool(changed or retired or numbered or filed or grouped or cards)

    async def _by_names(self, by_names: bool) -> tuple[int, int, int]:
        numbered = await self._learn_username_numbers()
        if numbered:
            log.info("suggestions.username_numbers", filled=numbered)
        filed = grouped = 0
        if by_names:
            filed = await self.file_from_filenames()
            if filed:
                log.info("suggestions.filed_from_filenames", files=filed)
            grouped = await self.group_filings_into_posts()
            if grouped:
                log.info("suggestions.post_sets", sets=grouped)
        return numbered, filed, grouped

    async def _consider_moved(
        self,
        folders: list[FolderNode],
        moved: list[FolderNode],
        stamps: Mapping[str, object],
        read_at: int,
    ) -> tuple[int, int, set[str]]:
        sites = await self._store.site_names()
        rejected = await self._store.rejected_names()
        answered = await self._store.folder_people()
        folders_by_place = await self._store.folder_ids()
        site_folders = await self._store.confirmed_site_folders()
        looking = await self._faces.looking()
        known = fold_known(await self._store.people_names())
        arrivals = Arrivals() if self._swap_folders is None else await self._swap_folders.made()
        places = sorted(folders_by_place)
        refused = await self._store.folder_refusals()

        readings = await in_turn(_read_all, moved, sites, known)
        names_by_folder = await self._store.filenames_by_folder([folder.id for folder in moved])

        reads = PassReads(
            rejected=rejected,
            answered=answered,
            folders_by_place=folders_by_place,
            site_folders=site_folders,
            looking=looking,
            known=known,
            sites=sites,
            arrivals=arrivals,
            places=places,
            refused=refused,
        )
        changed = 0
        made: dict[str, set[str]] = {}
        cards: set[str] = set()
        for folder, reading in zip(moved, readings, strict=True):
            changed += await self._consider(
                folder,
                reading,
                reads,
                filenames=names_by_folder.get(folder.id, []),
                made=made,
                cards=cards,
            )
        retired = await self._store.close_pass(
            retired=await self._unasked(folders, moved, folders_by_place, made, looking=looking),
            signatures=[(folder.id, _signature(folder, stamps.get(folder.id))) for folder in moved],
            read_at=read_at,
        )
        return changed, retired, cards

    async def plan(self) -> FolderPass:
        by_names = bool(await self._preferences.get_app(FILE_FROM_FILENAMES_KEY))
        folders = await self._store.folders_with_files()
        if not folders:
            return FolderPass(folders=(), stamps={}, moved=(), by_names=by_names)
        stamps = await self._faces.stamps()
        seen = await self._store.signatures()
        ended = await self._ended_questions()
        moved = tuple(
            folder
            for folder in folders
            if seen.get(folder.id) != _signature(folder, stamps.get(folder.id))
            or (ended and not ended.isdisjoint(_places(folder)))
        )
        return FolderPass(folders=tuple(folders), stamps=stamps, moved=moved, by_names=by_names)

    async def _ended_questions(self) -> set[tuple[str, str]]:
        ended = [
            claim
            for claim in await self._store.every_pending()
            if claim.kind == "person" and claim.person_id is None and never_a_person(claim.proposed)
        ]
        if not ended:
            return set()
        kept = _never_retired(await self._faces.looking())
        asked = {claim.folder_id for claim in ended if claim.evidence not in kept}
        places = await self._store.folder_ids()
        return {place for place, folder_id in places.items() if folder_id in asked}

    async def _unasked(
        self,
        folders: Sequence[FolderNode],
        moved: Sequence[FolderNode],
        folders_by_place: dict[tuple[str, str], str],
        made: dict[str, set[str]],
        *,
        looking: bool,
    ) -> list[str]:
        moved_ids = {folder.id for folder in moved}
        read = {place for folder in moved for place in _places(folder)}
        unread = {
            place for folder in folders if folder.id not in moved_ids for place in _places(folder)
        }
        only_read = read - unread
        place_of = {folder_id: place for place, folder_id in folders_by_place.items()}
        for folder in moved:
            place_of.setdefault(folder.id, (folder.root_id, folder.rel_path))
        kept = _never_retired(looking)
        return [
            claim.id
            for claim in await self._store.every_pending()
            if place_of.get(claim.folder_id) in only_read
            and claim.name_key not in made.get(claim.folder_id, set())
            and claim.evidence not in kept
        ]
