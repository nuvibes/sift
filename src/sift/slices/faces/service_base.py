# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, Protocol

from sift.kernel import media
from sift.kernel.access import Repository
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, VerdictProduct
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.memo import PacedAnswer
from sift.kernel.refused import Answered
from sift.kernel.sampling import FACE_SAMPLING_VERSION
from sift.kernel.seams import ReindexSeam
from sift.kernel.threads import in_turn
from sift.kernel.workbench import Recorder
from sift.slices.faces import detect, frames, matching, tuning, weights
from sift.slices.faces import settings as face_settings
from sift.slices.faces.models import Depth, ScanStatus
from sift.slices.faces.pipeline import Bar
from sift.slices.faces.recognize import Recognizer
from sift.slices.faces.runner import RunnerLike
from sift.slices.faces.store import Store, StoredTrack

log = get_logger(__name__)

_SETTLED_PER_WRITE = 200


def _face_answered(person_id: str, asset_id: str, how: str) -> dict[str, str]:
    return {"person_id": person_id, "asset_id": asset_id, "how": how}


FACES_SWITCHED_OFF = "Facial recognition is off. Turn it on in Settings > Faces."


class FacesDisabled(Answered):
    status = 409
    says = FACES_SWITCHED_OFF


class SettingsReader(Protocol):
    async def get_app(self, key: str) -> Any: ...


@dataclass(frozen=True, slots=True)
class Configured:
    family: str
    device: str
    depth: Depth
    level: tuple[int, float, float]
    sampling: float
    suggest_above: float
    attach_above: float
    groups: int
    budget_seconds: float | None

    @property
    def bar(self) -> Bar:
        return Bar.of(self.level)

    @property
    def density(self) -> float:
        return self.sampling * (face_settings.DEEP_FACTOR if self.depth is Depth.DEEP else 1.0)

    @property
    def recognizer(self) -> str:
        return weights.pairing(self.family)[1].revision

    def pinned(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "device": self.device,
            "depth": self.depth.value,
            "level": list(self.level),
            "sampling": self.sampling,
        }

    def with_pinned(self, kept: Mapping[str, Any]) -> Configured:
        level = kept.get("level")
        return replace(
            self,
            family=str(kept.get("family", self.family)),
            device=str(kept.get("device", self.device)),
            depth=Depth(str(kept.get("depth", self.depth.value))),
            level=(int(level[0]), float(level[1]), float(level[2])) if level else self.level,
            sampling=float(kept.get("sampling", self.sampling)),
        )

    @property
    def digest(self) -> str:
        from sift.kernel.content.hashing import fingerprint

        return fingerprint(f"{self.shape}|{self.depth}|{self.density}")

    @property
    def shape(self) -> str:
        from sift.kernel.content.hashing import fingerprint

        return fingerprint(
            f"{_SLOT_THE_FAMILY_HELD}|{_SLOT_THE_FLOOR_HELD}|"
            f"{self.bar.min_sharpness}|{self.bar.min_frontality}|{tuning.MIN_CONTAINMENT}|"
            f"{FACE_SAMPLING_VERSION}|{tuning.QUALITY_VERSION}"
        )


_SLOT_THE_FAMILY_HELD = "accurate"

_SLOT_THE_FLOOR_HELD = tuning.MIN_PIXELS


def _standing(tracks: Sequence[StoredTrack]) -> tuple[ScanStatus, int]:
    identified = sum(1 for track in tracks if track.person_id is not None)
    return status_of(len(tracks), identified), identified


def status_of(tracks: int, identified: int) -> ScanStatus:
    if tracks == 0:
        return ScanStatus.NO_FACES
    if identified == 0:
        return ScanStatus.NONE_IDENTIFIED
    if identified >= tracks:
        return ScanStatus.ALL_IDENTIFIED
    return ScanStatus.SOME_IDENTIFIED


@dataclass(frozen=True, slots=True)
class _HeldGallery:
    stamp: int
    going: dict[str, str]
    groups: int
    recognizer: str
    blocks: dict[str, matching.PersonBlock]
    gallery: matching.Gallery
    counts: dict[str, int]

    def refused(self, rejections: Mapping[str, set[str]]) -> dict[str, set[str]]:
        return {
            track_id: {self.going.get(person, person) for person in people}
            for track_id, people in rejections.items()
        }


def _to_build_again(
    moved: Sequence[str], before: Mapping[str, str], going: Mapping[str, str]
) -> set[str]:
    stale = {*moved, *(one for pair in going.items() ^ before.items() for one in pair)}
    parts = {going.get(person, person) for person in stale}
    return stale | parts | {person for person, into in going.items() if into in parts}


class FaceServiceBase:
    def __init__(
        self,
        *,
        store: Store,
        content: ContentStore,
        repository: Repository,
        preferences: SettingsReader,
        settings: Settings,
        hardware: HardwareReport,
        reindexer: ReindexSeam,
        recorder: Recorder | None = None,
    ) -> None:
        self._store = store
        self._content = content
        self._unread = PacedAnswer(partial(content.coming_count, VerdictProduct.FACES.value))
        self._repository = repository
        self._preferences = preferences
        self._settings = settings
        self._hardware = hardware
        self._reindexer = reindexer
        self._recorder = recorder
        self._also_forgotten: list[Callable[[], Awaitable[object]]] = []
        self._gallery: _HeldGallery | None = None
        self._building = asyncio.Lock()
        self._near_lock = asyncio.Lock()
        self._near_refresh: asyncio.Future[bool] | None = None
        self._near_cost = float("inf")
        self._runner: RunnerLike | None = None
        self._detector: detect.Detector | None = None
        self._recognizer: Recognizer | None = None
        self._loaded_family: str | None = None
        self._loaded_device: str | None = None
        self._loading = asyncio.Lock()

    async def enabled(self) -> bool:
        return bool(await self._preferences.get_app(face_settings.ENABLED_KEY))

    async def _require_enabled(self) -> None:
        if not await self.enabled():
            raise FacesDisabled(FACES_SWITCHED_OFF)

    async def frame_requests(self, facts: media.FileFacts) -> list[media.FrameRequest]:
        configured = await self.configuration()
        return frames.frame_requests(facts, density=configured.density)

    async def configuration(self) -> Configured:
        get = self._preferences.get_app
        chosen, sampling = face_settings.EFFORT_LEVELS[str(await get(face_settings.EFFORT_KEY))]
        depth = Depth(chosen)
        level = face_settings.QUALITY_BARS[str(await get(face_settings.QUALITY_KEY))]
        budget = int(await get(face_settings.FILE_BUDGET_KEY))
        return Configured(
            family=str(await get(face_settings.MODEL_KEY)),
            device=str(await get(face_settings.DEVICE_KEY)),
            depth=depth,
            level=level,
            sampling=sampling,
            suggest_above=tuning.SUGGEST_CONFIDENCE,
            attach_above=tuning.AUTO_APPLY_CONFIDENCE,
            groups=tuning.MATCH_GROUPS,
            budget_seconds=float(budget) if budget > 0 else None,
        )

    async def start_run(self, run_id: str) -> None:
        configured = await self.configuration()
        await self._store.remember_run(run_id, json.dumps(configured.pinned()))

    async def _as_the_run_started(self, configured: Configured, run: str) -> Configured:
        kept = await self._store.run_tuning(run)
        if kept is None:
            return configured
        try:
            return configured.with_pinned(json.loads(kept))
        except (ValueError, TypeError, KeyError, IndexError):
            log.warning("faces.run.tuning_unreadable", run=run)
            return configured

    async def last_run_at(self) -> int | None:
        return await self._store.last_run_at()

    async def last_run_canceled(self) -> bool:
        return await self._store.last_run_canceled()

    async def _gallery_for(self, groups: int, recognizer: str) -> matching.Gallery:
        return (await self._references_for(groups, recognizer)).gallery

    async def _references_for(self, groups: int, recognizer: str) -> _HeldGallery:
        stamp = await self._store.reference_stamp()
        going = await self._store.people_going()
        held = self._held_gallery(stamp, going, groups, recognizer)
        if held is not None:
            return held
        async with self._building:
            held = self._held_gallery(stamp, going, groups, recognizer)
            if held is not None:
                return held
            before = self._gallery
            if before is not None and (before.groups, before.recognizer) == (groups, recognizer):
                moved = await self._store.references_moved_since(before.stamp)
                again = _to_build_again(moved, before.going, going)
                rows = await self._store.reference_vectors_of(recognizer, sorted(again))
                blocks = {
                    person: block for person, block in before.blocks.items() if person not in again
                }
            else:
                rows = await self._store.reference_vectors(recognizer)
                blocks = {}
            rows = matching.folded(rows, going)
            blocks.update(await in_turn(matching.gallery_blocks, rows, groups=groups))
            gallery, counts = await in_turn(matching.assembled, blocks)
            self._gallery = _HeldGallery(stamp, going, groups, recognizer, blocks, gallery, counts)
            return self._gallery

    def _held_gallery(
        self, stamp: int, going: Mapping[str, str], groups: int, recognizer: str
    ) -> _HeldGallery | None:
        held = self._gallery
        if held is not None and (held.stamp, held.going, held.groups, held.recognizer) == (
            stamp,
            going,
            groups,
            recognizer,
        ):
            return held
        return None

    async def refresh_status(self, asset_id: str) -> ScanStatus:
        status, identified = _standing(await self._store.tracks_of(asset_id))
        await self._store.set_status(asset_id, status, identified)
        return status

    async def _settle_all(
        self, asset_ids: Sequence[str], *, moved_into: list[str] | None = None
    ) -> None:
        wanted = list(dict.fromkeys(asset_ids))
        for start in range(0, len(wanted), _SETTLED_PER_WRITE):
            await self._settle_page(wanted[start : start + _SETTLED_PER_WRITE], moved_into)

    async def _settle_page(self, wanted: list[str], moved_into: list[str] | None = None) -> None:
        held = await self._store.tracks_in_files(wanted)
        await self._store.set_statuses(
            {asset_id: _standing(tracks) for asset_id, tracks in held.items()}
        )
        moved = await self._store.reconcile_people_of(wanted)
        for asset_id, (added, removed) in moved.items():
            if not added and not removed:
                continue
            if moved_into is not None:
                moved_into.append(asset_id)
                continue
            await self._reindexer.touched(asset_id)
            log.info(
                "faces.people_on_file",
                asset_id=asset_id,
                added=len(added),
                removed=len(removed),
            )

    async def _give_up(self, asset_id: str, *, code: str, reason: str, transient: bool) -> None:
        await self._content.record_verdict(
            asset_id, VerdictProduct.FACES, code=code, reason=reason, transient=transient
        )
        log.info("faces.scan.gave_up", asset_id=asset_id, code=code, transient=transient)

    async def _settle(self, asset_id: str) -> ScanStatus:
        status = await self.refresh_status(asset_id)
        await self._refile(asset_id)
        return status

    async def _refile(self, asset_id: str) -> list[str]:
        added, removed = await self._store.reconcile_people(asset_id)
        if added or removed:
            await self._reindexer.touched(asset_id)
            log.info(
                "faces.people_on_file",
                asset_id=asset_id,
                added=len(added),
                removed=len(removed),
            )
        return removed

    @property
    def settings(self) -> Settings:
        return self._settings

    async def _faces_answered(
        self, track_ids: Sequence[str], person_id: str, how: str
    ) -> list[dict[str, str]]:
        found = await self._store.tracks(track_ids)
        return [
            _face_answered(person_id, found[track_id].asset_id, how)
            for track_id in dict.fromkeys(track_ids)
            if track_id in found
        ]
