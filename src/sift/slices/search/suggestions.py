# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from sift.kernel.access import Folder, Repository, Viewer, title_filter
from sift.kernel.access.media_filters import Field
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.site_icons import icon_token
from sift.slices.search.filters import OFFERED_VALUES

MAX_SUGGESTIONS = 20

MAX_BAND = 60


@dataclass(frozen=True, slots=True)
class Suggestion:
    value: str
    detail: str | None = None
    count: int | None = None
    opens: str | None = None
    field: Field | None = None
    entity_id: str | None = None
    cover: CoverNamed | None = None


@dataclass(frozen=True, slots=True)
class CoverNamed:
    asset_id: str | None = None
    upload_id: str | None = None
    at_ms: int | None = None
    frame: CoverFrame | None = None
    icon: str | None = None


class _Covered(Protocol):
    @property
    def cover_asset_id(self) -> str | None: ...
    @property
    def cover_upload_id(self) -> str | None: ...
    @property
    def cover_at_ms(self) -> int | None: ...
    @property
    def cover_frame(self) -> CoverFrame | None: ...


def _cover_of(row: _Covered, *, icon: str | None = None) -> CoverNamed:
    return CoverNamed(
        asset_id=row.cover_asset_id,
        upload_id=row.cover_upload_id,
        at_ms=row.cover_at_ms,
        frame=row.cover_frame,
        icon=icon,
    )


class SuggestionsMixin:
    _access: Repository

    async def suggest(
        self, viewer: Viewer, token: Field, prefix: str, *, limit: int = MAX_SUGGESTIONS
    ) -> list[Suggestion]:
        limit = max(1, min(limit, MAX_SUGGESTIONS))

        fixed = OFFERED_VALUES.get(token)
        if fixed is not None:
            folded = prefix.strip().casefold()
            return [Suggestion(value=one) for one in fixed if one.startswith(folded)][:limit]

        if token is Field.TAGS:
            return [
                Suggestion(
                    value=tag.name,
                    detail=tag.matched_as,
                    count=tag.asset_count,
                    entity_id=tag.id,
                    cover=_cover_of(tag),
                )
                for tag in await self._access.suggest_tags(viewer, prefix, limit=limit)
            ]
        if token is Field.PEOPLE:
            return [
                Suggestion(
                    value=person.name,
                    detail=person.matched_as,
                    count=person.asset_count,
                    entity_id=person.id,
                    cover=_cover_of(person),
                )
                for person in (await self._access.suggest_people(viewer, prefix, limit=limit)).items
            ]
        if token is Field.SITES:
            return [
                Suggestion(
                    value=site.name,
                    detail=site.matched_as,
                    count=site.asset_count,
                    entity_id=site.id,
                    cover=_cover_of(site, icon=icon_token(site.site_url, site.name)),
                )
                for site in await self._access.suggest_sites(viewer, prefix, limit=limit)
            ]
        if token is Field.SONGS:
            sung = await self._access.list_songs(viewer, prefix.strip(), limit=limit, anywhere=True)
            return [
                Suggestion(
                    value=one.name, count=one.item_count, entity_id=one.id, cover=_cover_of(one)
                )
                for one in sung.items
            ]
        if token is Field.PHOTO_SETS:
            folded = prefix.strip().casefold()
            page = await self._access.list_photo_sets(viewer, limit=limit)
            return [
                Suggestion(
                    value=one.name, count=one.item_count, entity_id=one.id, cover=_cover_of(one)
                )
                for one in page.items
                if not folded or one.name.casefold().startswith(folded)
            ]
        if token is Field.COLLECTIONS:
            folded = prefix.strip().casefold()
            return [
                Suggestion(
                    value=collection.name,
                    count=collection.item_count,
                    entity_id=collection.id,
                    cover=_cover_of(collection),
                )
                for collection in await self._access.visible_collections(viewer)
                if collection.name.casefold().startswith(folded)
            ][:limit]

        return await self._folders_by_path(viewer, prefix, limit=limit)

    async def _folders_by_path(
        self, viewer: Viewer, prefix: str, *, limit: int
    ) -> list[Suggestion]:
        folded = prefix.strip().casefold()
        offered: list[Suggestion] = []
        seen: set[str] = set()
        for folder in await self._access.visible_folders(viewer):
            value = _folder_word(viewer, folder)
            if not (
                value.casefold().startswith(folded) or folder.name.casefold().startswith(folded)
            ):
                continue
            if value in seen:
                continue
            seen.add(value)
            offered.append(Suggestion(value=value))
            if len(offered) >= limit:
                break
        return offered

    MIN_WORD = 2

    async def suggest_across(
        self,
        viewer: Viewer,
        prefix: str,
        *,
        limit: int = MAX_SUGGESTIONS,
        anywhere: bool = False,
    ) -> list[Suggestion]:
        limit = max(1, min(limit, MAX_BAND if anywhere else MAX_SUGGESTIONS))
        word = prefix.strip()
        if len(word) < self.MIN_WORD:
            return []

        found = await self._entities_named(viewer, word, limit=limit, anywhere=anywhere)
        folded = word.casefold()
        folded = word.casefold()
        for collection in await self._access.visible_collections(viewer):
            if _matches(collection.name, folded, anywhere=anywhere):
                found.append(
                    Suggestion(
                        field=Field.COLLECTIONS,
                        value=collection.name,
                        count=collection.item_count,
                        entity_id=collection.id,
                        cover=_cover_of(collection),
                    )
                )
        await self._folders_named(viewer, folded, found, anywhere=anywhere)

        songs = await self._access.list_songs(
            viewer, word, limit=min(limit, self.TRACKS), anywhere=True
        )
        for song in songs.items:
            found.append(
                Suggestion(
                    field=Field.SONGS,
                    value=song.name,
                    count=song.item_count,
                    entity_id=song.id,
                    cover=_cover_of(song),
                )
            )

        for asset in await self._titled(viewer, word, limit=min(limit, self.TITLED)):
            found.append(Suggestion(value=asset[1], opens="file", entity_id=asset[0]))

        found.sort(key=_by_closeness(folded))
        return found[:limit]

    TITLED = 3

    TRACKS = 3

    async def _entities_named(
        self, viewer: Viewer, word: str, *, limit: int, anywhere: bool
    ) -> list[Suggestion]:
        found: list[Suggestion] = []
        for tag in await self._access.suggest_tags(viewer, word, limit=limit, anywhere=anywhere):
            found.append(
                Suggestion(
                    field=Field.TAGS,
                    value=tag.name,
                    detail=tag.matched_as,
                    count=tag.asset_count,
                    entity_id=tag.id,
                    cover=_cover_of(tag),
                )
            )
        people = await self._access.suggest_people(viewer, word, limit=limit, anywhere=anywhere)
        for person in people.items:
            found.append(
                Suggestion(
                    field=Field.PEOPLE,
                    value=person.name,
                    detail=person.matched_as,
                    count=person.asset_count,
                    entity_id=person.id,
                    cover=_cover_of(person),
                )
            )
        for site in await self._access.suggest_sites(viewer, word, limit=limit, anywhere=anywhere):
            found.append(
                Suggestion(
                    field=Field.SITES,
                    value=site.name,
                    detail=site.matched_as,
                    count=site.asset_count,
                    entity_id=site.id,
                    cover=_cover_of(site, icon=icon_token(site.site_url, site.name)),
                )
            )
        return found

    async def _folders_named(
        self, viewer: Viewer, folded: str, found: list[Suggestion], *, anywhere: bool
    ) -> None:
        for folder in await self._access.visible_folders(viewer):
            if not _matches(folder.name, folded, anywhere=anywhere):
                continue
            value = _folder_word(viewer, folder)
            if any(one.field is Field.IN and one.value == value for one in found):
                continue
            found.append(Suggestion(field=Field.IN, value=value))

    async def _titled(self, viewer: Viewer, word: str, *, limit: int) -> list[tuple[str, str]]:
        page = await self._access.visible_assets(
            viewer, limit=limit, asset_filter=title_filter(word), count_total=False
        )
        return [(one.asset.id, one.asset.title) for one in page.items if one.asset.title]


def _folder_word(viewer: Viewer, folder: Folder) -> str:
    return folder.rel_path if viewer.is_admin and folder.rel_path else folder.name


def _matches(name: str, folded: str, *, anywhere: bool) -> bool:
    lowered = name.casefold()
    return folded in lowered if anywhere else lowered.startswith(folded)


def _by_closeness(folded: str) -> Callable[[Suggestion], tuple[object, ...]]:

    def key(row: Suggestion) -> tuple[object, ...]:
        lowered = row.value.casefold()
        rank = 0 if lowered == folded else 1 if lowered.startswith(folded) else 2
        return (rank, -(row.count or 0), lowered)

    return key
