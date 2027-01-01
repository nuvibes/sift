# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import base64
import json
import struct
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from sift.kernel.access import AnyOf, AssetFilter, Not, Repository, Viewer, Where
from sift.kernel.access.catalog import attribution_of_files, refused_here
from sift.kernel.content.identity import Asset
from sift.kernel.db import Database
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.seams import SavedFilterSeam
from sift.slices.swap import store
from sift.slices.swap.models import (
    MAX_FACES_PER_PERSON,
    MAX_NAMES_PER_PERSON,
    MAX_OFFER_PICTURES,
    MAX_PICTURE_TEXT,
    MAX_SONG_NAME,
    Chosen,
    FileKind,
    Offer,
    OfferedFace,
    OfferedFaces,
    OfferedFile,
    OfferedPerson,
    OfferedSite,
    OfferedSong,
)
from sift.slices.swap.transfer import NEVER_SENT_MIMES

LEAF_OF_KIND: Mapping[str, str] = {
    "person": "people",
    "site": "sites",
    "tag": "tags",
    "collection": "collections",
    "photo_set": "photo_sets",
    "song": "songs",
    "asset": "assets",
}

FOLDER_KIND = "folder"


def reach_of(picks: Sequence[Chosen], *, groups_before: int = 0) -> AssetFilter | None:
    leaves: dict[str, list[str]] = {}
    folders: list[str] = []
    for one in picks:
        if one.kind == FOLDER_KIND:
            folders.append(one.id)
        else:
            leaves.setdefault(LEAF_OF_KIND[one.kind], []).append(one.id)
    members = [Where(key, tuple(ids)) for key, ids in leaves.items()]
    if folders:
        members.append(Where(FOLDER_KIND, (groups_before,)))
    if not members:
        return None
    return AssetFilter(
        where=AnyOf(tuple(members)), folder_scope=(tuple(folders),) if folders else ()
    )


FINGERPRINTS_ONLY = "facial_fingerprints"

NOT_KEPT_LOCAL = Not(Where("enrichment", ("local",)))

NOT_KEPT_FROM_SWAPS = Not(Where("kept_from_swaps"))

OFFER_ORDER = "oldest"

_WORD: Mapping[str, str] = {"video": "clip", "image": "picture", "gif": "GIF"}

_KINDS: Mapping[str, FileKind] = {"video": "video", "image": "image", "gif": "gif"}


class FaceDescriptions(Protocol):
    async def descriptions(
        self, person_ids: Sequence[str], *, peer_model: str | None = None
    ) -> Mapping[str, OfferedFaces] | None: ...


@dataclass(frozen=True, slots=True)
class Offered:
    asset: Asset
    people: tuple[str, ...] = ()
    site: str | None = None
    username: str | None = None
    name: str | None = None
    song: OfferedSong | None = None


@dataclass(frozen=True, slots=True)
class OfferedName:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Selection:
    files: tuple[Offered, ...] = ()
    people: tuple[OfferedName, ...] = ()
    fingerprints: tuple[OfferedName, ...] = ()


@dataclass(frozen=True, slots=True)
class PersonFacts:
    id: str
    name: str
    aliases: tuple[str, ...] = ()
    boxes: tuple[str, ...] = ()
    faces: OfferedFaces | None = None


async def files_of(
    access: Repository,
    database: Database,
    search: SavedFilterSeam,
    viewer: Viewer,
    chosen: Sequence[Chosen],
    *,
    only: Collection[str] | None = None,
) -> Selection:
    reader = await swap_reader(access, viewer)
    if reader is None:
        return Selection()
    seen = await _offered_assets(access, search, reader, chosen)
    if only is not None:
        seen = {key: asset for key, asset in seen.items() if key in only}
    assets = sorted(seen.values(), key=lambda asset: (asset.added_at, asset.id))

    chosen_people = list(dict.fromkeys(one.id for one in chosen if one.kind == "person"))
    visible = await access.visible_people(reader, chosen_people) if chosen_people else {}
    attributed = await attribution_of_files(database, [asset.id for asset in assets])
    on_disk = await _names_on_disk(access, reader, [asset.id for asset in assets])
    songs = await _songs_of(access, database, reader, [asset.id for asset in assets])

    order = [person_id for person_id in chosen_people if person_id in visible]
    files: list[Offered] = []
    named: set[str] = set()
    for asset in assets:
        carried = attributed.get(asset.id, [])
        on = {one.id for one in carried if one.kind == "person"}
        people = tuple(person_id for person_id in order if person_id in on)
        named.update(people)
        filings = [one for one in carried if one.kind == "username"]
        filed = next((one for one in filings if one.site), filings[0] if filings else None)
        files.append(
            Offered(
                asset=asset,
                people=people,
                site=filed.site if filed is not None else None,
                username=(filed.name or None) if filed is not None else None,
                name=on_disk.get(asset.id) or asset.original_filename or None,
                song=songs.get(asset.id),
            )
        )
    offered = tuple(
        OfferedName(id=person_id, name=visible[person_id].name)
        for person_id in order
        if person_id in named
    )
    return Selection(
        files=tuple(files),
        people=offered,
        fingerprints=await _fingerprints_of(
            access, database, reader, chosen, {one.id for one in offered}
        ),
    )


async def swap_reader(access: Repository, viewer: Viewer) -> Viewer | None:
    return await access.load_viewer(viewer.id, show_hidden=True)


async def _offered_assets(
    access: Repository, search: SavedFilterSeam, reader: Viewer, chosen: Sequence[Chosen]
) -> dict[str, Asset]:
    seen: dict[str, Asset] = {}
    for narrowing in await chosen_filters(search, reader, chosen):
        refusing = narrowing.also(NOT_KEPT_LOCAL).also(NOT_KEPT_FROM_SWAPS)
        async for asset in files_within(access, reader, refusing):
            if asset.mime in NEVER_SENT_MIMES:
                continue
            seen.setdefault(asset.id, asset)
    return seen


async def chosen_filters(
    search: SavedFilterSeam, reader: Viewer, chosen: Sequence[Chosen]
) -> list[AssetFilter]:
    saved = [one.id for one in chosen if one.kind == "filter"]
    entities = [one for one in chosen if one.kind not in ("filter", FINGERPRINTS_ONLY)]
    union = reach_of(entities)
    filters: list[AssetFilter] = [] if union is None else [union]
    for saved_id in saved:
        found = await search.saved_filter(reader, saved_id)
        if found is not None:
            filters.append(found)
    return filters


async def weigh(
    access: Repository, search: SavedFilterSeam, viewer: Viewer, chosen: Sequence[Chosen]
) -> tuple[int, int]:
    reader = await swap_reader(access, viewer)
    if reader is None:
        return 0, 0
    seen = await _offered_assets(access, search, reader, chosen)
    return len(seen), sum(max(0, asset.size_bytes or 0) for asset in seen.values())


async def _fingerprints_of(
    access: Repository,
    database: Database,
    opened: Viewer,
    chosen: Sequence[Chosen],
    offered: set[str],
) -> tuple[OfferedName, ...]:
    wanted = list(
        dict.fromkeys(one.id for one in chosen if one.kind == FINGERPRINTS_ONLY and one.id)
    )
    wanted = [person_id for person_id in wanted if person_id not in offered]
    if not wanted:
        return ()
    visible = await access.visible_people(opened, wanted)
    named: list[OfferedName] = []
    for person_id in wanted:
        seen = visible.get(person_id)
        if seen is None:
            continue
        if await refused_here(database, "swap", "person", person_id) or await refused_here(
            database, "enrich", "person", person_id
        ):
            continue
        named.append(OfferedName(id=person_id, name=seen.name))
    return tuple(named)


async def files_within(
    access: Repository, viewer: Viewer, narrowed: AssetFilter
) -> AsyncIterator[Asset]:
    after: str | None = None
    while True:
        page = await access.visible_assets(
            viewer,
            limit=MAX_PAGE_SIZE,
            asset_filter=narrowed,
            sort=OFFER_ORDER,
            after=after,
        )
        for item in page.items:
            yield item.asset
        if len(page.items) < MAX_PAGE_SIZE:
            return
        after = page.items[-1].asset.id


async def people_of(
    database: Database,
    selection: Selection,
    *,
    viewer: Viewer | None = None,
    faces: FaceDescriptions | None = None,
    peer_model: str | None = None,
) -> list[PersonFacts]:
    everyone = (*selection.people, *selection.fingerprints)
    ids = [one.id for one in everyone]
    if not ids:
        return []
    aliases = await store.aliases_of_people(database, ids, viewer)
    boxes = await store.box_ids_of_people(database, ids)
    described = (
        await faces.descriptions(ids, peer_model=peer_model) if faces is not None else None
    ) or {}
    alone = {one.id for one in selection.fingerprints}
    return [
        PersonFacts(
            id=one.id,
            name=one.name,
            aliases=tuple(aliases.get(one.id, ())),
            boxes=tuple(boxes.get(one.id, ())),
            faces=described.get(one.id),
        )
        for one in everyone
        if one.id not in alone or _has_faces(described.get(one.id))
    ]


def _has_faces(faces: OfferedFaces | None) -> bool:
    return faces is not None and len(faces.faces) > 0


def faces_of(
    recognizer: str,
    dimension: int,
    references: Sequence[tuple[str, float, Sequence[float]]],
    *,
    pictures: Mapping[str, bytes] | None = None,
) -> OfferedFaces:
    usable = [one for one in references if len(one[2]) == dimension]
    best = sorted(usable, key=lambda one: (-one[1], one[0]))[:MAX_FACES_PER_PERSON]
    return OfferedFaces(
        recognizer=recognizer,
        dimension=dimension,
        faces=[
            OfferedFace(
                digest=digest,
                quality=round(quality, 4),
                vector=base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii"),
                picture=_picture_text((pictures or {}).get(digest)),
            )
            for digest, quality, vector in best
        ],
        confirmed=len(references),
    )


def _picture_text(picture: bytes | None) -> str | None:
    if not picture:
        return None
    text = base64.b64encode(picture).decode("ascii")
    return text if len(text) <= MAX_PICTURE_TEXT else None


def _within_budget(people: Sequence[PersonFacts]) -> list[OfferedFaces | None]:
    spent = 0
    kept: list[OfferedFaces | None] = []
    for one in people:
        if one.faces is None:
            kept.append(None)
            continue
        faces: list[OfferedFace] = []
        for face in one.faces.faces:
            cost = len(face.picture or "")
            if cost and spent + cost > MAX_OFFER_PICTURES:
                face = face.model_copy(update={"picture": None})
                cost = 0
            spent += cost
            faces.append(face)
        kept.append(one.faces.model_copy(update={"faces": faces}))
    return kept


_SONGS_OF_FILES = (
    "SELECT asset_id, song_id FROM song_files WHERE asset_id IN (SELECT value FROM json_each(?))"
)


async def _songs_of(
    access: Repository, database: Database, viewer: Viewer, ids: Sequence[str]
) -> dict[str, OfferedSong]:
    on: dict[str, str] = {}
    for start in range(0, len(ids), _NAMES_PER_READ):
        rows = await database.fetch_all(
            _SONGS_OF_FILES, (json.dumps(list(ids[start : start + _NAMES_PER_READ])),)
        )
        on.update({str(row["asset_id"]): str(row["song_id"]) for row in rows})
    said: dict[str, OfferedSong | None] = {}
    for song_id in dict.fromkeys(on.values()):
        seen = await access.visible_song(viewer, song_id)
        name = seen.name.strip()[:MAX_SONG_NAME] if seen is not None and not seen.locked else ""
        said[song_id] = (
            OfferedSong(
                name=name,
                artists=[one[:MAX_SONG_NAME] for _id, one in seen.artists][:MAX_NAMES_PER_PERSON]
                if seen
                else [],
                recording=(seen.recording_id or None) if seen else None,
            )
            if name
            else None
        )
    return {asset_id: song for asset_id, song_id in on.items() if (song := said[song_id])}


_NAMES_PER_READ = MAX_PAGE_SIZE


async def _names_on_disk(access: Repository, viewer: Viewer, ids: Sequence[str]) -> dict[str, str]:
    names: dict[str, str] = {}
    for start in range(0, len(ids), _NAMES_PER_READ):
        names.update(await access.names_on_disk(viewer, ids[start : start + _NAMES_PER_READ]))
    return names


def _leaf(name: str | None) -> str | None:
    if not name:
        return None
    leaf = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return leaf[:255] or None


def build(
    selection: Selection, people: Sequence[PersonFacts], *, share_boxes: bool = True
) -> Offer:
    index = {one.id: position for position, one in enumerate(people)}

    under: dict[str, list[str]] = {}
    loose: dict[str | None, list[str]] = {}
    for one in selection.files:
        placed = [person_id for person_id in one.people if person_id in index]
        for person_id in placed:
            under.setdefault(person_id, []).append(one.asset.id)
        if not placed:
            loose.setdefault(one.site, []).append(one.asset.id)
    places = {
        (group_key, asset_id): number
        for group_key, group in (
            *((("person", key), ids) for key, ids in under.items()),
            *((("site", key), ids) for key, ids in loose.items()),
        )
        for number, asset_id in enumerate(group, start=1)
    }

    files: list[OfferedFile] = []
    sites: dict[str, None] = {}
    for one in selection.files:
        asset = one.asset
        placed = [person_id for person_id in one.people if person_id in index]
        if placed:
            head: str | None = people[index[placed[0]]].name
            key: tuple[str, str | None] = ("person", placed[0])
            count = len(under[placed[0]])
        else:
            head = one.site
            key = ("site", one.site)
            count = len(loose[one.site])
        if one.site:
            sites.setdefault(one.site, None)
        files.append(
            OfferedFile(
                key=asset.id,
                oshash=asset.oshash,
                size=max(0, asset.size_bytes or 0),
                identity=asset.identity,
                video_phash=asset.video_phash if asset.media_type == "video" else None,
                phash=asset.phash if asset.media_type == "image" else None,
                fingerprint_version=asset.fingerprint_version,
                duration_ms=asset.duration_ms,
                kind=_kind(asset.media_type),
                width=asset.width,
                height=asset.height,
                title=title(head, asset.media_type, places[(key, asset.id)], count),
                site=one.site,
                username=one.username,
                people=[index[person_id] for person_id in placed],
                name=_leaf(one.name),
                song=one.song,
            )
        )

    return Offer(
        files=files,
        people=[
            OfferedPerson(
                name=one.name,
                aliases=list(one.aliases),
                boxes=list(one.boxes) if share_boxes else [],
                faces=faces,
            )
            for one, faces in zip(people, _within_budget(people), strict=True)
        ],
        sites=[OfferedSite(name=name) for name in sites],
    )


def title(head: str | None, media_type: str, place: int, count: int) -> str:
    word = _WORD[media_type]
    if head is None:
        return f"{word[:1].upper()}{word[1:]} {place} of {count}"
    return f"{head}, {word} {place} of {count}"


def _kind(media_type: str) -> FileKind:
    return _KINDS[media_type]


async def offer_for(
    access: Repository,
    database: Database,
    search: SavedFilterSeam,
    viewer: Viewer,
    chosen: Sequence[Chosen],
    *,
    share_boxes: bool = True,
    faces: FaceDescriptions | None = None,
    peer_model: str | None = None,
    only: Collection[str] | None = None,
) -> Offer:
    selection = await files_of(access, database, search, viewer, chosen, only=only)
    people = await people_of(database, selection, viewer=viewer, faces=faces, peer_model=peer_model)
    return build(selection, people, share_boxes=share_boxes)
