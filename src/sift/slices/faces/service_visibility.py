# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access import Actionable, Viewer
from sift.kernel.access.viewer import reveals_existence
from sift.slices.faces import tuning
from sift.slices.faces.models import Attribution, NamedBy, PileStatus
from sift.slices.faces.service_base import FaceServiceBase
from sift.slices.faces.store import StoredTrack


@dataclass(frozen=True, slots=True)
class FaceVisibility:
    concealed: bool


@dataclass(frozen=True, slots=True)
class Sighting:
    track_id: str
    asset_id: str
    started_ms: int
    ended_ms: int
    picture_ms: int
    person_id: str | None
    person_name: str | None
    confidence: float | None
    attribution: Attribution | None
    named_by: NamedBy | None = None

    teachable: bool = True

    locked: bool = False

    is_reference: bool = False

    pile_id: str | None = None

    pile_status: PileStatus | None = None

    turned: bool = False


class VisibilityMixin(FaceServiceBase):
    async def viewer_for(self, user_id: str) -> Viewer | None:
        return await self._repository.load_viewer(user_id, show_hidden=True)

    async def name_of(self, viewer: Viewer, person_id: str) -> str | None:
        found = await self._repository.visible_person(viewer, person_id)
        return found.name if found is not None else None

    def _reveals_existence(self, viewer: Viewer) -> bool:
        return reveals_existence(viewer)

    async def may_see_person(self, viewer: Viewer, person_id: str) -> bool:
        return await self._repository.visible_person(viewer, person_id) is not None

    async def touchable_faces(self, viewer: Viewer, track_ids: Sequence[str]) -> Actionable:
        wanted = list(dict.fromkeys(track_ids))
        found = await self._store.tracks(wanted)
        tracks = {track_id: found.get(track_id) for track_id in wanted}
        by_asset = await self._repository.actionable_of(
            viewer, [track.asset_id for track in tracks.values() if track is not None]
        )
        allowed: list[str] = []
        concealed: list[str] = []
        refused: list[str] = []
        for track_id in wanted:
            track = tracks[track_id]
            if track is None:
                refused.append(track_id)
            elif track.asset_id in by_asset.allowed:
                allowed.append(track_id)
            elif track.asset_id in by_asset.concealed:
                concealed.append(track_id)
            else:
                refused.append(track_id)
        return Actionable(
            allowed=tuple(allowed), concealed=tuple(concealed), refused=tuple(refused)
        )

    async def naming_in(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]
    ) -> dict[str, int]:
        actionable = await self._repository.actionable_of(viewer, asset_ids)
        return await self._store.faces_naming(person_id, actionable.allowed)

    async def _shown_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, bool]:
        found = await self._repository.standing_of(viewer, asset_ids)
        if self._repository.reveals_named_rows(viewer):
            return dict.fromkeys(found, False)
        return found

    async def _names_of(
        self, viewer: Viewer, tracks: Sequence[StoredTrack]
    ) -> dict[str, str | None]:
        return await self._names_for(
            viewer, [track.person_id for track in tracks if track.person_id is not None]
        )

    async def _names_for(self, viewer: Viewer, person_ids: Sequence[str]) -> dict[str, str | None]:
        wanted = set(person_ids)
        if not wanted:
            return {}
        found = await self._repository.visible_people(viewer, sorted(wanted))
        return {one: found[one].name if one in found else None for one in wanted}

    async def _sighting(
        self,
        viewer: Viewer,
        track: StoredTrack,
        *,
        moments: Mapping[str, int],
        names: dict[str, str | None] | None = None,
        references: set[str] | None = None,
        locked: bool = False,
        named_when_locked: bool = False,
        piles: dict[str, PileStatus] | None = None,
        turned: bool = False,
    ) -> Sighting:
        named: str | None = None
        if track.person_id is not None and (named_when_locked or not locked):
            if names is not None and track.person_id in names:
                named = names[track.person_id]
            else:
                found = await self._repository.visible_person(viewer, track.person_id)
                named = found.name if found is not None else None
                if names is not None:
                    names[track.person_id] = named
        return Sighting(
            track_id=track.id,
            asset_id=track.asset_id,
            started_ms=track.started_ms,
            ended_ms=track.ended_ms,
            picture_ms=moments.get(track.id, track.started_ms),
            person_id=track.person_id if named is not None else None,
            person_name=named,
            confidence=track.confidence if named is not None else None,
            attribution=track.attribution if named is not None else None,
            named_by=track.named_by if named is not None else None,
            teachable=track.quality >= tuning.REFERENCE_QUALITY,
            is_reference=references is not None and track.id in references,
            locked=locked,
            pile_id=track.pile_id if track.person_id is None else None,
            pile_status=(
                piles.get(track.pile_id)
                if piles is not None and track.pile_id is not None and track.person_id is None
                else None
            ),
            turned=turned,
        )

    async def see_face(self, viewer: Viewer, track_id: str) -> FaceVisibility | None:
        track = await self._store.track(track_id)
        if track is None:
            return None
        return await self._see_file(viewer, track.asset_id)

    async def see_crop(self, viewer: Viewer, track_id: str) -> tuple[FaceVisibility, str] | None:
        found = await self._store.crop_of(track_id)
        if found is None:
            return None
        asset_id, crop_path = found
        seen = await self._see_file(viewer, asset_id)
        if seen is None or crop_path is None:
            return None
        return seen, crop_path

    async def _see_file(self, viewer: Viewer, asset_id: str) -> FaceVisibility | None:
        view = await self._repository.get_asset(viewer, asset_id)
        if view is None:
            return None
        if (
            view.concealed
            and not viewer.show_hidden
            and not await self._repository.can_view(viewer, asset_id)
        ):
            return None
        return FaceVisibility(concealed=view.concealed)

    async def may_see_crop(self, viewer: Viewer, track_id: str) -> bool:
        track = await self._store.track(track_id)
        if track is None:
            return False
        return await self._repository.can_view(viewer, track.asset_id)
