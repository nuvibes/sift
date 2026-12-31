# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the feature can do right now and why not, and turning pictures and words into numbers."""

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


#: A term true of every counted file, so the same statement gives the denominator (`coverage`).
EVERY_READ_FILE = Lack("1")

#: What a file of a switch-over waiting for the new set's download says, and how often it asks.
BESIDE_MODELS_MISSING = "Waiting for the new Smart Search models to download."
BESIDE_MODELS_RETRY_SECONDS = 60.0

#: Files looked at per read when asking what a switch-over still waits for.
WAITING_PAGE = 500

#: What a second set's descriptions take on disk while both are held, in bytes: a frame's numbers
#: twice (the index and the plain copy) and a file's twice (its pooled row and the files' index),
#: each with its keys, record and the index's own room. From 2,000 files of one and of four
#: frames each (`test_the_space_a_second_set_takes_is_what_the_pane_says`).
FRAME_BYTES = 7_400
FILE_BYTES = 7_450


@dataclass(frozen=True, slots=True)
class SwitchState:
    """Moving a library from the set it reads to the set every device runs, as numbers."""

    reading: str
    target: str
    under_way: bool
    described: int
    #: Files the new set has still to describe; None while the library's counts are kept.
    waiting: int | None
    download_bytes: int
    disk_bytes: int
    #: Files an older set described that are still to be cleared, once switched.
    clearing: int
    #: Files the set read described that the new one has not, whatever keeps them from it.
    held_back: int = 0


@dataclass(frozen=True, slots=True)
class HeldBack:
    """What a switch-over with no task left is short of, of the files one viewer may see."""

    #: Not tried yet with the new set, or tried and not described: the switch waits for both.
    untried: int = 0
    tried: int = 0
    #: Not waited for: no copy left in a library folder, and given up on for good.
    gone: int = 0
    refused: int = 0
    #: Whether it waits, and for no file this viewer may see.
    unseen: bool = False


class SettingsReader(Protocol):
    """Reading a global preference, handed in at assembly since a feature may not import another."""

    async def get_app(self, key: str) -> Any: ...


@dataclass(frozen=True, slots=True)
class Configured:
    """The settings one piece of work runs under, read once so a file is never half one model."""

    enabled: bool
    family: str
    device: str


@dataclass(frozen=True, slots=True)
class Coverage:
    """How much of what one user can see has been described; concealed files are in neither."""

    described: int
    library: int


class SmartSearchWhy(StrEnum):
    """Every reason Smart Search cannot be used, the first in the way winning."""

    #: The SQLite here cannot load the vector add-on; no setting changes that.
    UNSUPPORTED = "unsupported"
    OFF = "off"
    #: On in Settings, and held off by the desktop app for this start only.
    HELD_OFF = "held_off"
    NO_MODELS = "no_models"
    #: The card stopped answering; the runner tries it again by itself.
    GPU_STOPPED = "gpu_stopped"
    #: The model runtime or its vocabulary would not start; a restart tries again.
    RUNTIME = "runtime"
    #: The chosen device is not here, or its software is not.
    DEVICE = "device"


HELD_OFF_SAYS = "Smart Search is off until you restart Sift."


@dataclass(frozen=True, slots=True)
class Readiness:
    """Whether the feature can do anything, and the sentence to show when it cannot."""

    supported: bool
    enabled: bool
    ready: bool
    family: str
    device: str
    problem: str | None = None
    #: None exactly when `ready`.
    why: SmartSearchWhy | None = None
    #: The model runtime has not said yet what it can run on: nothing is known to be in the way.
    checking: bool = False
    #: Asked, not counted; the screen that says how many asks `described_by_others`.
    by_another_model: bool = False


async def _every_folder_wants_it() -> Within | None:
    return None


class SemanticService:
    """The feature, as one object the routes and the jobs both talk to."""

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
        # The cheap tier; optional so a test of the model half needs no fingerprints.
        self._similar = similar
        self._embedder: Embedder | None = None
        #: The set a switch-over describes the library with, beside the one searches read.
        self._beside: Embedder | None = None
        self._preparing: asyncio.Task[None] | None = None
        #: The set the library reads and the one written beside it, read once and changed only
        #: here (`Records.library_set`).
        self._library_set: LibrarySet | None = None
        #: The embedder whose word model a prepare has already asked for, loaded or not.
        self._prepared_for: Embedder | None = None
        self._writer: DescriptionWriter | None = None
        self._within: Callable[[], Awaitable[Within | None]] = _every_folder_wants_it

    @property
    def settings(self) -> Settings:
        """Where this install keeps things. Read by the routes to say which files are on disk."""
        return self._settings

    # --- what is switched on ------------------------------------------------------------------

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
        """Which set the library reads, and which a switch-over is describing it with."""
        if self._library_set is None:
            self._library_set = await self._records.library_set()
        return self._library_set

    async def beside_embedder(self) -> Embedder | None:
        """The models a switch-over describes with, or None with none under way; on the device
        the reading set runs on, made once and given back when the switch-over ends."""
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
        """The loaded models, made once and rebuilt whenever the settings behind them change."""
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
        """Give back the memory the models hold. What switching the feature off does."""
        if self._embedder is not None:
            self._embedder.unload()
            self._embedder = None
        self._drop_beside()

    # --- whether it can do anything, and why not ----------------------------------------------

    async def readiness(self) -> Readiness:
        """Whether this can run, and what is in the way when it cannot; loads no model, and never
        waits for the runtime to answer: work does, through `_readiness_for_work`."""
        configured = await self.configured()
        supported = self._store.available
        # No count: readiness is asked constantly, and the settings screen asks `indexed_frames`.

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
        """`readiness` for what is about to read a model: it waits for the runtime's answer."""
        readiness = await self.readiness()
        if not readiness.checking:
            return readiness
        with contextlib.suppress(DeviceUnavailable):
            await asyncio.to_thread(devices_here, self._settings, FEATURE)
        return await self.readiness()

    async def _in_the_way(self, device: str) -> tuple[SmartSearchWhy | None, str | None, bool]:
        """What stops Smart Search while it is on, with its sentence, or two Nones; and whether the
        runtime has still to answer, which is nothing in the way."""
        embedder = await self.embedder()
        if not embedder.installed():
            return (
                SmartSearchWhy.NO_MODELS,
                ("You need to download the models first. Use Settings > Smart Search."),
                False,
            )
        if embedder.broken is not None:
            # The card died under a running session; the runner says what to do.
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

    # --- turning things into numbers -----------------------------------------------------------

    async def describe_query(self, text: str) -> list[float] | None:
        """A typed query as numbers, or None when this install cannot answer by meaning."""
        if not text.strip():
            return None
        readiness = await self._readiness_for_work()
        if not readiness.ready:
            return None
        embedder = await self.embedder()
        try:
            return await embedder.describe_words(text)
        except DeviceUnavailable:
            # A vocabulary that can't load is said by `readiness`; the search takes the ordinary order.
            if embedder.words_refused is None:
                raise
            return None

    def prepare_words(self) -> None:
        """Begin loading the word model a search by look reads with; returns immediately. One load at
        a time, none once asked for under the same settings, nothing while it cannot run."""
        preparing = self._preparing
        if preparing is not None and not preparing.done():
            return
        # A fresh context: the load belongs to no request.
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
            # Marked before the load: a model that will not load is not asked for again here.
            self._prepared_for = embedder
            await embedder.load_words()
        except Exception as failure:
            # The first search loads it instead, as without this.
            log.warning("semantic.prepare.failed", error=str(failure))

    async def _reading(self) -> str | None:
        """The revision every index answer passes through, or None while the switch is off."""
        if not await self.enabled():
            return None
        return (await self.embedder()).revision

    async def describes(self, asset_id: str) -> list[float]:
        """What one file looks like as numbers; empty when the model in use has not described it."""
        revision = await self._reading()
        if revision is None:
            return []
        return await self._frames_of(asset_id, revision)

    async def _frames_of(self, asset_id: str, revision: str) -> list[float]:
        """One file's pooled description, asking the record first, as a vec0 read is a scan."""
        if await self._records.described(asset_id, revision) is None:
            return []
        return await self._store.describes(asset_id, revision=revision)

    async def describes_many(self, asset_ids: Sequence[str]) -> dict[str, list[float]]:
        """What each of these files looks like, as numbers, keyed by file; see the store."""
        revision = await self._reading()
        if revision is None:
            return {}
        return await self._store.describes_many(asset_ids, revision=revision)

    async def describes_anything(self) -> bool:
        """Whether the model in use has described anything at all, in one read."""
        revision = await self._reading()
        if revision is None:
            return False
        return await self._records.describes_anything(revision)

    async def similar_to(
        self, asset_id: str, *, limit: int = CANDIDATES, asker: Viewer | None = None
    ) -> Similar:
        """What else looks like this file, by whichever tier answers, among what `asker` may see."""
        revision = await self._reading() if self._store.available else None
        if revision is not None:
            vector = await self._frames_of(asset_id, revision)
            if vector:
                found = await self._store.nearest_files(
                    vector, revision=revision, limit=limit + 1, asker=asker
                )
                return Similar(
                    tier=Tier.LOOKS,
                    # Every file is nearest to itself, and that is not an answer.
                    neighbours=tuple(one for one in found if one[0] != asset_id)[:limit],
                )
        if self._similar is None:
            return Similar(tier=Tier.MATCHES, neighbours=())
        return await self._similar.perceptual(asset_id, limit=limit, asker=asker)

    async def start_copies(self) -> None:
        """Begin reading what the searches rank in memory, behind the start; nothing while off."""
        revision = await self._reading() if self._store.available else None
        if revision is not None:
            await self._store.start_copies(revision)

    async def nearest(
        self, vector: list[float], *, limit: int, asker: Viewer | None = None
    ) -> list[Neighbour]:
        """The files `asker` may see whose frames sit nearest these numbers, for the model used."""
        revision = await self._reading()
        if revision is None:
            return []
        return await self._store.nearest(vector, revision=revision, limit=limit, asker=asker)

    def _descriptions(self) -> DescriptionWriter:
        """The one queue every file's description is written through, made on first use."""
        if self._writer is None:
            from sift.slices.semantic.writing import DescriptionWriter  # only a pass writes any

            self._writer = DescriptionWriter(self._store)
        return self._writer

    async def describe_frames(
        self,
        asset_id: str,
        frames: list[tuple[int, np.ndarray]],
        *,
        embedder: Embedder | None = None,
    ) -> int:
        """Describe one file's sampled frames, keep them under the set read, or `embedder`'s, and
        record the file as described; nothing while off. Returns how many."""
        if not frames:
            return 0
        if not await self.enabled():
            return 0
        embedder = embedder or await self.embedder()
        described = await embedder.describe_pictures([frame for _, frame in frames])
        await self._descriptions().keep(
            asset_id,
            # `strict`: a missing description would shift every later moment onto the wrong picture.
            [(at_ms, vector) for (at_ms, _), vector in zip(frames, described, strict=True)],
            revision=embedder.revision,
            at_ms=now_ms(),
        )
        return len(described)

    # --- obtaining the models -------------------------------------------------------------------

    async def install_from_file(self, weight_id: str, source: Path) -> None:
        """Take one of the files from a copy the operator already has. The offline answer."""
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
        """Fetch the missing files of the set read and of the set a switch-over writes beside it;
        `force` refetches, `on_file` names each one."""
        chosen = await self.library_set()
        store = weights.store(self._settings)
        families = [chosen.reading] if chosen.beside is None else [chosen.reading, chosen.beside]
        every = {weight.id: weight for family in families for weight in weights.working_set(family)}
        wanted = [weight for weight in every.values() if force or not store.installed(weight)]
        installed: list[str] = []
        for index, weight in enumerate(wanted):
            # Announced before the transfer, so a screen can say which of three files this is.
            if on_file is not None:
                on_file(index, len(wanted), weight.role)
            await store.fetch(weight, progress=progress, fresh=force)
            installed.append(weight.id)
        return installed

    async def clear_index(self, by: Actor | None = None) -> None:
        """Throw the whole index away, numbers and the record of them; not the off switch."""
        await self._store.clear()
        await self._records.forget_all(by)
        log.info("semantic.index.removed")

    # --- describing the library ------------------------------------------------------------------

    async def viewer_for(self, user_id: str) -> Viewer | None:
        """The user a queued job acts for, or None; hidden files included: a job has no session."""
        return await self._repository.load_viewer(user_id, show_hidden=True)

    async def waiting_count(self, viewer: Viewer) -> int | None:
        """How many read files this user can see that the configured model has not described.

        An admin's comes off the library's kept counts: None while they are being built, rather
        than a walk of every file on the poll that finds them missing."""
        # One count in the kernel, the Build sheet's own term, so the two numbers agree.
        lack = replace(await self._still_lacks(), product=VerdictProduct.MEANING)
        if viewer.is_admin:
            kept = await self._content.count_lacking_visible_kept(viewer.id, [lack])
            return None if kept is None else kept.files
        counted = await self._content.count_lacking_visible(viewer.id, [lack])
        return counted.files

    async def unread_count(self) -> int:
        """How many files not read yet will want describing, which `waiting_count` cannot see."""
        return await self._unread.get()

    async def coverage(self, viewer: Viewer) -> Coverage:
        """How far the describing has got for whoever is asking, in one scoped query."""
        embedder = await self.embedder()
        counted = await self._content.count_lacking_visible(
            viewer.id, [self._records.lack(embedder.revision), EVERY_READ_FILE]
        )
        undescribed, library = counted.each
        return Coverage(described=library - undescribed, library=library)

    async def waiting_among(self, asset_ids: Sequence[str]) -> set[str]:
        """Which of these files the configured model has not described; empty while it can't run."""
        if not await self.enabled():
            return set()
        readiness = await self.readiness()
        if not readiness.ready:
            return set()
        # The term the count keeps, asked of these files: one rule for the sheet and the page.
        return await self._content.true_among(await self._still_lacks(), asset_ids)

    async def _still_lacks(self) -> Lack:
        """Not described by the set read, nor by the one a switch-over writes: during one a new file
        is described with the new set alone (`describe_asset`), and is owed nothing after."""
        revision = (await self.embedder()).revision
        beside = (await self.library_set()).beside
        if beside is None:
            return self._records.lack(revision)
        return self._records.lack_both(revision, weights.revision_of(beside))

    def never_described(self) -> Lack:
        """The files no model has described."""
        return self._records.never()

    async def lack(self) -> Lack | None:
        """Not described by the configured model, as a term of the Build's count; None while off."""
        if not await self.enabled():
            return None
        readiness = await self.readiness()
        if not readiness.ready:
            return None
        return await self._still_lacks()

    async def described_count(self, viewer: Viewer | None = None) -> int:
        """How many files the configured model has described; an older model's do not count.
        For a viewer with Hidden locked, less their hidden files, as the walls count."""
        embedder = await self.embedder()
        described = await self._records.described_count(embedder.revision)
        if viewer is None or viewer.show_hidden:
            return described
        return described - await self._records.described_hidden(viewer.id, embedder.revision)

    async def described_by_others(self) -> int:
        """How many files a previous model described: counted among what is still to do."""
        return await self._records.described_by_others((await self.library_set()).kept)

    async def prune_index(self) -> int:
        """Drop the vectors of files gone from the library, as the kernel says. Returns how many."""
        held = await self._store.held_ids()
        if not held:
            return 0
        alive = await self._content.existing_ids(held)
        return await self._store.prune([asset_id for asset_id in held if asset_id not in alive])

    async def indexed_frames(self) -> int:
        """How many moments are held. Zero where the index cannot exist at all."""
        return await self._store.count()

    async def describe_asset(self, asset_id: str, *, on_hold: bool = False) -> int:
        """Read one file, describe its moments and keep them; an unreadable file gets a verdict.

        During a switch-over with the new set alone, so no file is described twice; before its
        models are here the file is left to the switch-over's own walk. One a cancel holds
        (`on_hold`) may never end, so the file is described with the set read."""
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
        """Describe one file with the set a switch-over writes, beside the set searches read;
        nothing with none under way. The same reading, rules and verdicts as `describe_asset`."""
        if not (await self._readiness_for_work()).ready:
            return 0
        embedder = await self.beside_embedder()
        if embedder is None:
            return 0
        if not embedder.installed():
            raise JobHeld(BESIDE_MODELS_MISSING, retry_in=BESIDE_MODELS_RETRY_SECONDS)
        return await self._describe_with(asset_id, embedder)

    async def _describe_with(self, asset_id: str, embedder: Embedder) -> int:
        # Not described again if this revision described it since the last read (`probed_at`): an
        # edit rewrites the bytes, and the re-probe is what refreshes the description.
        on_record = await self._records.described(asset_id, embedder.revision)
        asset = await self._content.get(asset_id)
        read_at_ms = (asset.probed_at * 1000) if asset is not None and asset.probed_at else 0
        if on_record is not None and on_record.at_ms >= read_at_ms:
            log.info("semantic.describe.already", asset_id=asset_id, frames=on_record.frames)
            return on_record.frames
        try:
            source = await media.resolve_decodable(self._content, asset_id, settings=self._settings)
        except media.NoReadableCopy:
            # No copy to read now: a transient verdict, cleared by the next scan that sees the file.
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
            # Damaged bytes do not mend: one verdict, in the decoder's words, and no retry.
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

    # --- moving a library to the set every device runs ----------------------------------------

    @property
    def content(self) -> ContentStore:
        """The library's files, for the routes that count what the switch-over has left."""
        return self._content

    def follow_folders(self, within: Callable[[], Awaitable[Within | None]]) -> None:
        """Where the folders' answers come from: a switch-over leaves out a file only in a
        folder Smart Search is off for, as a run by hand does."""
        self._within = within

    async def switch_lack(self) -> Lack:
        """What a switch-over describes: every file a run by hand would that the set every
        device runs has not described, whether or not the set read has."""
        chosen = await self.library_set()
        target = self._records.lack(weights.revision_of(chosen.beside or weights.STANDARD))
        return replace(target, product=VerdictProduct.MEANING, within=await self._within())

    async def held_back(self) -> int:
        """Files the set read has described and the set written beside has not, whatever keeps
        them from it: the ones search would lose. Nought with no switch-over under way."""
        chosen = await self.library_set()
        if chosen.beside is None:
            return 0
        return await self._records.held_back(
            weights.revision_of(chosen.reading), weights.revision_of(chosen.beside)
        )

    async def held_back_ids(self) -> list[str]:
        """The files `held_back` counts, by id."""
        chosen = await self.library_set()
        if chosen.beside is None:
            return []
        return await self._records.held_back_ids(
            weights.revision_of(chosen.reading), weights.revision_of(chosen.beside)
        )

    async def described_beside_alone(self) -> list[str]:
        """The files only the set written beside has described: owed the set read once a
        switch-over is stopped. Empty with none under way."""
        chosen = await self.library_set()
        if chosen.beside is None:
            return []
        return await self._records.held_back_ids(
            weights.revision_of(chosen.beside), weights.revision_of(chosen.reading)
        )

    async def held_by_reach(self) -> dict[Reach, list[str]]:
        """The files the switch waits for: the untried (OPEN), and the tried that search would
        lose (TRIED). And those search loses without a wait, by why: GONE and REFUSED."""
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
        """The files the switch waits for and the ones it does not, counted among this viewer's."""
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
        """Of the files tried with the new set and not described, how many this viewer may see,
        and a page of them by id and name."""
        held = (await self.held_by_reach()).get(Reach.TRIED, [])
        seen = await self._repository.visible_of(viewer, held)
        shown = [one for one in held if one in seen]
        page = shown[offset : offset + limit]
        names = await self._records.names_of(page)
        return len(shown), [(one, names.get(one)) for one in page]

    async def beside_lack(self) -> Lack | None:
        """Not described by the set a switch-over writes, as a term of the content store's walk
        and counts; None with none under way."""
        if (await self.library_set()).beside is None:
            return None
        return await self.switch_lack()

    async def beside_owes(self) -> Owes | None:
        """The switch-over's work for the Activity row: the files the new set has not described,
        and those it has; None with none under way. A file not read yet is its import's."""
        lack = await self.beside_lack()
        if lack is None:
            return None
        return replace(owes_product(lack, VerdictProduct.MEANING), coming=None)

    async def beside_page(
        self, *, after: str, limit: int, again: bool = True
    ) -> tuple[list[str], str, bool]:
        """A page of the files the set written beside has still to describe, by id after `after`:
        the files, the key of the next page, and whether this was the last. Hidden files are
        among them: the library is described whole. The ones tried before only `again`."""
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
        """Whether a file has not been tried yet, and else the tried ones that search would lose:
        both empty once the new set has described every file it can."""
        untried, tried = await self._beside_left(first_untried=True)
        return (True, []) if untried else (False, tried)

    async def _beside_left(self, *, first_untried: bool = False) -> tuple[list[str], list[str]]:
        """The files the new set has not tried, and the tried ones the set read has described;
        `first_untried` stops at the first page with an untried one."""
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
        """Write down that a task could not describe this file with the new set: tried, so no
        walk after a walk hands it out, until a scan sees the file again."""
        await self._give_up(
            asset_id,
            code="not_described",
            reason="Sift couldn't process this file with the new Smart Search models.",
            transient=True,
        )

    async def switch_state(self, viewer: Viewer) -> SwitchState | None:
        """What moving this library to the set every device runs would take, or how far it has
        got; None for a library that reads that set already and has nothing to clear."""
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
        # Not said until the files are counted, nor where no set has described one to go by.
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
        """Begin describing the library with the set every device runs, beside the one it reads.
        False when it reads that set already or has begun."""
        chosen = await self.library_set()
        if chosen.beside is not None or chosen.reading == weights.STANDARD:
            return False
        began = await self._records.begin_beside(weights.STANDARD)
        self._library_set = None
        await self.note_needs()
        log.info("semantic.switch.begun", began=began)
        return began

    async def switch_now(self) -> bool:
        """Read the set written beside from now on: one short write. Files it has not described
        yet wait for describing like any new file; searches never mix the two sets."""
        chosen = await self.library_set()
        if chosen.beside is None:
            return False
        switched = await self._records.switch(chosen.beside)
        self._library_set = None
        # The old set's models leave the card now; the new set's word model loads on the next ask.
        self.release()
        self._prepared_for = None
        await self.note_needs()
        await self.start_copies()
        log.info("semantic.switch.switched", to=chosen.beside)
        return switched

    async def stop_switch(self) -> bool:
        """Stop describing with the set beside; what it wrote is cleared (`clear_unkept`)."""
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
        """Whether any set's numbers are held that neither the set read nor the one written beside
        is: what a switch, a stopped switch-over or an older model leaves."""
        kept = (await self.library_set()).kept
        return any(one not in kept for one in await self._records.revisions_held())

    async def clear_unkept(self, *, written: Written | None = None) -> int:
        """Clear every set's numbers and records but the kept ones', a batch a write, then the
        model files no library on this device reads. Returns how many frames went."""
        kept = (await self.library_set()).kept
        frames = await clear_other_sets(self._store, self._records, kept, written)
        await self.remove_unneeded_models()
        return frames

    async def note_needs(self) -> None:
        """Write which sets this library reads, for the device's other libraries to see."""
        chosen = await self.library_set()
        sets = [chosen.reading] if chosen.beside is None else [chosen.reading, chosen.beside]
        from sift.slices.semantic import needed  # only a switch-over reads the note

        await asyncio.to_thread(needed.note_needs, self._settings, sets)

    async def remove_unneeded_models(self) -> int:
        """Remove the files of every set no library on this device reads. Returns bytes freed."""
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
        """Write down that this file could not be described, and why. See `file_verdicts`."""
        await self._content.record_verdict(
            asset_id, VerdictProduct.MEANING, code=code, reason=reason, transient=transient
        )
        log.info("semantic.describe.gave_up", asset_id=asset_id, code=code, transient=transient)


SERVICE: Part[SemanticService] = Part("semantic")
