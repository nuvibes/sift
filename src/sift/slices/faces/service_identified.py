# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access import Viewer
from sift.kernel.content import VerdictProduct
from sift.kernel.jobs.failure_words import why_left_out
from sift.slices.faces.models import Attribution, StartersShow
from sift.slices.faces.service_visibility import Sighting, VisibilityMixin
from sift.slices.faces.store import PersonFace, StoredTrack

_SUREST_STEP = 48


def _attention_first(entry: tuple[str | None, list[Sighting]]) -> tuple[int, int, str]:
    _person_id, faces = entry
    outstanding = any(face.attribution is Attribution.SUGGESTED for face in faces)
    return _attention_key(outstanding=outstanding, name=faces[0].person_name if faces else None)


def _attention_key(*, outstanding: bool, name: str | None) -> tuple[int, int, str]:
    return (0 if outstanding else 1, 0 if name else 1, (name or "").casefold())


@dataclass(frozen=True, slots=True)
class _KnownCard:
    person_id: str | None
    name: str | None
    members: tuple[str, ...]
    counts: dict[Attribution | None, int]

    @property
    def size(self) -> int:
        return sum(self.counts.values())

    def key(self) -> tuple[int, int, str]:
        outstanding = self.counts.get(Attribution.SUGGESTED, 0) > 0
        return _attention_key(outstanding=outstanding, name=self.name)


@dataclass(frozen=True, slots=True)
class IdentifiedView:
    person_id: str | None
    person_name: str | None
    size: int
    waiting: int
    matched: int
    confirmed: int
    surest: float | None
    faces: list[Sighting]


@dataclass(frozen=True, slots=True)
class AppearancesView:
    items: list[Sighting]
    total: int
    waiting: int
    matched: int
    confirmed: int


class IdentifiedMixin(VisibilityMixin):
    async def appearances_in(self, viewer: Viewer, asset_id: str) -> list[Sighting]:
        tracks = await self._store.tracks_of(asset_id)
        names = await self._names_of(viewer, tracks)
        piles = await self._store.pile_statuses(
            [track.pile_id for track in tracks if track.pile_id and track.person_id is None]
        )
        moments = await self._store.picture_moments([track.id for track in tracks])
        turned = await self._store.turned_of(
            [track.id for track in tracks], (await self.configuration()).bar.min_frontality
        )
        return [
            await self._sighting(
                viewer, track, moments=moments, names=names, piles=piles, turned=track.id in turned
            )
            for track in tracks
        ]

    async def looked_at(self, asset_id: str) -> bool:
        if await self._store.scanned_at_of([asset_id]):
            return True
        asset = await self._content.get(asset_id)
        if asset is None or asset.media_type not in ("image", "video"):
            return True
        return bool(await self._content.verdicted_among(VerdictProduct.FACES, [asset_id]))

    async def no_look_coming(self, asset_id: str) -> str | None:
        asset = await self._content.get(asset_id)
        if asset is None or asset.probed_at is not None:
            return None
        given_up = await self._content.verdict_of(asset_id, VerdictProduct.PROBE)
        if given_up is None or given_up.transient:
            return None
        return why_left_out(given_up.code, given_up.reason)

    async def identified_people(
        self,
        viewer: Viewer,
        *,
        limit: int = 24,
        offset: int = 0,
        faces_per_card: int = 12,
        attribution: Attribution | None = None,
        marked: bool = True,
        starters: StartersShow | None = None,
        who: frozenset[str] | None = None,
    ) -> tuple[list[IdentifiedView], int]:
        cards = await self._known_cards(viewer, attribution=attribution, starters=starters, who=who)
        page = cards[max(0, offset) : max(0, offset) + limit]
        names = {member: card.name for card in page for member in card.members}
        faces = await self._card_faces(
            viewer, page, attribution=attribution, each=faces_per_card, names=names, marked=marked
        )
        surest = await self._surest_of(viewer, page)
        out: list[IdentifiedView] = []
        for card in page:
            matched = card.counts.get(Attribution.MATCHED, 0)
            out.append(
                IdentifiedView(
                    person_id=card.person_id,
                    person_name=card.name,
                    size=card.size,
                    waiting=card.counts.get(Attribution.SUGGESTED, 0),
                    matched=matched,
                    confirmed=card.counts.get(Attribution.CONFIRMED, 0),
                    surest=surest.get(card.person_id or "") if matched else None,
                    faces=faces.get(card.person_id, []),
                )
            )
        return out, len(cards)

    async def people_called(self, viewer: Viewer, words: str) -> frozenset[str] | None:
        wanted = words.strip()
        return None if not wanted else await self._store.people_called(wanted, viewer)

    async def known_people_preview(self, viewer: Viewer, *, most: int) -> tuple[list[str], int]:
        cards = await self._known_cards(viewer, attribution=None)
        page = cards[:most]
        names = {member: card.name for card in page for member in card.members}
        faces = await self._card_faces(
            viewer, page, attribution=None, each=1, names=names, marked=False
        )
        firsts = [faces[card.person_id][0].track_id for card in page if faces.get(card.person_id)]
        return firsts, len(cards)

    async def identified_for(
        self,
        viewer: Viewer,
        person_id: str,
        *,
        limit: int = 60,
        offset: int = 0,
        attributions: Collection[Attribution] | None = None,
    ) -> AppearancesView:
        if not await self.may_see_person(viewer, person_id):
            return AppearancesView(items=[], total=0, waiting=0, matched=0, confirmed=0)
        revealed = self._reveals_existence(viewer)
        counted = await self._store.face_bands(viewer.id, revealed=revealed, person_id=person_id)
        counts = counted.get(person_id, {})
        bands = None if attributions is None else {one.value for one in attributions}
        faces = await self._store.shown_faces_of_person(
            person_id,
            viewer.id,
            revealed=revealed,
            bands=bands,
            limit=max(0, limit),
            offset=max(0, offset),
        )
        return AppearancesView(
            items=await self._sightings_of(viewer, faces),
            total=sum(n for band, n in counts.items() if bands is None or band in bands),
            waiting=counts.get(Attribution.SUGGESTED.value, 0),
            matched=counts.get(Attribution.MATCHED.value, 0),
            confirmed=counts.get(Attribution.CONFIRMED.value, 0),
        )

    async def _faces_for(
        self, viewer: Viewer, person_id: str, *, attributions: Collection[Attribution] | None
    ) -> list[PersonFace]:
        if not await self.may_see_person(viewer, person_id):
            return []
        faces = await self._store.faces_of_person(person_id)
        shown = await self._shown_of(viewer, [face.asset_id for face in faces])
        return [
            face
            for face in faces
            if face.asset_id in shown and (attributions is None or face.attribution in attributions)
        ]

    async def _sightings_of(self, viewer: Viewer, faces: Sequence[PersonFace]) -> list[Sighting]:
        wanted = [face.track_id for face in faces]
        tracks = await self._store.tracks(wanted)
        shown = await self._shown_of(viewer, [face.asset_id for face in faces])
        found = [tracks[one] for one in wanted if one in tracks and tracks[one].asset_id in shown]
        names = await self._names_of(viewer, found)
        references = await self._store.reference_tracks([track.id for track in found])
        moments = await self._store.picture_moments([track.id for track in found])
        return [
            await self._sighting(
                viewer,
                track,
                moments=moments,
                names=names,
                references=references,
                locked=shown[track.asset_id],
                named_when_locked=True,
            )
            for track in found
        ]

    async def position_of_appearance(
        self,
        viewer: Viewer,
        person_id: str,
        track_id: str,
        *,
        attributions: Collection[Attribution] | None = None,
    ) -> int | None:
        theirs = await self._faces_for(viewer, person_id, attributions=attributions)
        for index, face in enumerate(theirs):
            if face.track_id == track_id:
                return index
        return None

    async def starters_apart(
        self,
        viewer: Viewer,
        *,
        attribution: Attribution | None = None,
        who: frozenset[str] | None = None,
    ) -> tuple[int, int]:
        cards = await self._known_cards(viewer, attribution=attribution, who=who)
        apart = await self._starters_only()
        only = sum(1 for card in cards if card.person_id in apart)
        rest = sum(
            1 for card in cards if card.person_id is not None and card.person_id not in apart
        )
        return only, rest

    async def _starters_only(self) -> frozenset[str]:
        configured = await self.configuration()
        gallery = await self._gallery_for(configured.groups, configured.recognizer)
        return gallery.starters_only

    async def _known_cards(
        self,
        viewer: Viewer,
        *,
        attribution: Attribution | None,
        starters: StartersShow | None = None,
        who: frozenset[str] | None = None,
    ) -> list[_KnownCard]:
        bands = await self._store.face_bands(viewer.id, revealed=self._reveals_existence(viewer))
        nameable = (
            bands
            if viewer.show_hidden or not self._reveals_existence(viewer)
            else await self._store.face_bands(viewer.id, revealed=False)
        )
        names = await self._names_for(viewer, [one for one in bands if one in nameable])
        named: list[_KnownCard] = []
        withheld: list[str] = []
        hidden_counts: dict[Attribution | None, int] = {}
        for person_id in sorted(bands):
            name = names.get(person_id)
            if name is None:
                withheld.append(person_id)
                hidden_counts[None] = hidden_counts.get(None, 0) + sum(bands[person_id].values())
                continue
            counts: dict[Attribution | None, int] = {}
            for band, count in bands[person_id].items():
                kind = Attribution(band) if band else None
                counts[kind] = counts.get(kind, 0) + count
            named.append(_KnownCard(person_id, name, (person_id,), counts))
        cards = named
        if withheld:
            cards = [*named, _KnownCard(None, None, tuple(withheld), hidden_counts)]
        if attribution is not None:
            cards = [
                replace(card, counts={attribution: card.counts[attribution]})
                for card in cards
                if card.counts.get(attribution, 0) > 0
            ]
        if starters is not None:
            apart = await self._starters_only()
            wanted = starters is StartersShow.ONLY
            cards = [
                card
                for card in cards
                if card.person_id is not None and (card.person_id in apart) is wanted
            ]
        if who is not None:
            cards = [card for card in cards if card.person_id is not None and card.person_id in who]
        return sorted(cards, key=_KnownCard.key)

    async def _card_faces(
        self,
        viewer: Viewer,
        cards: Sequence[_KnownCard],
        *,
        attribution: Attribution | None,
        each: int,
        names: dict[str, str | None],
        marked: bool,
    ) -> dict[str | None, list[Sighting]]:
        wanted = [member for card in cards for member in card.members]
        heads = await self._store.attributed_heads(wanted, attribution=attribution, each=each)
        by_member: dict[str, list[StoredTrack]] = {}
        for track in heads:
            by_member.setdefault(str(track.person_id), []).append(track)
        shown = await self._shown_of(viewer, [track.asset_id for track in heads])
        chosen: dict[str | None, list[StoredTrack]] = {}
        for card in cards:
            members = set(card.members)
            tracks = [track for track in heads if track.person_id in members]
            picked = [track for track in tracks if track.asset_id in shown][:each]
            everything_read = all(len(by_member.get(member, [])) < each for member in card.members)
            if len(picked) < min(each, card.size) and not everything_read:
                picked, shown = await self._read_on(
                    viewer, card, attribution=attribution, each=each, shown=shown
                )
            chosen[card.person_id] = picked
        every = [track.id for picked in chosen.values() for track in picked]
        references = await self._store.reference_tracks(every) if marked else set()
        moments = await self._store.picture_moments(every)
        return {
            person_id: [
                await self._sighting(
                    viewer,
                    track,
                    moments=moments,
                    names=names,
                    references=references,
                    locked=shown[track.asset_id],
                )
                for track in picked
            ]
            for person_id, picked in chosen.items()
        }

    async def _read_on(
        self,
        viewer: Viewer,
        card: _KnownCard,
        *,
        attribution: Attribution | None,
        each: int,
        shown: dict[str, bool],
    ) -> tuple[list[StoredTrack], dict[str, bool]]:
        picked: list[StoredTrack] = []
        seen = dict(shown)
        offset = 0
        step = max(each * 4, 48)
        while len(picked) < each:
            page = await self._store.attributed_page(
                card.members, attribution=attribution, limit=step, offset=offset
            )
            if not page:
                break
            seen.update(await self._shown_of(viewer, [track.asset_id for track in page]))
            picked.extend(track for track in page if track.asset_id in seen)
            offset += step
        return picked[:each], seen

    async def _surest_of(
        self, viewer: Viewer, cards: Sequence[_KnownCard]
    ) -> dict[str, float | None]:
        person_ids = [
            card.person_id
            for card in cards
            if card.person_id is not None and card.counts.get(Attribution.MATCHED, 0)
        ]
        heads = await self._store.surest_matched_heads(person_ids, each=_SUREST_STEP)
        shown = await self._shown_of(
            viewer, [track.asset_id for tracks in heads.values() for track in tracks]
        )
        found: dict[str, float | None] = {}
        for person_id in person_ids:
            tracks = heads.get(person_id, [])
            first = next((track for track in tracks if track.asset_id in shown), None)
            if first is not None:
                found[person_id] = first.confidence
            elif len(tracks) < _SUREST_STEP:
                found[person_id] = None
            else:
                found[person_id] = await self._surest(viewer, person_id)
        return found

    async def _surest(self, viewer: Viewer, person_id: str) -> float | None:
        offset = 0
        step = _SUREST_STEP
        while True:
            page = await self._store.surest_matched(person_id, limit=step, offset=offset)
            if not page:
                return None
            shown = await self._shown_of(viewer, [track.asset_id for track in page])
            for track in page:
                if track.asset_id in shown:
                    return track.confidence
            offset += step

    async def position_of_identified(
        self,
        viewer: Viewer,
        person_id: str,
        *,
        attribution: Attribution | None = None,
        starters: StartersShow | None = None,
        who: frozenset[str] | None = None,
    ) -> int | None:
        cards = await self._known_cards(viewer, attribution=attribution, starters=starters, who=who)
        for index, card in enumerate(cards):
            if card.person_id is not None and card.person_id == person_id:
                return index
        return None
