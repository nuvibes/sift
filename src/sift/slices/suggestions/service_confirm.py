# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, replace

from sift.kernel.access import (
    Viewer,
    add_alias_on,
    attribute_assets_recording_on,
    by_sift,
    create_person_on,
    file_assets_under_site_on,
    give_person_a_cover_on,
    link_username_to_asset_on,
    link_username_to_person,
    people_named,
    people_named_on,
    seed_site_username_on,
)
from sift.kernel.access.sentences import plural
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.text import clean_stored_text
from sift.kernel.vocabulary import VIA_FOLDER, VIA_MIRROR, Subject
from sift.slices.suggestions.ladder import Evidence
from sift.slices.suggestions.namesakes import Namesake, file_namesakes_on, namesakes_of
from sift.slices.suggestions.naming import (
    fold,
    username_and_number_in_filename,
)
from sift.slices.suggestions.service_base import (
    AUTOMATIC,
    Applied,
    Ignored,
    NotFound,
    SuggestionError,
    Written,
)
from sift.slices.suggestions.service_folders import FolderRuleMixin
from sift.slices.suggestions.store import Claim

log = get_logger(__name__)


def _confirmation_receipt(applied: Applied) -> tuple[str, str, str]:
    files = plural(applied.files, "file", "files")
    title = f"You added {files} to {applied.proposed}"
    parts = [f"{files} added to {applied.proposed}"]
    if applied.faces:
        parts.append(plural(applied.faces, "face", "faces") + " named")
    if applied.created:
        parts.append("a new Person added")
    if applied.alias:
        parts.append("the folder's spelling saved as an alias")
    if applied.username_linked:
        parts.append("the username linked")
    if applied.written.namesakes:
        more = len(applied.written.namesakes)
        parts.append(
            plural(more, "other folder", "other folders") + " with the same name answered too"
        )
    payload = {
        "kind": "confirmed",
        "claim_id": applied.claim_id,
        "proposed": applied.proposed,
        "written": asdict(applied.written),
    }
    return title, ", ".join(parts) + ".", json.dumps(payload)


def _ignore_receipt(ignored: Ignored) -> tuple[str, str, str]:
    payload = {
        "kind": "ignored",
        "claim_id": ignored.claim_id,
        "name_key": ignored.name_key,
        "proposed": ignored.proposed,
    }
    return (
        f"You discarded the folder name {ignored.proposed}",
        f"Sift won't suggest folders called {ignored.proposed} again.",
        json.dumps(payload),
    )


class ConfirmMixin(FolderRuleMixin):
    async def say_who_a_folder_is(
        self, viewer: Viewer, folder_id: str, name: str, *, kind: str = "person"
    ) -> Applied:
        folder = await self._access.get_folder(viewer, folder_id)
        if folder is None:
            raise NotFound("Sift can't find that folder.")
        proposed = clean_stored_text(name).strip()
        key = fold(proposed)
        if not key:
            raise NotFound("Enter a name.")
        if kind == "site":
            written = await self._store.add_claim(
                folder_id=folder_id,
                kind="site",
                name_key=key,
                proposed=proposed,
                person_id=None,
                group_id=None,
                site=proposed,
                is_username=False,
                evidence=Evidence.BY_HAND.value,
            )
        else:
            found = await people_named(self._store.database, proposed)
            written = await self._store.add_claim(
                folder_id=folder_id,
                kind="person",
                name_key=key,
                proposed=proposed,
                person_id=found[0] if len(found) == 1 else None,
                group_id=None,
                site="",
                is_username=False,
                evidence=Evidence.BY_HAND.value,
            )
        if not written:
            existing = next(
                (one for one in await self._store.claims_for(folder_id) if one.name_key == key),
                None,
            )
            if existing is None:  # pragma: no cover
                raise NotFound("Sift couldn't name that folder.")
            async with self._store.write() as connection:
                await self._store.forget_rejection_on(connection, key)
                await self._store.reopen_on(connection, existing.id)
                announce(EVERY_ADMIN, About.LIBRARY)
            return await self.confirm(viewer, existing.id)
        fresh = next(
            (one for one in await self._store.claims_for(folder_id) if one.name_key == key), None
        )
        if fresh is None:  # pragma: no cover
            raise NotFound("Sift couldn't name that folder.")
        return await self.confirm(viewer, fresh.id)

    async def confirm(self, viewer: Viewer, claim_id: str, *, skip: Sequence[str] = ()) -> Applied:
        claim = await self._store.claim(claim_id)
        if claim is None or claim.state != "pending":
            raise NotFound("You already answered that suggestion.")
        if await self._access.get_folder(viewer, claim.folder_id) is None:
            raise NotFound("You already answered that suggestion.")

        if claim.kind == "site":
            return await self._confirm_site(viewer, claim, skip=skip)

        if claim.kind == "username":
            return await self._confirm_username(viewer, claim)

        unticked = set(skip)
        assets = [
            asset_id
            for asset_id in await self._store.assets_present_under(claim.folder_id)
            if asset_id not in unticked
        ]

        person_id, created = await self._person_for(claim)
        named: list[str] = []
        if claim.group_id:
            async with self._store.write() as connection:
                named = await self._faces.name_group_recording(
                    connection, claim.group_id, person_id
                )
                announce(await self._told(connection, people=[person_id]), About.LIBRARY)

        namesakes = await namesakes_of(self, claim, person_id)
        async with self._store.write() as connection:
            applied = await self._confirm_person_on(
                connection,
                viewer,
                claim,
                assets,
                person_id=person_id,
                created=created,
                named=named,
                namesakes=namesakes,
            )

        if named:
            await self._faces.teach(named, person_id)

        log.info(
            "suggestions.confirmed",
            files=applied.files,
            faces=len(named),
            created=created,
            namesakes=len(applied.written.namesakes),
        )
        return applied

    async def _confirm_person_on(
        self,
        connection: Connection,
        viewer: Viewer,
        claim: Claim,
        assets: list[str],
        *,
        person_id: str,
        created: bool,
        named: list[str],
        namesakes: Sequence[Namesake] = (),
    ) -> Applied:
        attributed = await attribute_assets_recording_on(
            connection, asset_ids=assets, person_id=person_id
        )
        also = await file_namesakes_on(self, connection, namesakes, person_id)
        if created and attributed:
            await give_person_a_cover_on(connection, person_id=person_id, asset_id=attributed[0])
        alias = await add_alias_on(connection, person_id=person_id, alias=claim.proposed)
        linked, username_id = await self._seed_username_on(connection, claim, person_id)
        await self._store.remember_folder_person_on(
            connection, folder_id=claim.folder_id, person_id=person_id
        )
        await self._store.settle_on(connection, claim.id, "confirmed")

        applied = Applied(
            person_id=person_id,
            created=created,
            files=len(attributed) + len(also.attributed),
            faces=len(named),
            alias=alias,
            username_linked=linked,
            people=1,
            site=linked,
            claim_id=claim.id,
            proposed=claim.proposed,
            written=Written(
                attributed=tuple(
                    (asset_id, person_id) for asset_id in (*attributed, *also.attributed)
                ),
                faces=tuple(named),
                created_people=(person_id,) if created else (),
                alias=(person_id, claim.proposed) if alias else None,
                username_linked=(username_id, person_id) if linked else None,
                remembered=(
                    (claim.folder_id, person_id),
                    *((folder_id, person_id) for folder_id in also.remembered),
                ),
                namesakes=also.answered,
            ),
        )
        recorded = await self._record(
            connection,
            viewer,
            _confirmation_receipt(applied),
            self._subjects_of(applied, claim.folder_id),
            object=LedgerObject(kind="person", id=person_id, name=claim.proposed or None),
        )
        applied = replace(applied, decision_id=recorded)
        announce(
            await self._told(
                connection, people=[person_id], usernames=[username_id] if username_id else []
            ),
            About.LIBRARY,
        )
        return applied

    async def _seed_username_on(
        self, connection: Connection, claim: Claim, person_id: str
    ) -> tuple[bool, str]:
        linked = False
        username_id = ""
        if claim.site and claim.is_username:
            _, username_id = await seed_site_username_on(
                connection,
                site=claim.site,
                name=claim.proposed,
                number=await self._username_number_in(connection, claim.folder_id),
                made=by_sift(VIA_FOLDER),
            )
            linked = await link_username_to_person(
                connection, username_id=username_id, person_id=person_id
            )
        return linked, username_id

    async def _confirm_site(self, viewer: Viewer, claim: Claim, *, skip: Sequence[str]) -> Applied:
        files = await self._store.files_in(claim.folder_id)
        filed: list[tuple[str, str]] = []
        attributed: list[tuple[str, str]] = []
        named: set[str] = set()
        invented: list[str] = []
        unticked = {fold(one): one for one in skip if fold(one)}

        async def page_of(connection: Connection, page: list[tuple[str, str]]) -> Audience:
            await file_assets_under_site_on(
                connection,
                asset_ids=[asset_id for asset_id, _ in page],
                site=claim.proposed,
                made=by_sift(VIA_FOLDER),
                source=AUTOMATIC,
                landed=filed,
            )
            landed, people, made = await self._name_by_filename(connection, page, unticked=unticked)
            attributed.extend(landed)
            named.update(people)
            invented.extend(made)
            return await self._told(
                connection, people=[one for _, one in landed], sites=[claim.proposed]
            )

        await self._in_paced_writes(files, page_of)
        async with self._store.write() as connection:
            await self._store.settle_on(connection, claim.id, "confirmed")
            left_out = await self._store.leave_names_out_on(connection, claim.folder_id, unticked)

            applied = Applied(
                files=len(attributed),
                people=len(named),
                site=True,
                claim_id=claim.id,
                proposed=claim.proposed,
                written=Written(
                    attributed=tuple(attributed),
                    created_people=tuple(invented),
                    filed=tuple(filed),
                    names_left_out=tuple((claim.folder_id, one) for one in left_out),
                ),
            )
            recorded = await self._record(
                connection,
                viewer,
                _confirmation_receipt(applied),
                self._subjects_of(applied, claim.folder_id),
                object=await self._site_filed_under(connection, filed),
            )
            applied = replace(applied, decision_id=recorded)
            announce(
                await self._told(
                    connection,
                    people=[person_id for _, person_id in attributed],
                    sites=[claim.proposed],
                ),
                About.LIBRARY,
            )

        log.info("suggestions.confirmed.site", files=len(attributed), people=len(named))
        return applied

    @staticmethod
    async def _site_filed_under(
        connection: Connection, filed: Sequence[tuple[str, str]]
    ) -> LedgerObject | None:
        if not filed:
            return None
        rows = await connection.execute_fetchall(
            "SELECT s.id AS id, rtrim(s.name) AS name FROM usernames un"
            " JOIN sites s ON s.id = un.site_id WHERE un.id = ?",
            (filed[0][1],),
        )
        site = next(iter(rows), None)
        if site is None:
            return None
        return LedgerObject(kind="site", id=str(site["id"]), name=str(site["name"]))

    async def _confirm_username(self, viewer: Viewer, claim: Claim) -> Applied:
        files = await self._store.files_in(claim.folder_id)
        async with self._store.write() as connection:
            _, username_id = await seed_site_username_on(
                connection,
                site=claim.site or "",
                name=claim.proposed,
                number=await self._username_number_in(connection, claim.folder_id),
                made=by_sift(VIA_MIRROR),
            )
        filed: list[str] = []

        async def page_of(connection: Connection, page: list[tuple[str, str]]) -> Audience:
            for asset_id, _filename in page:
                if await link_username_to_asset_on(
                    connection, asset_id=asset_id, username_id=username_id, source=AUTOMATIC
                ):
                    filed.append(asset_id)
            return await self._told(connection, usernames=[username_id])

        await self._in_paced_writes(files, page_of)
        async with self._store.write() as connection:
            await self._store.settle_on(connection, claim.id, "confirmed")

            applied = Applied(
                files=len(filed),
                site=True,
                claim_id=claim.id,
                proposed=claim.proposed,
                written=Written(filed=tuple((one, username_id) for one in filed)),
            )
            recorded = await self._record(
                connection,
                viewer,
                _confirmation_receipt(applied),
                [Subject(kind="folder", id=claim.folder_id)]
                + [Subject(kind="asset", id=one) for one in filed],
                object=LedgerObject(kind="username", id=username_id, name=claim.proposed or None),
            )
            applied = replace(applied, decision_id=recorded)
            announce(await self._told(connection, usernames=[username_id]), About.LIBRARY)

        log.info("suggestions.confirmed.username", files=len(filed), site=claim.site)
        return applied

    async def _person_for(self, claim: Claim) -> tuple[str, bool]:
        async with self._store.write() as connection:
            found = await people_named_on(connection, claim.proposed)
            if len(found) == 1:
                return found[0], False
            if len(found) > 1:
                raise SuggestionError("You have more than one Person with that name. Choose one.")
            person_id = await create_person_on(connection, claim.proposed, made=by_sift(VIA_FOLDER))
            if person_id is None:  # pragma: no cover
                raise SuggestionError("Enter a name with at least one letter or number.")
            announce(EVERY_ADMIN, About.LIBRARY)
            return person_id, True

    async def _username_number_in(self, connection: Connection, folder_id: str) -> str | None:
        seen: set[str] = set()
        for _, filename in await self._store.files_in_on(connection, folder_id):
            pair = username_and_number_in_filename(filename)
            if pair is not None:
                seen.add(pair[1])
            if len(seen) > 1:
                return None
        return next(iter(seen), None)

    async def reject(self, viewer: Viewer, claim_id: str) -> Ignored:
        claim = await self._store.claim(claim_id)
        if claim is None or claim.state != "pending":
            raise NotFound("You already answered that suggestion.")
        if await self._access.get_folder(viewer, claim.folder_id) is None:
            raise NotFound("You already answered that suggestion.")
        async with self._store.write() as connection:
            await self._store.reject_name_on(connection, claim.name_key)
            settled = await self._store.settle_on(connection, claim.id, "rejected")
            ignored = Ignored(
                settled=settled,
                claim_id=claim.id,
                name_key=claim.name_key,
                proposed=claim.proposed,
            )
            recorded = await self._record(
                connection,
                viewer,
                _ignore_receipt(ignored),
                [Subject(kind="folder", id=claim.folder_id)],
            )
            ignored = replace(ignored, decision_id=recorded)
            announce(EVERY_ADMIN, About.LIBRARY)
        return ignored

    async def unignore(self, *, claim_id: str, name_key: str) -> bool:
        async with self._store.write() as connection:
            await self._store.forget_rejection_on(connection, name_key)
            announce(EVERY_ADMIN, About.LIBRARY)
            return await self._store.reopen_on(connection, claim_id)
