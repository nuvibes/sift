# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobQueue
from sift.kernel.jobs.tuning import BACKGROUND_PRIORITY
from sift.kernel.wiring import Part
from sift.slices.faces.receipts import (
    AGREED_WITH_MATCHES,
    AGREED_WITH_PROPOSALS,
    ASKED_ONLY_QUEUE,
    FACE_QUEUE,
    IDENTIFIED_QUEUE,
    LEARNED_FROM,
    MADE_FOR_THIS,
    NAMED_FROM_GROUPS,
    NAMED_GROUPS,
    NO_LONGER_SURE,
    NOT_FOUND_AGAIN,
    REFUSED_FACES,
    REFUSED_GROUPS,
    STARTERS_QUEUE,
    STOPPED_ASKING,
)
from sift.slices.faces.service_base import (
    FACES_SWITCHED_OFF,
    Configured,
    FacesDisabled,
    SettingsReader,
    status_of,
)
from sift.slices.faces.service_decisions import ONE_FACE, RunAnswered
from sift.slices.faces.service_fingerprints import FingerprintsMixin
from sift.slices.faces.service_identified import AppearancesView, IdentifiedView, _attention_first
from sift.slices.faces.service_matching import _how_sure, _undo_asks
from sift.slices.faces.service_may_be import (
    LIKENESS_REASON,
    STARTER_REASON,
    GroupMayBe,
    GroupProposalView,
    GroupReason,
    ToCheckView,
)
from sift.slices.faces.service_pack_removal import PackRemovalMixin
from sift.slices.faces.service_pack_update import PackUpdateMixin
from sift.slices.faces.service_packs import AliasClash, PackOutcome, PacksMixin
from sift.slices.faces.service_references import ReferencesMixin, Strength, Strengths
from sift.slices.faces.service_review import GroupView, ReviewMixin
from sift.slices.faces.service_runs import RunsMixin
from sift.slices.faces.service_scanning import ScanningMixin, _with_depth
from sift.slices.faces.service_showing_others import ShowingOthersMixin
from sift.slices.faces.service_starters import STARTERS_PER_PERSON, StartersMixin
from sift.slices.faces.service_sweep import SweepMixin
from sift.slices.faces.service_upkeep import UpkeepMixin
from sift.slices.faces.service_visibility import FaceVisibility, Sighting
from sift.slices.faces.service_waiting import WaitingMixin
from sift.slices.faces.service_weights import (
    MODELS_MISSING_REFUSAL,
    MODELS_NOT_INSTALLED,
    REMEASURE_GROWTH,
    REMEASURE_PAGE,
    REMEASURE_PAGE_MAX,
    REMEASURE_PAGE_MIN,
    REMEASURE_TARGET_SECONDS,
    WAITS_FOR_THE_MODELS,
    Remeasure,
    next_remeasure_page,
)

__all__ = [
    "AGREED_WITH_MATCHES",
    "AGREED_WITH_PROPOSALS",
    "ASKED_ONLY_QUEUE",
    "FACES_SWITCHED_OFF",
    "FACE_QUEUE",
    "FACE_STARTERS",
    "IDENTIFIED_QUEUE",
    "LEARNED_FROM",
    "LIKENESS_REASON",
    "LINKED_SINCE_STARTERS",
    "MADE_FOR_THIS",
    "MODELS_MISSING_REFUSAL",
    "MODELS_NOT_INSTALLED",
    "NAMED_FROM_GROUPS",
    "NAMED_GROUPS",
    "NOT_FOUND_AGAIN",
    "NO_LONGER_SURE",
    "ONE_FACE",
    "REFUSED_FACES",
    "REFUSED_GROUPS",
    "REMEASURE_GROWTH",
    "REMEASURE_PAGE",
    "REMEASURE_PAGE_MAX",
    "REMEASURE_PAGE_MIN",
    "REMEASURE_TARGET_SECONDS",
    "SERVICE",
    "STARTERS_PER_PERSON",
    "STARTERS_QUEUE",
    "STARTER_REASON",
    "STOPPED_ASKING",
    "WAITS_FOR_THE_MODELS",
    "AliasClash",
    "AppearancesView",
    "Configured",
    "FaceService",
    "FaceVisibility",
    "FacesDisabled",
    "GroupMayBe",
    "GroupProposalView",
    "GroupReason",
    "GroupView",
    "IdentifiedView",
    "PackOutcome",
    "Recognition",
    "Remeasure",
    "RunAnswered",
    "SettingsReader",
    "Sighting",
    "Strength",
    "Strengths",
    "ToCheckView",
    "_attention_first",
    "_how_sure",
    "_undo_asks",
    "_with_depth",
    "next_remeasure_page",
    "status_of",
]


FACE_STARTERS = "face_starters"

LINKED_SINCE_STARTERS = {"linked": True}


class FaceService(
    ShowingOthersMixin,
    ReviewMixin,
    RunsMixin,
    ScanningMixin,
    SweepMixin,
    FingerprintsMixin,
    PackUpdateMixin,
    ReferencesMixin,
    PacksMixin,
    PackRemovalMixin,
    StartersMixin,
    UpkeepMixin,
    WaitingMixin,
):
    pass


class Recognition:
    def __init__(self, service: FaceService, *, queue: JobQueue | None = None) -> None:
        self._service = service
        self._queue = queue

    async def linked(self, person_id: str) -> None:
        if self._queue is None:
            return
        try:
            wanted = await self._service.wants_starters([person_id])
        except FacesDisabled:
            return
        if wanted:
            await self._queue.enqueue_when_settled(
                FACE_STARTERS, LINKED_SINCE_STARTERS, priority=BACKGROUND_PRIORITY
            )

    async def merged(self, person_id: str) -> None:
        try:
            known = await self._service.has_pictures_of(person_id)
        except FacesDisabled:
            return
        if known and self._queue is not None:
            from sift.slices.faces.jobs import ask_for_rematching

            await ask_for_rematching(self._queue)

    async def claim_for(self, person_id: str, name: str) -> int:
        try:
            arrived = await self._service.claim_for(person_id, name)
        except FacesDisabled:
            return 0
        if arrived and self._queue is not None:
            from sift.slices.faces.jobs import ask_for_rematching

            await ask_for_rematching(self._queue)
        return arrived

    async def waiting_for(self, name: str) -> list[str]:
        try:
            return await self._service.waiting_for(name)
        except FacesDisabled:
            return []

    async def held_for(self, person_id: str, name: str) -> int:
        try:
            return await self._service.held_for(person_id, name)
        except FacesDisabled:
            return 0

    async def held_packs(self, person_id: str, name: str) -> list[str]:
        try:
            return await self._service.held_packs(person_id, name)
        except FacesDisabled:
            return []

    async def released(self) -> None:
        try:
            await self._service.release_deleted()
        except FacesDisabled:
            return


SERVICE: Part[FaceService] = Part("faces")
