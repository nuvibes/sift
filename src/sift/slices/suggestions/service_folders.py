# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access import (
    attribute_assets_recording_on,
    by_sift,
    create_person_on,
    give_person_a_cover_on,
    people_named,
    people_named_on,
    refused_for,
    refused_people_on,
)
from sift.kernel.access.sentences import plural
from sift.kernel.attribution import FolderFaces
from sift.kernel.audience import Audience
from sift.kernel.changes import About, announce
from sift.kernel.content import FolderNode
from sift.kernel.db import Connection
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_FILENAME, VIA_FOLDER, Subject
from sift.slices.suggestions.ladder import Action, Evidence, Verdict, decide, dominant
from sift.slices.suggestions.naming import (
    KnownName,
    Reading,
    fold,
    fold_known,
    known_names_in,
    mirror_in_folder,
    people_in,
    person_in_filename,
    repeated_prefix,
    strip_noise,
)
from sift.slices.suggestions.service_base import (
    AUTOMATIC,
    FILED_QUEUE,
    SILENT,
    Arrivals,
    SuggestionBase,
)

log = get_logger(__name__)

ATTRIBUTE_FIRST_PAGE = 50
ATTRIBUTE_MOST_PAGE = 2000


def _silent_sentence(name: str, place: str, files: int) -> str:
    if files:
        return f"Sift added {plural(files, 'file', 'files')} in the folder {place} to {name}"
    return f"Sift added the folder {place} to {name}"


def _claiming_folder(
    folder: FolderNode, reading: Reading, folders_by_place: dict[tuple[str, str], str]
) -> tuple[str, tuple[str, str]]:
    here = (folder.root_id, folder.rel_path)
    if reading.depth < 0 or reading.depth >= len(folder.chain):
        return folder.id, here
    rel_path = "/".join(folder.chain[1 : reading.depth + 1])
    found = folders_by_place.get((folder.root_id, rel_path))
    return (found, (folder.root_id, rel_path)) if found is not None else (folder.id, here)


def _owned_inside(
    place: tuple[str, str],
    places: Sequence[tuple[str, str]],
    folders_by_place: Mapping[tuple[str, str], str],
    answered: Mapping[str, set[str]],
    known: Sequence[KnownName],
) -> set[str]:
    root, rel_path = place
    low = (root, f"{rel_path}/" if rel_path else "")
    high = (root, f"{rel_path}0" if rel_path else "\U0010ffff")
    by_name: dict[str, set[str]] = {}
    for one in known:
        by_name.setdefault(one.folded, set()).add(one.person_id)
    owners: set[str] = set()
    for under in places[bisect_right(places, low) : bisect_left(places, high)]:
        owners |= answered.get(folders_by_place[under], set())
        named = by_name.get(fold(strip_noise(under[1].rsplit("/", 1)[-1])), set())
        if len(named) == 1:
            owners |= named
    return owners


def _one_known_in(filename: str, known: Sequence[KnownName]) -> tuple[str, str] | None:
    hits = known_names_in(filename, known)
    if len(hits) != 1:
        return None
    person_id = hits[0]
    return next(((one.person_id, one.name) for one in known if one.person_id == person_id), None)


@dataclass(frozen=True, slots=True)
class _PersonNamed:
    id: str
    name: str
    made: bool = False


async def _person_named_in(
    connection: Connection,
    filename: str,
    known: Sequence[KnownName],
    *,
    unticked: Collection[str],
    may_make: bool,
) -> _PersonNamed | None:
    name = person_in_filename(filename, after_prefix=True)
    if not name:
        recognized = _one_known_in(filename, known)
        if recognized is None or fold(recognized[1]) in unticked:
            return None
        return _PersonNamed(*recognized)
    if fold(name) in unticked:
        return None
    found = await people_named_on(connection, name)
    if len(found) == 1:
        return _PersonNamed(found[0], name)
    if found or not may_make:
        return None
    person_id = await create_person_on(connection, name, made=by_sift(VIA_FILENAME))
    return None if person_id is None else _PersonNamed(person_id, name, made=True)


@dataclass(frozen=True, slots=True)
class PassReads:
    rejected: set[str]
    answered: dict[str, set[str]]
    folders_by_place: dict[tuple[str, str], str]
    site_folders: set[str]
    looking: bool
    known: Sequence[KnownName]
    sites: Sequence[str]
    arrivals: Arrivals
    places: Sequence[tuple[str, str]]
    refused: Collection[tuple[str, str]]


def _is_the_ancestors_name(
    prefix: str, folder: FolderNode, claim_folder_id: str, reading: Reading, reads: PassReads
) -> bool:
    if claim_folder_id == folder.id or not reading.name:
        return False
    names = {reading.name, *people_in(reading.name, known=reads.known)}
    return fold(prefix) in {fold(name) for name in names}


class FolderRuleMixin(SuggestionBase):
    async def _consider(
        self,
        folder: FolderNode,
        reading: Reading,
        reads: PassReads,
        *,
        filenames: list[str],
        made: dict[str, set[str]],
        cards: set[str],
    ) -> int:
        claim_folder = _claiming_folder(folder, reading, reads.folders_by_place)
        assets = await self._store.assets_present_under(claim_folder[0])
        if not assets:  # pragma: no cover
            return 0
        made.setdefault(folder.id, set())
        made.setdefault(claim_folder[0], set())

        if claim_folder[0] in reads.arrivals.containers:
            return 0

        written = await self._carry_answers(folder.id, claim_folder[0], assets, reads)

        faces = await self._faces.faces_in(claim_folder[0]) if reads.looking else FolderFaces()
        claimed, own = await self._claimed_by(claim_folder[0], folder.id)

        proposed = await self._propose_for_answered(claim_folder[0], faces, reads, cards)

        prefix = repeated_prefix(filenames)
        if prefix and not _is_the_ancestors_name(prefix, folder, claim_folder[0], reading, reads):
            return written + await self._file_site(
                folder, prefix, filenames, own, reads.rejected, made[folder.id]
            )

        mirror = mirror_in_folder(folder.name, sites=reads.sites)
        if mirror is not None:
            return written + await self._claim_username(
                folder, mirror, own, reads.rejected, made[folder.id]
            )

        names = people_in(reading.name, known=reads.known) if reading.name else []
        if not names:
            written += await self._known_person_in_files(
                claim_folder[0],
                filenames,
                reads.known,
                claimed,
                reads.rejected,
                made[claim_folder[0]],
            )
        return written + await self._ask_names(
            names or [""],
            reading,
            claim_folder[0],
            faces,
            assets,
            claimed,
            reads,
            proposed,
            cards,
            made=made[claim_folder[0]],
            place=claim_folder[1],
        )

    async def _claimed_by(self, claim_folder_id: str, folder_id: str) -> tuple[set[str], set[str]]:
        claimed = {claim.name_key for claim in await self._store.claims_for(claim_folder_id)}
        if claim_folder_id == folder_id:
            return claimed, claimed
        return claimed, {claim.name_key for claim in await self._store.claims_for(folder_id)}

    async def _carry_answers(
        self, own_id: str, folder_id: str, assets: list[str], reads: PassReads
    ) -> int:
        written = 0
        for person_id in sorted(reads.answered.get(folder_id, ())):
            written += await self._attribute(folder_id, person_id, assets)

        if own_id in reads.site_folders:
            files = await self._store.files_in(own_id)
            left_out = await self._store.names_left_out(own_id)
            unread = await self._store.files_not_read_yet(own_id)
            kept_off = await self._taken_back_in(own_id, files, reads.refused)
            added: dict[str, list[str]] = {}
            named: dict[str, dict[str, str]] = {}
            invented: set[str] = set()
            pacer = PagePacer(ATTRIBUTE_FIRST_PAGE, most=ATTRIBUTE_MOST_PAGE)
            start = 0
            while start < len(files):
                page = files[start : start + pacer.size]
                start += len(page)
                async with self._store.write() as connection:
                    began = time.monotonic()
                    landed, names, made = await self._name_by_filename(
                        connection,
                        page,
                        unticked=left_out,
                        kept_off=kept_off,
                        may_make_people=unread,
                        source=AUTOMATIC,
                    )
                pacer.held((time.monotonic() - began) * 1000)
                await asyncio.sleep(pacer.pause)
                written += len(landed)
                invented.update(made)
                for person_id, read_as in names.items():
                    named.setdefault(person_id, {}).update(read_as)
                for asset_id, person_id in landed:
                    added.setdefault(person_id, []).append(asset_id)
            for person_id, assets_added in added.items():
                async with self._store.write() as connection:
                    await self._record_silent(
                        connection,
                        own_id,
                        person_id,
                        assets_added,
                        linked=False,
                        names=named[person_id],
                        created=person_id in invented,
                    )
        return written

    async def _taken_back_in(
        self,
        folder_id: str,
        files: Sequence[tuple[str, str]],
        refused: Collection[tuple[str, str]],
    ) -> set[tuple[str, str]]:
        here = {asset_id for asset_id, _ in files}
        found: set[tuple[str, str]] = set()
        for refused_folder, person_id in refused:
            under = (
                here
                if refused_folder == folder_id
                else here & set(await self._store.assets_under(refused_folder))
            )
            found.update((asset_id, person_id) for asset_id in under)
        return found

    async def _propose_for_answered(
        self, folder_id: str, faces: FolderFaces, reads: PassReads, cards: set[str]
    ) -> set[str]:
        proposed: set[str] = set()
        if reads.looking:
            for person_id in sorted(reads.answered.get(folder_id, ())):
                if await self._propose_main_group(folder_id, person_id, faces):
                    cards.add(folder_id)
                proposed.add(person_id)
        return proposed

    async def _ask_names(
        self,
        names: list[str],
        reading: Reading,
        folder_id: str,
        faces: FolderFaces,
        assets: list[str],
        claimed: set[str],
        reads: PassReads,
        proposed: set[str],
        cards: set[str],
        *,
        made: set[str],
        place: tuple[str, str],
    ) -> int:
        written = 0
        for name in names:
            one = Reading(name=name, site=reading.site, is_username=reading.is_username)
            named_by = await people_named(self._store.database, name) if name else []
            by_name_only = folder_id in reads.arrivals.by_name
            owned: set[str] = set()
            if not by_name_only and dominant(faces.named, with_faces=faces.with_faces):
                owned = _owned_inside(
                    place, reads.places, reads.folders_by_place, reads.answered, reads.known
                )
            verdict = decide(
                one,
                faces,
                files=len(assets),
                named_by=named_by,
                looking=reads.looking,
                rejected=fold(name) in reads.rejected,
                owned_inside=owned,
                by_name_only=by_name_only,
            )
            if (
                verdict.action is Action.ATTRIBUTE
                and (folder_id, verdict.person_id) in reads.refused
            ):
                verdict = Verdict()
            written += await self._act(
                folder_id, one, verdict, assets, claimed, reads.answered, made
            )
            filed_as = verdict.person_id if verdict.action is Action.ATTRIBUTE else None
            if reads.looking and filed_as is not None and filed_as not in proposed:
                if await self._propose_main_group(folder_id, filed_as, faces):
                    cards.add(folder_id)
                proposed.add(filed_as)
        return written

    async def _propose_main_group(self, folder_id: str, person_id: str, faces: FolderFaces) -> bool:
        group = dominant(faces.piles, with_faces=faces.with_faces)
        if group is None:
            return await self._faces.withdraw_proposals(folder_id, person_id) > 0
        return await self._faces.propose_group(
            group, person_id, folder_id=folder_id, files=faces.piles[group], of=faces.with_faces
        )

    async def _act(
        self,
        folder_id: str,
        reading: Reading,
        verdict: Verdict,
        assets: Sequence[str],
        claimed: set[str],
        answered: dict[str, set[str]],
        asked: set[str],
    ) -> int:
        if verdict.action is Action.ATTRIBUTE and verdict.person_id is not None:
            if verdict.person_id in answered.get(folder_id, set()):
                return 0
            return await self._attribute(folder_id, verdict.person_id, assets, decided=True)

        if verdict.action is Action.WAIT:
            asked.add(fold(reading.name))
            return 0
        if verdict.action is not Action.OFFER:
            return 0

        key = fold(verdict.name)
        asked.add(key)
        if key in claimed:
            return 0
        claimed.add(key)
        return await self._store.add_claim(
            folder_id=folder_id,
            kind="person",
            name_key=key,
            proposed=verdict.name,
            person_id=None,
            group_id=verdict.group_id,
            site=reading.site or None,
            is_username=reading.is_username,
            evidence=(
                Evidence.FACE_GROUP.value
                if verdict.evidence is Evidence.FACE_GROUP
                else Evidence.NAME_ONLY.value
            ),
        )

    async def _file_site(
        self,
        folder: FolderNode,
        prefix: str,
        filenames: Sequence[str],
        claimed: set[str],
        rejected: set[str],
        asked: set[str],
    ) -> int:
        key = fold(prefix)
        if not key or key in rejected:
            return 0
        found = {person_in_filename(name, after_prefix=True) for name in filenames}
        if not any(found - {""}):
            return 0
        asked.add(key)
        if key in claimed:
            return 0
        claimed.add(key)
        return await self._store.add_claim(
            folder_id=folder.id,
            kind="site",
            name_key=key,
            proposed=prefix,
            person_id=None,
            group_id=None,
            site=prefix,
            is_username=False,
            evidence=Evidence.FILENAMES.value,
        )

    async def _claim_username(
        self,
        folder: FolderNode,
        mirror: tuple[str, str],
        claimed: set[str],
        rejected: set[str],
        asked: set[str],
    ) -> int:
        name, site = mirror
        key = fold(f"{name} {site}")
        if not key or key in rejected:
            return 0
        asked.add(key)
        if key in claimed:
            return 0
        claimed.add(key)
        return await self._store.add_claim(
            folder_id=folder.id,
            kind="username",
            name_key=key,
            proposed=name,
            person_id=None,
            group_id=None,
            site=site,
            is_username=True,
            evidence=Evidence.USERNAME_FOLDER.value,
        )

    async def _in_paced_writes[T](
        self, items: Sequence[T], step: Callable[[Connection, list[T]], Awaitable[Audience]]
    ) -> None:
        wanted = list(items)
        pacer = PagePacer(PRESS_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            async with self._store.write() as connection:
                began = time.monotonic()
                announce(await step(connection, page), About.LIBRARY)
            pacer.held((time.monotonic() - began) * 1000)
            if start < len(wanted):
                await asyncio.sleep(pacer.pause)

    async def _attribute(
        self, folder_id: str, person_id: str, assets: Sequence[str], *, decided: bool = False
    ) -> int:
        held = await self._held_back(folder_id, person_id, assets)
        keep = [asset for asset in assets if asset not in held]
        if not keep:
            return 0
        written: list[str] = []
        pacer = PagePacer(ATTRIBUTE_FIRST_PAGE, most=ATTRIBUTE_MOST_PAGE)
        start = 0
        while start < len(keep):
            page = keep[start : start + pacer.size]
            start += len(page)
            async with self._store.write() as connection:
                began = time.monotonic()
                written += await attribute_assets_recording_on(
                    connection, asset_ids=page, person_id=person_id, source=AUTOMATIC
                )
            pacer.held((time.monotonic() - began) * 1000)
            await asyncio.sleep(pacer.pause)
        async with self._store.write() as connection:
            linked = await self._store.remember_folder_person_on(
                connection, folder_id=folder_id, person_id=person_id
            )
            if decided and (written or linked):
                await self._record_silent(connection, folder_id, person_id, written, linked=linked)
        log.info("suggestions.attributed", folder_id=folder_id, files=len(written))
        return len(written)

    async def _held_back(
        self, folder_id: str, person_id: str, assets: Sequence[str], *, answering: bool = False
    ) -> set[str]:
        keep = list(assets)
        refused = await refused_for(self._store.database, person_id, keep)
        contradicting = await self._faces.contradicting(person_id, keep)
        named_elsewhere = await self._files_naming_somebody_else(folder_id, person_id, set(keep))
        taken_back: set[str] = set()
        for refused_folder, refused_person in await self._store.folder_refusals():
            if refused_person == person_id:
                taken_back |= set(await self._store.assets_under(refused_folder)) & set(keep)
        held = refused | contradicting | named_elsewhere | taken_back
        with_others: set[str] = set()
        if not answering:
            left = [asset for asset in keep if asset not in held]
            with_others = await self._with_others_in_a_face_led_folder(folder_id, person_id, left)
            held |= with_others
        if held:
            log.info(
                "suggestions.attribute.held_back",
                folder_id=folder_id,
                files=len(held),
                refused=len(refused),
                named_elsewhere=len(named_elsewhere),
                with_others=len(with_others),
            )
        return held

    async def _with_others_in_a_face_led_folder(
        self, folder_id: str, person_id: str, assets: Sequence[str]
    ) -> set[str]:
        others = await self._store.carrying_others(person_id, assets)
        if not others or not await self._led_by_faces(folder_id, person_id):
            return set()
        return others - await self._faces.named_as(person_id, sorted(others))

    async def _led_by_faces(self, folder_id: str, person_id: str) -> bool:
        claims = await self._store.claims_for(folder_id)
        if any(one.kind == "person" and one.state == "confirmed" for one in claims):
            return False
        return not await self._on_a_path_named_for(folder_id, person_id)

    async def _on_a_path_named_for(self, folder_id: str, person_id: str) -> bool:
        hers = fold_known((person_id, name) for name in await self._store.spellings_of(person_id))
        exact = {one.folded for one in hers if one.folded}
        return any(
            fold(strip_noise(name)) in exact or known_names_in(name, hers)
            for name in await self._store.names_on_the_path(folder_id)
        )

    async def _record_silent(
        self,
        connection: Connection,
        folder_id: str,
        person_id: str,
        written: Sequence[str],
        *,
        linked: bool,
        names: Mapping[str, str] | None = None,
        created: bool = False,
    ) -> None:
        if self._recorder is None:
            return
        name = await self._store.person_name_on(connection, person_id)
        place = await self._store.folder_said_on(connection, folder_id)
        title = _silent_sentence(name, place, len(written))
        record = {
            "kind": SILENT,
            "folder_id": folder_id,
            "person_id": person_id,
            "assets": list(written),
            "linked": linked,
            "names": dict(names or {}),
            "created": created,
        }
        await self._recorder.record_on(
            connection,
            queue=FILED_QUEUE,
            user_id=None,
            via=VIA_FOLDER,
            title=title,
            detail=f"{title}.",
            payload=json.dumps(record),
            subjects=[
                Subject(kind="folder", id=folder_id),
                *(Subject(kind="asset", id=one) for one in written),
                Subject(kind="person", id=person_id),
            ],
            object=LedgerObject(kind="person", id=person_id, name=name or None),
        )

    async def _known_person_in_files(
        self,
        folder_id: str,
        filenames: Sequence[str],
        known: Sequence[KnownName],
        claimed: set[str],
        rejected: set[str],
        asked: set[str],
    ) -> int:
        if not known:
            return 0
        seen: Counter[str] = Counter()
        for filename in filenames:
            found = known_names_in(filename, known)
            if len(found) == 1:
                seen[found[0]] += 1
        person_id = dominant(seen, with_faces=sum(seen.values()))
        if person_id is None:
            return 0
        name = next((one.name for one in known if one.person_id == person_id), "")
        key = fold(name)
        if not key or key in rejected:
            return 0
        asked.add(key)
        if key in claimed:
            return 0
        claimed.add(key)
        return await self._store.add_claim(
            folder_id=folder_id,
            kind="person",
            name_key=key,
            proposed=name,
            person_id=person_id,
            group_id=None,
            site="",
            is_username=False,
            evidence=Evidence.KNOWN_IN_FILENAMES.value,
        )

    async def _files_naming_somebody_else(
        self, folder_id: str, person_id: str, assets: set[str]
    ) -> set[str]:
        held: set[str] = set()
        for asset_id, filename in await self._store.files_in(folder_id):
            if asset_id not in assets:
                continue
            found = person_in_filename(filename, after_prefix=False)
            if not found:
                continue
            named = await people_named(self._store.database, found)
            if named and person_id not in named:
                held.add(asset_id)
        return held

    async def _name_by_filename(
        self,
        connection: Connection,
        files: Sequence[tuple[str, str]],
        *,
        unticked: Collection[str],
        kept_off: Collection[tuple[str, str]] = (),
        may_make_people: Collection[str] | None = None,
        source: str | None = None,
    ) -> tuple[list[tuple[str, str]], dict[str, dict[str, str]], list[str]]:
        attributed: list[tuple[str, str]] = []
        named: dict[str, dict[str, str]] = {}
        invented: list[str] = []
        refused = await refused_people_on(connection, [asset_id for asset_id, _ in files])
        known = fold_known(await self._store.people_names_on(connection))
        for asset_id, filename in files:
            may_make = may_make_people is None or asset_id in may_make_people
            person = await _person_named_in(
                connection, filename, known, unticked=unticked, may_make=may_make
            )
            if person is None:
                continue
            if person.made:
                invented.append(person.id)
            pair = (asset_id, person.id)
            if pair in refused or pair in kept_off:
                continue
            written = await attribute_assets_recording_on(
                connection, asset_ids=[asset_id], person_id=person.id, source=source
            )
            if person.made and written:
                await give_person_a_cover_on(connection, person_id=person.id, asset_id=written[0])
            attributed.extend((one, person.id) for one in written)
            named.setdefault(person.id, {})[fold(person.name)] = person.name
        return attributed, named, invented
