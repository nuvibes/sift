# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.log import get_logger
from sift.kernel.ml.child import devices_known
from sift.kernel.settings_registry import get_registered
from sift.kernel.threads import waits_on_storage
from sift.slices.faces import crop as cropping
from sift.slices.faces import detect, recognize, weights
from sift.slices.faces import settings as face_settings
from sift.slices.faces.models import GIVEN_BY_A_PERSON, Description
from sift.slices.faces.recognize import Recognizer
from sift.slices.faces.runner import FEATURE, ChildRunner, DeviceUnavailable, resolve_provider
from sift.slices.faces.service_base import Configured, FacesDisabled, FaceServiceBase
from sift.slices.faces.store import Remeasured

log = get_logger(__name__)

MODELS_NOT_INSTALLED = (
    "Sift hasn't downloaded the facial recognition models yet. This task runs after"
    " the download finishes."
)
WAITS_FOR_THE_MODELS = (
    MODELS_NOT_INSTALLED,
    "The recognition models haven't been downloaded yet.",
)

MODELS_MISSING_REFUSAL = (
    "You need to download the {family} facial recognition models first. Use Download"
    " the models in Settings > Faces, or copy the files to the computer running Sift."
)

REMEASURE_PAGE = 10

REMEASURE_TARGET_SECONDS = 30.0

REMEASURE_PAGE_MIN = 5
REMEASURE_PAGE_MAX = 500

REMEASURE_GROWTH = 4


def next_remeasure_page(*, size: int, seconds: float) -> int:
    if size <= 0:  # pragma: no cover
        size = REMEASURE_PAGE_MIN
    ceiling = min(REMEASURE_PAGE_MAX, size * REMEASURE_GROWTH)
    if seconds <= 0:
        return ceiling
    aimed = int(size * REMEASURE_TARGET_SECONDS / seconds)
    return max(REMEASURE_PAGE_MIN, min(aimed, ceiling))


@dataclass(frozen=True, slots=True)
class Remeasure:
    files: int
    references: int
    remaining: int
    to_scan: tuple[str, ...] = ()


class WeightsMixin(FaceServiceBase):
    async def ready(self) -> bool:
        if not await self.enabled():
            return False
        configured = await self.configuration()
        return all(
            weights.installed(self._settings, weight)
            for weight in weights.pairing(configured.family)
        )

    async def weights_problem(self, *, run: str | None = None) -> str | None:
        configured = await self.configuration()
        if run is not None:
            configured = await self._as_the_run_started(configured, run)
        pair = weights.pairing(configured.family)
        if all(weights.installed(self._settings, weight) for weight in pair):
            return None
        return MODELS_NOT_INSTALLED

    async def device_problem(self) -> str | None:
        if not await self.enabled():
            return None
        if self._runner is not None and self._runner.broken is not None:
            return self._runner.broken
        configured = await self.configuration()
        try:
            available = devices_known(self._settings, FEATURE)
            if available is not None:
                resolve_provider(configured.device, self._hardware, available)
        except DeviceUnavailable as refused:
            return str(refused)
        return None

    async def device_checking(self) -> bool:
        if not await self.enabled():
            return False
        try:
            return devices_known(self._settings, FEATURE) is None
        except DeviceUnavailable:
            return False

    async def cannot_scan(self) -> str | None:
        try:
            await self._require_enabled()
        except FacesDisabled as off:
            return str(off)
        problem = await self.device_problem()
        if problem is not None:
            return problem
        if await self.weights_problem() is None:
            return None
        family = (await self.configuration()).family
        declared = get_registered(face_settings.MODEL_KEY)
        labels = (
            dict(zip(declared.choices, declared.choice_labels, strict=True))
            if declared is not None
            and declared.choices is not None
            and declared.choice_labels is not None
            else {}
        )
        return MODELS_MISSING_REFUSAL.format(family=labels.get(family, family))

    async def _models(self, configured: Configured) -> tuple[detect.Detector, Recognizer]:
        async with self._loading:
            return await asyncio.to_thread(self._load_models, configured)

    @waits_on_storage
    def _load_models(self, configured: Configured) -> tuple[detect.Detector, Recognizer]:
        if (
            self._detector is not None
            and self._recognizer is not None
            and self._loaded_family == configured.family
            and self._loaded_device == configured.device
        ):
            return self._detector, self._recognizer

        detector_weight, recognizer_weight = weights.pairing(configured.family)
        runner = ChildRunner(self._settings, self._hardware, device=configured.device)
        detector = detect.build(runner, runner.load(detector_weight))
        recognizer = Recognizer(runner, runner.load(recognizer_weight))

        self._runner = runner
        self._detector = detector
        self._recognizer = recognizer
        self._loaded_family = configured.family
        self._loaded_device = configured.device
        return detector, recognizer

    def _on_a_card(self) -> bool:
        return self._runner is not None and self._runner.runs_on not in (None, "cpu")

    def release(self) -> None:
        if self._runner is not None:
            self._runner.unload()
        self._runner = None
        self._detector = None
        self._recognizer = None
        self._loaded_family = None
        self._loaded_device = None

    async def measured_by_another_model(self) -> int:
        configured = await self.configuration()
        return await self._store.count_measured_by_others(configured.recognizer)

    async def references_without_pictures(self) -> int:
        configured = await self.configuration()
        return await self._store.count_unmeasurable_references(configured.recognizer)

    async def remeasure(self, *, limit: int = REMEASURE_PAGE) -> Remeasure:
        await self._require_enabled()
        configured = await self.configuration()
        _, recognizer = await self._models(configured)
        files = 0
        to_scan: dict[str, None] = {}
        for asset_id in await self._store.measured_by_others(recognizer.revision, limit=limit):
            if await self._remeasure_file(asset_id, recognizer):
                to_scan[asset_id] = None
            await self._settle(asset_id)
            files += 1

        references = 0
        listed = await self._store.references_measured_by_others(recognizer.revision, limit=limit)
        if listed:
            described = await self._describe_stored([stored for _, stored, _ in listed], recognizer)
            for (reference_id, _, origin), description in zip(listed, described, strict=True):
                if description is None:
                    if origin in GIVEN_BY_A_PERSON:
                        cut_from = await self._store.keep_reference_without_picture(reference_id)
                        if cut_from is not None:
                            to_scan[cut_from] = None
                    else:
                        await self._store.forget_reference(reference_id)
                    log.warning("faces.remeasure.reference_picture_missing", reference=reference_id)
                    continue
                await self._store.remeasure_reference(
                    reference_id,
                    embedding=recognize.pack(description.vector),
                    recognizer=recognizer.revision,
                )
                references += 1

        remaining = await self._store.count_measured_by_others(recognizer.revision) + len(
            await self._store.references_measured_by_others(recognizer.revision, limit=1)
        )
        log.info(
            "faces.remeasure.page",
            files=files,
            references=references,
            remaining=remaining,
            recognizer=recognizer.revision,
        )
        return Remeasure(
            files=files, references=references, remaining=remaining, to_scan=tuple(to_scan)
        )

    async def _remeasure_file(self, asset_id: str, recognizer: Recognizer) -> bool:
        stored = await self._store.detections_of_file(asset_id)
        described = await self._describe_stored([path for _, path, _ in stored], recognizer)
        measured: list[Remeasured] = []
        gone: list[str] = []
        for (face_id, _, previous), description in zip(stored, described, strict=True):
            if description is None:
                gone.append(face_id)
                continue
            measured.append(
                Remeasured(
                    id=face_id,
                    previous=previous,
                    embedding=recognize.pack(description.vector),
                    strength=description.strength,
                )
            )
        left = await self._store.remeasure_file(
            asset_id,
            measured,
            gone=gone,
            recognizer=recognizer.revision,
            undescribed=recognize.pack((0.0,) * recognizer.dimension),
        )
        for person_id in sorted(
            {one.person_id for one in await self._store.names_set_aside(asset_id)}
        ):
            await self._store.unlearn_recognitions(person_id, [asset_id])
        if gone:
            log.warning(
                "faces.remeasure.pictures_missing",
                asset_id=asset_id,
                faces=len(gone),
                appearances_removed=left.removed,
                staying=left.staying,
            )
        return left.staying > 0

    async def _describe_stored(
        self, stored: Sequence[str], recognizer: Recognizer
    ) -> list[Description | None]:
        pictures = await self._store.read_pictures(stored)
        present = [picture for picture in pictures if picture is not None]
        chips = await cropping.decode(present, self._settings)

        def describe() -> list[Description]:
            return recognizer.embed_many(chips)

        descriptions = iter(await asyncio.to_thread(describe))
        return [None if picture is None else next(descriptions) for picture in pictures]

    async def install_models(
        self,
        *,
        progress: weights.Progress | None = None,
        session_factory: weights.SessionFactory | None = None,
        force: bool = False,
    ) -> list[str]:
        await self._require_enabled()
        configured = await self.configuration()
        wanted = [
            weight
            for weight in weights.pairing(configured.family)
            if force or not weights.installed(self._settings, weight)
        ]
        expected = weights.download_bytes(wanted)
        done = 0
        installed: list[str] = []
        for weight in wanted:
            carried = done

            def relay(written: int, _total: int, *, carried: int = carried) -> bool:
                return progress is None or progress(carried + written, expected)

            await weights.fetch(
                self._settings,
                weight,
                session_factory=session_factory,
                progress=relay,
                fresh=force,
            )
            partial = weights.path_of(self._settings, weight).with_suffix(".part")
            if not weights.installed(self._settings, weight) or await asyncio.to_thread(
                partial.exists
            ):
                log.info("faces.weights.stopped", weight=weight.id, installed=len(installed))
                return installed
            done += weight.archive_bytes or weight.size_bytes
            await self._store.record_weight(
                weight.id,
                weight.revision,
                weights.digest_of(weights.path_of(self._settings, weight)),
                weight.size_bytes,
            )
            installed.append(weight.id)
        log.info("faces.weights.installed", count=len(installed), family=configured.family)
        return installed
