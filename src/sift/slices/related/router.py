# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from sift.kernel import wiring
from sift.kernel.access import (
    CollectionView,
    EntityNarrowing,
    PersonSuggestion,
    PhotoSetView,
    Repository,
    SiteSuggestion,
    SongView,
    TagSuggestion,
    Viewer,
    related_filter,
)
from sift.kernel.seams import DisagreementSeam
from sift.slices.auth import current_viewer
from sift.slices.related.models import RelatedCounts

router = APIRouter(tags=["related"])

TABS_FOR: dict[str, tuple[str, ...]] = {
    "person": ("files", "photo_sets", "loops", "tags", "sites", "collections", "songs", "people"),
    "tag": (
        "files",
        "photo_sets",
        "loops",
        "tags_within",
        "people",
        "sites",
        "collections",
        "songs",
    ),
    "site": (
        "files",
        "photo_sets",
        "loops",
        "sites_within",
        "people",
        "tags",
        "collections",
        "songs",
    ),
    "collection": ("files", "loops", "people", "tags", "sites", "songs"),
    "photo_set": ("files", "people", "tags", "sites"),
    "song": ("files", "loops", "people", "tags", "sites", "collections"),
}

Ask = Callable[[], Awaitable[int]]

_RESOLVE: dict[str, Callable[[Repository, Viewer, str], Awaitable[object | None]]] = {
    "person": lambda access, viewer, one: access.visible_person(viewer, one),
    "tag": lambda access, viewer, one: access.visible_tag(viewer, one),
    "site": lambda access, viewer, one: access.visible_site(viewer, one),
    "collection": lambda access, viewer, one: access.visible_collection(viewer, one),
    "photo_set": lambda access, viewer, one: access.visible_photo_set(viewer, one),
    "song": lambda access, viewer, one: access.visible_song(viewer, one),
}

_ONE = 1


def _disagreement_seam(request: Request) -> DisagreementSeam:
    return wiring.part_of(request, wiring.DISAGREEMENTS)


@router.get("/related/{kind}/{entity_id}")
async def related_counts(
    kind: str,
    entity_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    waiting: Annotated[DisagreementSeam, Depends(_disagreement_seam)],
) -> RelatedCounts:
    """Every number on one entity page's tab strip; an unknown kind is refused."""
    wanted = TABS_FOR.get(kind)
    if wanted is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown kind {kind!r}")

    subject = await _RESOLVE[kind](access, viewer, entity_id)
    counts = RelatedCounts()
    if subject is None:
        await _count_by_listing(counts, wanted, kind, entity_id, access, viewer)
    else:
        counts.files, counts.files_bytes = _files_of(subject)
        cells = (await access.card_counts(viewer, kind, [entity_id]))[entity_id]
        for wall in wanted:
            if wall in cells:
                setattr(counts, wall, cells[wall])
        rest = [wall for wall in wanted if wall != "files" and wall not in cells]
        await _count_by_listing(counts, rest, kind, entity_id, access, viewer, subject=subject)
    counts.disagreements, counts.disagreement_boxes = await waiting.disagreement_mark(
        viewer, kind, entity_id
    )
    return counts


def _files_of(subject: object) -> tuple[int, int]:
    match subject:
        case PersonSuggestion() | SiteSuggestion() | TagSuggestion():
            return subject.asset_count, subject.size_bytes
        case CollectionView() | PhotoSetView() | SongView():
            return subject.item_count, subject.size_bytes
    raise TypeError(f"no files count on {type(subject).__name__}")


async def _count_by_listing(
    counts: RelatedCounts,
    wanted: tuple[str, ...] | list[str],
    kind: str,
    entity_id: str,
    access: Repository,
    viewer: Viewer,
    *,
    subject: object | None = None,
) -> None:
    narrowing = related_filter(**{kind: entity_id})

    async def files() -> int:
        page = await access.visible_assets(viewer, limit=_ONE, asset_filter=narrowing)
        counts.files_bytes = page.total_bytes
        return page.total

    walls: dict[str, Ask] = {
        "files": files,
        "photo_sets": lambda: _total(
            access.list_photo_sets(viewer, limit=_ONE, asset_filter=narrowing)
        ),
        "loops": lambda: _total(
            access.list_loops(
                viewer,
                limit=_ONE,
                asset_filter=related_filter() if kind == "tag" else narrowing,
                tag=entity_id if kind == "tag" else None,
            )
        ),
        "sites_within": lambda: _total(access.list_sites(viewer, "", limit=_ONE, parent=entity_id)),
        "tags_within": lambda: _total(
            access.list_tags(
                viewer,
                limit=_ONE,
                narrowing=EntityNarrowing.of(
                    "tag", {"parent": [entity_id]}, is_admin=viewer.is_admin
                ),
            )
        ),
        "tags": lambda: _total(access.list_tags(viewer, limit=_ONE, asset_filter=narrowing)),
        "sites": lambda: _total(access.list_sites(viewer, "", limit=_ONE, asset_filter=narrowing)),
        "collections": lambda: _total(
            access.list_collections(viewer, limit=_ONE, asset_filter=narrowing)
        ),
        "songs": lambda: _total(access.list_songs(viewer, limit=_ONE, asset_filter=narrowing)),
        "people": lambda: _people(access, viewer, kind, entity_id, narrowing, subject),
    }

    for wall in wanted:
        setattr(counts, wall, await walls[wall]())


async def _total(page: Coroutine[Any, Any, Any]) -> int:
    return int((await page).total)


async def _people(
    access: Repository,
    viewer: Viewer,
    kind: str,
    entity_id: str,
    narrowing: object,
    subject: object | None,
) -> int:
    if kind != "person":
        page = await access.suggest_people(viewer, "", limit=_ONE, asset_filter=narrowing)  # type: ignore[arg-type]
        return page.total
    page = await access.suggest_people(
        viewer, "", limit=_ONE, asset_filter=related_filter(person=entity_id)
    )
    if page.total == 0:
        return 0
    return page.total - 1 if subject is not None else page.total
