# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the search box offers while somebody types: the answers a field can take, and the
things in the catalog a bare word names, scoped to what the person asking may know about."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from sift.kernel.access import Folder, Repository, Viewer, title_filter
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.site_icons import icon_token
from sift.slices.search.filters import OFFERED_VALUES, Field

#: The most suggestions any one dropdown offers.
MAX_SUGGESTIONS = 20

#: The most a RESULTS band offers, before its "see all".
MAX_BAND = 60


@dataclass(frozen=True, slots=True)
class Suggestion:
    """One thing a dropdown can offer, and how much of it this viewer can see."""

    value: str
    detail: str | None = None
    count: int | None = None
    #: What KIND of thing this row is, when picking it opens something rather than completing a
    #: token. `file` is the only one so far.
    opens: str | None = None
    #: Which field this row completes to. Set when the dropdown offers rows from more than one at
    #: once: a bare word matches People and Tags and Sites together, and each row has to say
    #: which so it completes to the right token. Left None in the single-field form, where every row
    #: shares the one token the caret is in.
    field: Field | None = None
    #: WHICH one of them this is, so picking the row can go straight to it.
    entity_id: str | None = None
    #: What names this thing's COVER, for a kind that has one: the chosen file and its moment, or an
    #: uploaded picture, and (for a Site nobody has chosen one for) the shipped logo's token.
    cover: CoverNamed | None = None


@dataclass(frozen=True, slots=True)
class CoverNamed:
    """Which picture an entity's cover address answers with, as the row it came from says."""

    asset_id: str | None = None
    upload_id: str | None = None
    at_ms: int | None = None
    #: The window of the picture it is drawn as, which the address names too
    #: (`kernel/covers.py names_its_cover`).
    frame: CoverFrame | None = None
    #: The shipped logo's token (`site_icons.icon_token`); only ever set on a Site.
    icon: str | None = None


class _Covered(Protocol):
    """Any scoped entity row that carries a cover: a person, a tag, a Site, a set, a shelf."""

    @property
    def cover_asset_id(self) -> str | None: ...
    @property
    def cover_upload_id(self) -> str | None: ...
    @property
    def cover_at_ms(self) -> int | None: ...
    @property
    def cover_frame(self) -> CoverFrame | None: ...


def _cover_of(row: _Covered, *, icon: str | None = None) -> CoverNamed:
    """The cover a scoped row names, read off it and never looked up again."""
    return CoverNamed(
        asset_id=row.cover_asset_id,
        upload_id=row.cover_upload_id,
        at_ms=row.cover_at_ms,
        frame=row.cover_frame,
        icon=icon,
    )


class SuggestionsMixin:
    """The dropdown's suggestions (`SearchService`)."""

    _access: Repository

    # --- suggestions -------------------------------------------------------------------------

    async def suggest(
        self, viewer: Viewer, token: Field, prefix: str, *, limit: int = MAX_SUGGESTIONS
    ) -> list[Suggestion]:
        """What could follow this token, scoped to what the person asking may know about."""
        limit = max(1, min(limit, MAX_SUGGESTIONS))

        # A filter with a fixed set of answers offers them, read off the table beside the parser:
        # nothing to look up and nothing to scope, because the words are the language's and not
        # the library's.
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
        """What could follow `in:`: the folders this viewer may see, by path so two of one name are
        told apart; by name alone for anybody but an admin, as a path names the folders above."""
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

    #: A bare word is matched only once it is this long. One letter matches most of the catalog and
    #: still costs a scoped lookup per field to say so; two is where the answer starts to mean
    #: something, and it is where a person is far enough into a name to have meant it.
    MIN_WORD = 2

    async def suggest_across(
        self,
        viewer: Viewer,
        prefix: str,
        *,
        limit: int = MAX_SUGGESTIONS,
        anywhere: bool = False,
    ) -> list[Suggestion]:
        """Everything in the catalog whose name matches a bare word being typed."""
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

        # The SONG a file carries, when the word is part of its name.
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

        # Files whose TITLE is what was typed.
        for asset in await self._titled(viewer, word, limit=min(limit, self.TITLED)):
            found.append(Suggestion(value=asset[1], opens="file", entity_id=asset[0]))

        found.sort(key=_by_closeness(folded))
        return found[:limit]

    #: How many files one dropdown offers by title. Three: a word is much more often a tag or a
    #: person, and the file rows are there to be noticed rather than to be the answer.
    TITLED = 3

    #: How many SONGS one dropdown offers. Held to the same handful as the file rows and for the
    #: same reason: a word is far more often a tag or a person than a song, and a dropdown whose
    #: top half is music has stopped answering the usual question.
    TRACKS = 3

    async def _entities_named(
        self, viewer: Viewer, word: str, *, limit: int, anywhere: bool
    ) -> list[Suggestion]:
        """The tags, people and Sites a bare word names, each with the spelling that answered."""
        found: list[Suggestion] = []
        for tag in await self._access.suggest_tags(viewer, word, limit=limit, anywhere=anywhere):
            found.append(
                Suggestion(
                    field=Field.TAGS,
                    value=tag.name,
                    # Which of its other names answered, when the tag's own name did not.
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
                    # Which spelling brought this row back, when it was not the name. A username
                    # typed off one of Sift's own screens offers the person it belongs to, and this
                    # is what says why: without it the row looks like an unrelated answer.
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
                    # Which of its other names answered, when the site's own name did not.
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
        """Add the folders a bare word names to `found`, once per value."""
        # Folders are an entity field like the rest (`in:` filters on one), so a word that names
        # a folder belongs in the same answer, in the DROPDOWN as well as in the band. A bare word
        # may rarely mean a folder, but that is about how often it is true rather than about whether
        # it is useful, and in a library where every name has a folder, typing that name and being
        # offered it is the fastest way in there is.
        for folder in await self._access.visible_folders(viewer):
            # Matched on the NAME rather than on the whole path. A path is mostly the names of its
            # parents, so matching against it offers every child of a folder whose name was typed
            # (dozens of rows that all look wrong), while the folder actually named is buried among
            # them.
            if not _matches(folder.name, folded, anywhere=anywhere):
                continue
            # A library root has an empty relative path: it IS the root, so there is no path under
            # it to name, and offered by path it would be `in:` with nothing after it.
            #
            # Skipping it is wrong too. A root is a folder somebody named, and often the one they
            # would type: a library called "redgifs archive" would offer no folder at all for that
            # word. `in:` resolves a folder by its path OR its name, so the name is a value that
            # works, and it is the only thing a root can be called.
            value = _folder_word(viewer, folder)
            # Once per value, for the same reason the `in:` list is: a name shared by two roots.
            if any(one.field is Field.IN and one.value == value for one in found):
                continue
            found.append(Suggestion(field=Field.IN, value=value))

    async def _titled(self, viewer: Viewer, word: str, *, limit: int) -> list[tuple[str, str]]:
        """Files this viewer may see whose title matches, as (id, title)."""
        page = await self._access.visible_assets(
            viewer, limit=limit, asset_filter=title_filter(word), count_total=False
        )
        # `one.asset.title`, not `one.title`. A scoped page holds VIEWS (the file plus what this
        # viewer may know about it), and the file is one level in. A `getattr` with a default would
        # read a wrong name as nothing and return an empty list on every call: no error, no empty
        # state, just a dropdown that never offered a file. A defensive default turns a wrong name
        # into silence, so there is none here.
        return [(one.asset.id, one.asset.title) for one in page.items if one.asset.title]


def _folder_word(viewer: Viewer, folder: Folder) -> str:
    """A folder as `in:` offers it: its path for an admin, its own name for anybody else."""
    return folder.rel_path if viewer.is_admin and folder.rel_path else folder.name


def _matches(name: str, folded: str, *, anywhere: bool) -> bool:
    """Whether a name answers this word. One rule, so the lists that are filtered here agree with
    the ones the database filters."""
    lowered = name.casefold()
    return folded in lowered if anywhere else lowered.startswith(folded)


def _by_closeness(folded: str) -> Callable[[Suggestion], tuple[object, ...]]:
    """Exact name, then what starts with the word, then the rest, and within each, what already
    names the most files."""

    def key(row: Suggestion) -> tuple[object, ...]:
        lowered = row.value.casefold()
        rank = 0 if lowered == folded else 1 if lowered.startswith(folded) else 2
        return (rank, -(row.count or 0), lowered)

    return key
