# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access import (
    Folder,
    PersonSuggestion,
    Viewer,
    art_of_files,
)
from sift.kernel.attribution import OddFilesOut
from sift.kernel.serving import face_version
from sift.slices.suggestions.naming import (
    KnownName,
    fold,
    fold_known,
    near_misses,
    person_in_filename,
)
from sift.slices.suggestions.service_base import (
    MAX_OUTSTANDING,
    ODD_FIRST,
    PAGE,
    FacesLooked,
    Filed,
    Outline,
    Page,
    Proposal,
    SuggestionBase,
)
from sift.slices.suggestions.store import Claim


def _a_face_to_show(group_id: str | None, odd: OddFilesOut) -> str | None:
    return odd.portraits.get(group_id or "") or odd.portraits.get(odd.leading or "")


class ScreenMixin(SuggestionBase):
    async def art_of(self, asset_ids: Sequence[str], *, stamp: int) -> dict[str, str | None]:
        return await art_of_files(self._store.database, asset_ids, stamp=stamp)

    async def pending(self, viewer: Viewer, *, limit: int = PAGE, offset: int = 0) -> Page:
        scoped = await self._scoped(viewer)
        begin = max(0, offset)
        shown = scoped[begin : begin + max(1, limit)]
        names = fold_known(await self._store.people_names())
        covers = await self._access.folder_covers(viewer, [folder.id for _c, folder, _f in shown])
        odd = await self._faces.odd_files_out(
            viewer,
            list(dict.fromkeys(claim.folder_id for claim, _folder, _files in shown)),
            limit=ODD_FIRST,
        )
        looking = await self._faces.looking()
        nearly = {claim.id: _the_near_miss(claim, names) for claim, _folder, _files in shown}
        wanted = sorted({one for one in nearly.values() if one is not None})
        people = await self._access.visible_people(viewer, wanted) if wanted else {}
        sites = sorted({claim.folder_id for claim, _f, _n in shown if claim.kind == "site"})
        filenames = await self._store.filenames_by_folder(sites) if sites else {}
        items = [
            _resolved(
                viewer,
                claim,
                folder,
                files,
                covers.get(folder.id, ""),
                odd=odd[claim.folder_id],
                looking=looking,
                near_miss=nearly[claim.id] if nearly[claim.id] in people else None,
                filenames=filenames.get(claim.folder_id, []),
            )
            for claim, folder, files in shown
        ]
        return Page(items=items, total=len(scoped))

    async def outline(self, viewer: Viewer, *, limit: int = PAGE) -> Outline:
        scoped = await self._scoped(viewer)
        shown = scoped[: max(1, limit)]
        if not shown:
            return Outline(total=len(scoped))
        covers = await self._access.folder_covers(viewer, [folder.id for _c, folder, _f in shown])
        return Outline(
            total=len(scoped),
            covers=[(one.id, covers.get(where.id, "")) for one, where, _f in shown],
        )

    async def _scoped(self, viewer: Viewer) -> list[tuple[Claim, Folder, int]]:
        claims = await self._store.pending(limit=MAX_OUTSTANDING, offset=0)
        folder_ids = [claim.folder_id for claim in claims]
        folders = await self._access.visible_folders_of(viewer, folder_ids)
        summaries = await self._access.folder_summaries(viewer, list(folders))
        scoped: list[tuple[Claim, Folder, int]] = []
        for claim in claims:
            folder = folders.get(claim.folder_id)
            files = summaries.get(claim.folder_id)
            if folder is None or files is None:
                continue
            scoped.append((claim, folder, files))
        return scoped

    async def position_of(self, viewer: Viewer, claim_id: str) -> int | None:
        for index, (claim, _folder, _files) in enumerate(await self._scoped(viewer)):
            if claim.id == claim_id:
                return index
        return None

    async def odd_files(
        self, viewer: Viewer, claim_id: str, *, limit: int, offset: int
    ) -> OddFilesOut | None:
        folders = {claim.id: claim.folder_id for claim, _f, _n in await self._scoped(viewer)}
        folder_id = folders.get(claim_id)
        if folder_id is None:
            return None
        found = await self._faces.odd_files_out(viewer, [folder_id], limit=limit, offset=offset)
        return found[folder_id]

    async def visible_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> set[str]:
        return await self._access.visible_of(viewer, asset_ids)

    async def filed(self, viewer: Viewer) -> list[Filed]:
        scoped = await self._filed_scoped(viewer)
        counts = await self._access.filed_counts(
            viewer, [(folder.id, person.id) for folder, person in scoped]
        )
        totals = await self._access.filed_totals(
            viewer, [(folder.id, person.id) for folder, person in scoped]
        )
        out: list[Filed] = []
        for folder, person in scoped:
            folder_id, person_id = folder.id, person.id
            files = counts.get((folder_id, person_id), 0)
            out.append(
                Filed(
                    person_id=person_id,
                    person=person.name,
                    folder_id=folder_id,
                    folder=folder.name,
                    path=folder.rel_path,
                    files=files,
                    person_files=totals.get(person_id, 0),
                    cover_asset_id=person.cover_asset_id,
                    cover_upload_id=person.cover_upload_id,
                    cover_at_ms=person.cover_at_ms,
                    cover_frame=person.cover_frame,
                    cover_track_id=person.cover_track_id,
                    art=face_version(viewer.cache_stamp),
                )
            )
        return out

    async def filed_total(self, viewer: Viewer) -> int:
        return len(await self._filed_scoped(viewer))

    async def _filed_scoped(self, viewer: Viewer) -> list[tuple[Folder, PersonSuggestion]]:
        filed = await self._store.filed_without_asking()
        folders = await self._access.visible_folders_of(viewer, [one[0] for one in filed])
        people = await self._access.visible_people(viewer, [one[1] for one in filed])
        scoped: list[tuple[Folder, PersonSuggestion]] = []
        for folder_id, person_id in filed:
            folder = folders.get(folder_id)
            person = people.get(person_id)
            if folder is None or person is None:
                continue
            scoped.append((folder, person))
        return scoped


def _the_near_miss(claim: Claim, names: Sequence[KnownName]) -> str | None:
    nearly = near_misses(claim.proposed, names)
    return nearly[0] if len(nearly) == 1 else None


def _looked(odd: OddFilesOut, files: int, *, looking: bool) -> FacesLooked:
    if odd.looked_at >= files:
        return "read"
    return "not_yet" if looking else "off"


def _resolved(
    viewer: Viewer,
    claim: Claim,
    folder: Folder,
    files: int,
    cover: str,
    *,
    odd: OddFilesOut,
    looking: bool,
    near_miss: str | None,
    filenames: Sequence[str],
) -> Proposal:
    per_file: tuple[str, ...] = ()
    if claim.kind == "site":
        by_fold: dict[str, str] = {}
        for name in filenames:
            found = person_in_filename(name, after_prefix=True)
            if found and fold(found) not in by_fold:
                by_fold[fold(found)] = found
        per_file = tuple(sorted(by_fold.values()))
    face_id = _a_face_to_show(claim.group_id, odd)
    return Proposal(
        id=claim.id,
        folder_id=claim.folder_id,
        kind=claim.kind,
        proposed=claim.proposed,
        evidence=claim.evidence,
        folder=folder.name,
        path=folder.rel_path,
        files=files,
        group_id=claim.group_id,
        face_id=face_id,
        face_art=None if face_id is None else face_version(viewer.cache_stamp),
        near_miss=near_miss,
        faces=_looked(odd, files, looking=looking),
        site=claim.site,
        is_username=claim.is_username,
        dissenting=tuple(odd.files),
        dissenting_total=odd.total,
        per_file=per_file,
        cover=cover,
    )
