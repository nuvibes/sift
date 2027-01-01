# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np

from sift.kernel import media
from sift.kernel.access import Repository, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    Lack,
    Owes,
    Reach,
    VerdictProduct,
    Within,
    owes_product,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobHeld
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.media_refusals import refused_for_good, verdict_code
from sift.kernel.memo import PacedAnswer
from sift.kernel.ml import pictures
from sift.kernel.ml.child import devices_here, devices_known
from sift.kernel.ml.runtime import DeviceUnavailable, resolve_provider
from sift.kernel.ml.weights import Progress, WeightError
from sift.kernel.wiring import Part
from sift.slices.semantic import settings as semantic_settings
from sift.slices.semantic import weights
from sift.slices.semantic.embed import FEATURE, Embedder
from sift.slices.semantic.frames import Reader
from sift.slices.semantic.records import LibrarySet, Records
from sift.slices.semantic.similar import CANDIDATES, Similar, SimilarFinder, Tier
from sift.slices.semantic.store import (
    Neighbour,
    VectorStore,
    VectorStoreUnavailable,
    Written,
)
from sift.slices.semantic.tidy import clear_other_sets

if TYPE_CHECKING:
    from sift.slices.semantic.writing import DescriptionWriter

log = get_logger(__name__)


def now_ms() -> int:
    return int(time.time() * 1000)


EVERY_READ_FILE = Lack("1")

BESIDE_MODELS_MISSING = "Waiting for the new Smart Search models to download."
BESIDE_MODELS_RETRY_SECONDS = 60.0

WAITING_PAGE = 500

FRAME_BYTES = 7_400
FILE_BYTES = 7_450


@dataclass(frozen=True, slots=True)
class SwitchState:
    reading: str
    target: str
    under_way: bool
    described: int
    waiting: int | None
    download_bytes: int
    disk_bytes: int
    clearing: int
    held_back: int = 0


@dataclass(frozen=True, slots=True)
class HeldBack:
    untried: int = 0
    tried: int = 0
    gone: int = 0
    refused: int = 0
    unseen: bool = False


class SettingsReader(Protocol):
    async def get_app(self, key: str) -> Any: ...


@dataclass(frozen=True, slots=True)
class Configured:
    enabled: bool
    family: str
    device: str


@dataclass(frozen=True, slots=True)
class Coverage:
    described: int
    library: int


class SmartSearchWhy(StrEnum):
    """Every reason Smart Search cannot be used, the first in the way winning."""

    UNSUPPORTED = "unsupported"
    OFF = "off"
    HELD_OFF = "held_off"
    NO_MODELS = "no_models"
    GPU_STOPPED = "gpu_stopped"
    RUNTIME = "runtime"
    DEVICE = "device"


HELD_OFF_SAYS = "Smart Search is off until you restart Sift."


@dataclass(frozen=True, slots=True)
class Readiness:
    supported: bool
    enabled: bool
    ready: bool
    family: str
    device: str
    problem: str | None = None
    why: SmartSearchWhy | None = None
    checking: bool = False
    by_another_model: bool = False


async def _every_folder_wants_it() -> Within | None:
    return None


class SemanticService:
    def __init__(
        self,
        *,
        store: VectorStore,
        records: Records,
        content: ContentStore,
        repository: Repository,
        preferences: SettingsReader,
        settings: Settings,
        hardware: HardwareReport,
        reader: Reader | None = None,
        similar: SimilarFinder | None = None,
    ) -> None:
        self._store = store
        store.keep_within(hardware.total_ram_bytes)
        self._records = records
        self._content = content
        self._unread = PacedAnswer(partial(content.coming_count, VerdictProduct.MEANING.value))
        self._repository = repository
        self._preferences = preferences
        self._settings = settings
        self._hardware = hardware
        self._reader = reader or Reader(settings)
        self._similar = similar
        self._embedder: Embedder | None = None
        self._beside: Embedder | None = None
        self._preparing: asyncio.Task[None] | None = None
        self._library_set: LibrarySet | None = None
        self._prepared_for: Embedder | None = None
        self._writer: DescriptionWriter | None = None
        self._within: Callable[[], Awaitable[Within | None]] = _every_folder_wants_it

    @property
    def settings(self) -> Settings:
        return self._settings

    async def enabled(self) -> bool:
        return bool(await self._preferences.get_app(semantic_settings.ENABLED_KEY))

    async def configured(self) -> Configured:
        get = self._preferences.get_app
        return Configured(
            enabled=bool(await get(semantic_settings.ENABLED_KEY)),
            family=await self._set_in_use(),
            device=str(await get(semantic_settings.DEVICE_KEY)),
        )

    async def _set_in_use(self) -> str:
        return (await self.library_set()).reading

    async def library_set(self) -> LibrarySet:
        if self._library_set is None:
            self._library_set = await self._records.library_set()
        return self._library_set

    async def beside_embedder(self) -> Embedder | None:
        chosen = await self.library_set()
        existing = self._beside
        if chosen.beside is None:
            self._drop_beside()
            return None
        configured = await self.configured()
        if existing is not None and (
            existing.family != chosen.beside or existing.device_name != configured.device
        ):
            self._drop_beside()
        if self._beside is None:
            self._beside = Embedder(
                self._settings, self._hardware, family=chosen.beside, device=configured.device
            )
        return self._beside

    def _drop_beside(self) -> None:
        if self._beside is not None:
            self._beside.unload()
            self._beside = None

    async def embedder(self) -> Embedder:
        configured = await self.configured()
        existing = self._embedder
        if existing is not None and (
            existing.family != configured.family or existing.device_name != configured.device
        ):
            existing.unload()
            self._embedder = None
        if self._embedder is None:
            self._embedder = Embedder(
                self._settings,
                self._hardware,
                family=configured.family,
                device=configured.device,
            )
        return self._embedder

    def release(self) -> None:
        if self._embedder is not None:
            self._embedder.unload()
            self._embedder = None
        self._drop_beside()

    async def readiness(self) -> Readiness:
        configured = await self.configured()
        supported = self._store.available

        problem: str | None = None
        why: SmartSearchWhy | None
        by_another_model = checking = False
        if not supported:
            try:
                self._store.require()
            except VectorStoreUnavailable as failure:
                problem = str(failure)
            why = SmartSearchWhy.UNSUPPORTED
        elif not configured.enabled:
            held = self._settings.hold_optional_features
            why = SmartSearchWhy.HELD_OFF if held else SmartSearchWhy.OFF
            problem = HELD_OFF_SAYS if held else None
        else:
            by_another_model = await self._records.any_described_by_others(
                (await self.library_set()).kept
            )
            why, problem, checking = await self._in_the_way(configured.device)

        return Readiness(
            supported=supported,
            enabled=configured.enabled,
            ready=why is None,
            family=configured.family,
            device=configured.device,
            problem=problem,
            why=why,
            checking=checking,
            by_another_model=by_another_model,
        )

    async def _readiness_for_work(self) -> Readiness:
        readiness = await self.readiness()
        if not readiness.checking:
            return readiness
        with contextlib.suppress(DeviceUnavailable):
            await asyncio.to_thread(devices_here, self._settings, FEATURE)
        return await self.readiness()

    async def _in_the_way(self, device: str) -> tuple[SmartSearchWhy | None, str | None, bool]:
        embedder = await self.embedder()
        if not embedder.installed():
            return (
                SmartSearchWhy.NO_MODELS,
                ("You need to download the models first. Use Settings > Smart Search."),
                False,
            )
        if embedder.broken is not None:
            return SmartSearchWhy.GPU_STOPPED, embedder.broken, False
        if embedder.words_refused is not None:
            return SmartSearchWhy.RUNTIME, embedder.words_refused, False
        try:
            available = devices_known(self._settings, FEATURE)
        except DeviceUnavailable as failure:
            return SmartSearchWhy.RUNTIME, str(failure), False
        if available is None:
            return None, None, True
        try:
            resolve_provider(device, self._hardware, available, feature=FEATURE)
        except DeviceUnavailable as failure:
            return SmartSearchWhy.DEVICE, str(failure), False
        return None, None, False

    async def describe_query(self, text: str) -> list[float] | None:
        if not text.strip():
            return None
        readiness = await self._readiness_for_work()
        if not readiness.ready:
            return None
        embedder = await self.embedder()
        try:
            return await embedder.describe_words(text)
        except DeviceUnavailable:
            if embedder.words_refused is None:
                raise
            return None

    def prepare_words(self) -> None:
        preparing = self._preparing
        if preparing is not None and not preparing.done():
            return
        task = asyncio.get_running_loop().create_task(
            self._prepare_words(), name="semantic.prepare", context=contextvars.Context()
        )
        self._preparing = task
        self._store.stop_on_close(task)

    async def _prepare_words(self) -> None:
        try:
            if not (await self._readiness_for_work()).ready:
                return
            embedder = await self.embedder()
            if embedder is self._prepared_for:
                return
            self._prepared_for = embedder
            await embedder.load_words()
        except Exception as failure:
            log.warning("semantic.prepare.failed", error=str(failure))

    async def _reading(self) -> str | None:
        if not await self.enabled():
            return None
        return (await self.embedder()).revision

    async def describes(self, asset_id: str) -> list[float]:
        revision = await self._reading()
        if revision is None:
            return []
        return await self._frames_of(asset_id, revision)

    async def _frames_of(self, asset_id: str, revision: str) -> list[float]:
        if await self._records.described(asset_id, revision) is None:
            return []
        return await self._store.describes(asset_id, revision=revision)

    async def describes_many(self, asset_ids: Sequence[str]) -> dict[str, list[float]]:
        revision = await self._reading()
        if revision is None:
            return {}
        return await self._store.describes_many(asset_ids, revision=revision)

    async def describes_anything(self) -> bool:
        revision = await self._reading()
        if revision is None:
            return False
        return await self._records.describes_anything(revision)

    async def similar_to(
        self, asset_id: str, *, limit: int = CANDIDATES, asker: Viewer | None = None
    ) -> Similar:
        revision = await self._reading() if self._store.available else None
        if revision is not None:
            vector = await self._frames_of(asset_id, revision)
            if vector:
                found = await self._store.nearest_files(
                    vector, revision=revision, limit=limit + 1, asker=asker
                )
                return Similar(
                    tier=Tier.LOOKS,
                    neighbours=tuple(one for one in found if one[0] != asset_id)[:limit],
                )
        if self._similar is None:
            return Similar(tier=Tier.MATCHES, neighbours=())
        return await self._similar.perceptual(asset_id, limit=limit, asker=asker)

    async def start_copies(self) -> None:
        revision = await self._reading() if self._store.available else None
        if revision is not None:
            await self._store.start_copies(revision)

    async def nearest(
        self, vector: list[float], *, limit: int, asker: Viewer | None = None
    ) -> list[Neighbour]:
        revision = await self._reading()
        if revision is None:
            return []
        return await self._store.nearest(vector, revision=revision, limit=limit, asker=asker)

    def _descriptions(self) -> DescriptionWriter:
        if self._writer is None:
            from sift.slices.semantic.writing import DescriptionWriter

            self._writer = DescriptionWriter(self._store)
        return self._writer

    async def describe_frames(
        self,
        asset_id: str,
        frames: list[tuple[int, np.ndarray]],
        *,
        embedder: Embedder | None = None,
    ) -> int:
        if not frames:
            return 0
        if not await self.enabled():
            return 0
        embedder = embedder or await self.embedder()
        described = await embedder.describe_pictures([frame for _, frame in frames])
        await self._descriptions().keep(
            asset_id,
            [(at_ms, vector) for (at_ms, _), vector in zip(frames, described, strict=True)],
            revision=embedder.revision,
            at_ms=now_ms(),
        )
        return len(described)

    async def install_from_file(self, weight_id: str, source: Path) -> None:
        weight = weights.CATALOG.get(weight_id)
        if weight is None:
            raise WeightError(f"there's no model called {weight_id!r}")
        await weights.store(self._settings).install_from_file(weight, source)

    async def install_models(
        self,
        *,
        progress: Progress | None = None,
        force: bool = False,
        on_file: Callable[[int, int, str], None] | None = None,
    ) -> list[str]:
        chosen = await self.library_set()
        store = weights.store(self._settings)
        families = [chosen.reading] if chosen.beside is None else [chosen.reading, chosen.beside]
        every = {weight.id: weight for family in families for weight in weights.working_set(family)}
        wanted = [weight for weight in every.values() if force or not store.installed(weight)]
        installed: list[str] = []
        for index, weight in enumerate(wanted):
            if on_file is not None:
                on_file(index, len(wanted), weight.role)
            await store.fetch(weight, progress=progress, fresh=force)
            installed.append(weight.id)
        return installed

    async def clear_index(self, by: Actor | None = None) -> None:
        await self._store.clear()
        await self._records.forget_all(by)
        log.info("semantic.index.removed")

    async def viewer_for(self, user_id: str) -> Viewer | None:
        return await self._repository.load_viewer(user_id, show_hidden=True)

    async def waiting_count(self, viewer: Viewer) -> int | None:
        lack = replace(await self._still_lacks(), product=VerdictProduct.MEANING)
        if viewer.is_admin:
            kept = await self._content.count_lacking_visible_kept(viewer.id, [lack])
            return None if kept is None else kept.files
        counted = await self._content.count_lacking_visible(viewer.id, [lack])
        return counted.files

    async def unread_count(self) -> int:
        return await self._unread.get()

    async def coverage(self, viewer: Viewer) -> Coverage:
        embedder = await self.embedder()
        counted = await self._content.count_lacking_visible(
            viewer.id, [self._records.lack(embedder.revision), EVERY_READ_FILE]
        )
        undescribed, library = counted.each
        return Coverage(described=library - undescribed, library=library)

    async def waiting_among(self, asset_ids: Sequence[str]) -> set[str]:
        if not await self.enabled():
            return set()
        readiness = await self.readiness()
        if not readiness.ready:
            return set()
        return await self._content.true_among(await self._still_lacks(), asset_ids)

    async def _still_lacks(self) -> Lack:
        revision = (await self.embedder()).revision
        beside = (await self.library_set()).beside
        if beside is None:
            return self._records.lack(revision)
        return self._records.lack_both(revision, weights.revision_of(beside))

    def never_described(self) -> Lack:
        return self._records.never()

    async def lack(self) -> Lack | None:
        if not await self.enabled():
            return None
        readiness = await self.readiness()
        if not readiness.ready:
            return None
        return await self._still_lacks()

    async def described_count(self, viewer: Viewer | None = None) -> int:
        embedder = await self.embedder()
        described = await self._records.described_count(embedder.revision)
        if viewer is None or viewer.show_hidden:
            return described
        return described - await self._records.described_hidden(viewer.id, embedder.revision)

    async def described_by_others(self) -> int:
        return await self._records.described_by_others((await self.library_set()).kept)

    async def prune_index(self) -> int:
        held = await self._store.held_ids()
        if not held:
            return 0
        alive = await self._content.existing_ids(held)
        return await self._store.prune([asset_id for asset_id in held if asset_id not in alive])

    async def indexed_frames(self) -> int:
        return await self._store.count()

    async def describe_asset(self, asset_id: str, *, on_hold: bool = False) -> int:
        readiness = await self._readiness_for_work()
        if not readiness.ready:
            return 0
        beside = None if on_hold else await self.beside_embedder()
        if beside is None:
            return await self._describe_with(asset_id, await self.embedder())
        if not beside.installed():
            log.info("semantic.describe.left_to_the_switch", asset_id=asset_id)
            return 0
        return await self._describe_with(asset_id, beside)

    async def describe_beside(self, asset_id: str) -> int:
        if not (await self._readiness_for_work()).ready:
            return 0
        embedder = await self.beside_embedder()
        if embedder is None:
            return 0
        if not embedder.installed():
            raise JobHeld(BESIDE_MODELS_MISSING, retry_in=BESIDE_MODELS_RETRY_SECONDS)
        return await self._describe_with(asset_id, embedder)

    async def _describe_with(self, asset_id: str, embedder: Embedder) -> int:
        on_record = await self._records.described(asset_id, embedder.revision)
        asset = await self._content.get(asset_id)
        read_at_ms = (asset.probed_at * 1000) if asset is not None and asset.probed_at else 0
        if on_record is not None and on_record.at_ms >= read_at_ms:
            log.info("semantic.describe.already", asset_id=asset_id, frames=on_record.frames)
            return on_record.frames
        try:
            source = await media.resolve_decodable(self._content, asset_id, settings=self._settings)
        except media.NoReadableCopy:
            await self._give_up(
                asset_id,
                code="no_copy",
                reason="No copy of this file could be read.",
                transient=True,
            )
            return 0
        try:
            moments = await self._reader.read(
                source.path,
                media_type=str(source.asset.media_type),
                duration_ms=int(source.asset.duration_ms or 0),
            )
        except media.FFmpegError as error:
            if not refused_for_good(str(error)):
                raise
            code = "no_frame" if source.asset.media_type != "video" else "no_frame_decoded"
            await self._give_up(
                asset_id,
                code=verdict_code(str(error), code),
                reason=pictures.damaged(str(error)),
                transient=False,
            )
            return 0
        if not moments:
            await self._give_up(
                asset_id,
                code="no_frame_decoded",
                reason="Sift couldn't open this file, so it couldn't process it for Smart Search.",
                transient=False,
            )
            return 0
        return await self.describe_frames(
            asset_id, [(moment.at_ms, moment.pixels) for moment in moments], embedder=embedder
        )

    @property
    def content(self) -> ContentStore:
        return self._content

    def follow_folders(self, within: Callable[[], Awaitable[Within | None]]) -> None:
        self._within = within

    async def switch_lack(self) -> Lack:
        chosen = await self.library_set()
        target = self._records.lack(weights.revision_of(chosen.beside or weights.STANDARD))
        return replace(target, product=VerdictProduct.MEANING, within=await self._within())

    async def held_back(self) -> int:
        chosen = await self.library_set()
        if chosen.beside is None:
            return 0
        return await self._records.held_back(
            weights.revision_of(chosen.reading), weights.revision_of(chosen.beside)
        )

    async def held_back_ids(self) -> list[str]:
        chosen = await self.library_set()
        if chosen.beside is None:
            return []
        return await self._records.held_back_ids(
            weights.revision_of(chosen.reading), weights.revision_of(chosen.beside)
        )

    async def described_beside_alone(self) -> list[str]:
        chosen = await self.library_set()
        if chosen.beside is None:
            return []
        return await self._records.held_back_ids(
            weights.revision_of(chosen.beside), weights.revision_of(chosen.reading)
        )

    async def held_by_reach(self) -> dict[Reach, list[str]]:
        reach = await self._content.reach_of(await self.held_back_ids(), VerdictProduct.MEANING)
        found: dict[Reach, list[str]] = {}
        for asset_id in sorted(reach):
            if reach[asset_id] in (Reach.GONE, Reach.REFUSED):
                found.setdefault(reach[asset_id], []).append(asset_id)
        untried, tried = await self._beside_left()
        return found | {
            kind: ids for kind, ids in ((Reach.OPEN, untried), (Reach.TRIED, tried)) if ids
        }

    async def held_back_for(self, viewer: Viewer) -> HeldBack:
        held = await self.held_by_reach()
        seen = await self._repository.visible_of(
            viewer, [one for ids in held.values() for one in ids]
        )
        counted = {reach: len(seen.intersection(ids)) for reach, ids in held.items()}
        untried, tried = counted.get(Reach.OPEN, 0), counted.get(Reach.TRIED, 0)
        waits = Reach.OPEN in held or Reach.TRIED in held
        return HeldBack(
            untried=untried,
            tried=tried,
            gone=counted.get(Reach.GONE, 0),
            refused=counted.get(Reach.REFUSED, 0),
            unseen=waits and not untried + tried,
        )

    async def held_back_files(
        self, viewer: Viewer, *, limit: int, offset: int = 0
    ) -> tuple[int, list[tuple[str, str | None]]]:
        held = (await self.held_by_reach()).get(Reach.TRIED, [])
        seen = await self._repository.visible_of(viewer, held)
        shown = [one for one in held if one in seen]
        page = shown[offset : offset + limit]
        names = await self._records.names_of(page)
        return len(shown), [(one, names.get(one)) for one in page]

    async def beside_lack(self) -> Lack | None:
        if (await self.library_set()).beside is None:
            return None
        return await self.switch_lack()

    async def beside_owes(self) -> Owes | None:
        lack = await self.beside_lack()
        if lack is None:
            return None
        return replace(owes_product(lack, VerdictProduct.MEANING), coming=None)

    async def beside_page(
        self, *, after: str, limit: int, again: bool = True
    ) -> tuple[list[str], str, bool]:
        lack = await self.beside_lack()
        if lack is None:
            return [], after, True
        page = await self._content.lacking_page([lack], after=after or None, limit=limit)
        if again:
            return page.ids, page.last, page.done
        reach = await self._content.reach_of(page.ids, VerdictProduct.MEANING)
        untried = [one for one in page.ids if reach.get(one) is Reach.OPEN]
        return untried, page.last, page.done

    async def beside_waiting(self) -> tuple[bool, list[str]]:
        untried, tried = await self._beside_left(first_untried=True)
        return (True, []) if untried else (False, tried)

    async def _beside_left(self, *, first_untried: bool = False) -> tuple[list[str], list[str]]:
        untried: list[str] = []
        tried: list[str] = []
        after, done = "", False
        while not done and not (first_untried and untried):
            page, after, done = await self.beside_page(after=after, limit=WAITING_PAGE)
            reach = await self._content.reach_of(page, VerdictProduct.MEANING)
            untried += [one for one in page if reach.get(one) is Reach.OPEN]
            tried += [one for one in page if reach.get(one) is Reach.TRIED]
        if tried:
            found_now = set(await self.held_back_ids())
            tried = [one for one in tried if one in found_now]
        return untried, tried

    async def not_described_beside(self, asset_id: str) -> None:
        await self._give_up(
            asset_id,
            code="not_described",
            reason="Sift couldn't process this file with the new Smart Search models.",
            transient=True,
        )

    async def switch_state(self, viewer: Viewer) -> SwitchState | None:
        chosen = await self.library_set()
        target = chosen.beside or weights.STANDARD
        old = await self._records.described_by_others((weights.revision_of(target),))
        if chosen.reading == target and not old:
            return None
        revision = weights.revision_of(target)
        reading = weights.revision_of(chosen.reading)
        lack = await self.switch_lack()
        if viewer.is_admin:
            kept = await self._content.count_lacking_visible_kept(viewer.id, [lack])
            waiting = None if kept is None else kept.files
        else:
            waiting = (await self._content.count_lacking_visible(viewer.id, [lack])).files
        frames, files = await self._store.counted(reading)
        described = await self._records.described_count(revision)
        whole = 0 if waiting is None or not files else described + waiting
        return SwitchState(
            reading=chosen.reading,
            target=target,
            under_way=chosen.beside is not None,
            described=described,
            waiting=waiting,
            download_bytes=await asyncio.to_thread(weights.download_bytes, target, self._settings),
            disk_bytes=whole * (frames * FRAME_BYTES + files * FILE_BYTES) // max(files, 1),
            clearing=old if chosen.reading == target else 0,
            held_back=await self.held_back(),
        )

    async def begin_switch(self) -> bool:
        chosen = await self.library_set()
        if chosen.beside is not None or chosen.reading == weights.STANDARD:
            return False
        began = await self._records.begin_beside(weights.STANDARD)
        self._library_set = None
        await self.note_needs()
        log.info("semantic.switch.begun", began=began)
        return began

    async def switch_now(self) -> bool:
        chosen = await self.library_set()
        if chosen.beside is None:
            return False
        switched = await self._records.switch(chosen.beside)
        self._library_set = None
        self.release()
        self._prepared_for = None
        await self.note_needs()
        await self.start_copies()
        log.info("semantic.switch.switched", to=chosen.beside)
        return switched

    async def stop_switch(self) -> bool:
        chosen = await self.library_set()
        if chosen.beside is None:
            return False
        stopped = await self._records.drop_beside(chosen.beside)
        self._library_set = None
        self._drop_beside()
        await self.note_needs()
        log.info("semantic.switch.stopped", family=chosen.beside)
        return stopped

    async def clearing_owed(self) -> bool:
        kept = (await self.library_set()).kept
        return any(one not in kept for one in await self._records.revisions_held())

    async def clear_unkept(self, *, written: Written | None = None) -> int:
        kept = (await self.library_set()).kept
        frames = await clear_other_sets(self._store, self._records, kept, written)
        await self.remove_unneeded_models()
        return frames

    async def note_needs(self) -> None:
        chosen = await self.library_set()
        sets = [chosen.reading] if chosen.beside is None else [chosen.reading, chosen.beside]
        from sift.slices.semantic import needed

        await asyncio.to_thread(needed.note_needs, self._settings, sets)

    async def remove_unneeded_models(self) -> int:
        chosen = await self.library_set()
        if chosen.beside is not None:
            return 0
        freed = 0
        for family in (weights.COMPACT,):
            if family != chosen.reading:
                from sift.slices.semantic import needed

                freed += await asyncio.to_thread(needed.remove_files, self._settings, family)
        return freed

    async def _give_up(self, asset_id: str, *, code: str, reason: str, transient: bool) -> None:
        await self._content.record_verdict(
            asset_id, VerdictProduct.MEANING, code=code, reason=reason, transient=transient
        )
        log.info("semantic.describe.gave_up", asset_id=asset_id, code=code, transient=transient)


SERVICE: Part[SemanticService] = Part("semantic")
