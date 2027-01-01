# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine, Sequence
from typing import Any

from fastapi import FastAPI, Request
from starlette.requests import HTTPConnection

from sift.kernel import where
from sift.kernel.access import Repository, Viewer
from sift.kernel.changes import ChangeBus
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    EntityStateStore,
    LibraryStore,
    UserStateStore,
)
from sift.kernel.covers import CoverPictures, SubjectCovers
from sift.kernel.db import Database, SqliteCapabilities
from sift.kernel.diagnostics import (
    LoopBacklogWatch,
    LoopWatchdog,
    ReadPoolWatch,
    SlowestWork,
    ThreadPoolWatch,
    WidestReads,
)
from sift.kernel.enrichment import Enricher, Naming
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobQueue, WorkAhead, WorkerPool
from sift.kernel.jobs.glance import QueueGlance
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.task_state import Refused
from sift.kernel.lanes import StorageLanes
from sift.kernel.media import Accelerator
from sift.kernel.seams import (
    BoxPicturesSeam,
    DisagreementSeam,
    FaceEvidenceSeam,
    FileFacesSeam,
    FilterEngine,
    ForgetGoneSeam,
    PhotoSetSeam,
    RecognitionSeam,
    ReindexSeam,
    SemanticSeam,
    SettingsSeam,
    StillSeam,
    UrlImporter,
)
from sift.kernel.workbench import Recorder, Workbench


class Part[T]:
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return f"Part({self.name!r})"


def provide[T](app: FastAPI, part: Part[T], value: T) -> None:
    setattr(app.state, part.name, value)


def part_of[T](connection: HTTPConnection, part: Part[T]) -> T:
    try:
        return getattr(connection.app.state, part.name)  # type: ignore[no-any-return]
    except AttributeError:
        raise RuntimeError(f"{part.name!r} was never built; start-up did not publish it") from None


def part_of_app[T](app: FastAPI, part: Part[T]) -> T:
    try:
        return getattr(app.state, part.name)  # type: ignore[no-any-return]
    except AttributeError:
        raise RuntimeError(f"{part.name!r} was never built; start-up did not publish it") from None


def part_or_none[T](connection: HTTPConnection, part: Part[T]) -> T | None:
    found: T | None = getattr(connection.app.state, part.name, None)
    return found


def part_of_app_or_none[T](app: FastAPI, part: Part[T]) -> T | None:
    found: T | None = getattr(app.state, part.name, None)
    return found


def hold[T](connection: HTTPConnection, part: Part[T], value: T) -> None:
    setattr(connection.app.state, part.name, value)


ACCESS: Part[Repository] = Part("access")

DATABASE: Part[Database] = Part("database")
CONTENT: Part[ContentStore] = Part("content")
LIBRARY: Part[LibraryStore] = Part("library")
USER_STATE: Part[UserStateStore] = Part("user_state")
ENTITY_STATE: Part[EntityStateStore] = Part("entity_state")
QUEUE: Part[JobQueue] = Part("queue")
WORK_AHEAD: Part[WorkAhead] = Part("work_ahead")
POOL: Part[WorkerPool] = Part("pool")
LEDGER: Part[Ledger] = Part("ledger")
QUEUE_GLANCE: Part[Callable[[Viewer], Awaitable[QueueGlance]]] = Part("queue_glance")
REFUSED: Part[Refused] = Part("refused")
WORKBENCH: Part[Workbench] = Part("workbench")
ENRICHER: Part[Enricher] = Part("enricher")
NAMING: Part[Naming] = Part("naming")
RECORDER: Part[Recorder] = Part("recorder")
SETTINGS: Part[Settings] = Part("settings")
HARDWARE: Part[HardwareReport] = Part("hardware")

ACCELERATOR: Part[Accelerator] = Part("accelerator")
SQLITE: Part[SqliteCapabilities] = Part("sqlite")
WATCHDOG: Part[LoopWatchdog] = Part("watchdog")

CHANGES: Part[ChangeBus] = Part("changes")

URL_IMPORTER: Part[UrlImporter] = Part("downloads")
THREADS: Part[ThreadPoolWatch] = Part("threads")
LANES: Part[StorageLanes] = Part("lanes")

READS: Part[ReadPoolWatch] = Part("reads")

BACKLOG: Part[LoopBacklogWatch] = Part("backlog")

SLOWEST: Part[SlowestWork] = Part("slowest")
WIDEST: Part[WidestReads] = Part("widest")

ON_SETTINGS_CHANGED: Part[Callable[[set[str]], Coroutine[Any, Any, None]]] = Part(
    "on_settings_changed"
)

ON_FOLDER_ADDED: Part[Callable[[str, str | None, bool], Coroutine[Any, Any, bool]]] = Part(
    "on_folder_added"
)


SETTINGS_HUB: Part[SettingsSeam] = Part("settings_hub")
FILTER_ENGINE: Part[FilterEngine] = Part("filter_engine")
SUBJECT_COVERS: Part[SubjectCovers] = Part("subject_covers")

COVER_PICTURES: Part[CoverPictures] = Part("cover_pictures")

REINDEXER: Part[ReindexSeam] = Part("reindexer")
STILLS: Part[StillSeam] = Part("stills")

FORGET_GONE: Part[ForgetGoneSeam] = Part("forget_gone")

RECOGNITION: Part[RecognitionSeam] = Part("recognition")

BOX_PICTURES: Part[BoxPicturesSeam] = Part("box_pictures")

SEMANTIC_SEARCH: Part[SemanticSeam] = Part("semantic_search")

FACE_EVIDENCE: Part[FaceEvidenceSeam] = Part("face_evidence")

FILE_FACES: Part[FileFacesSeam] = Part("file_faces")

DISAGREEMENTS: Part[DisagreementSeam] = Part("disagreements")

PHOTO_SET_MAKER: Part[PhotoSetSeam] = Part("photo_set_maker")


def access(request: Request) -> Repository:
    return part_of(request, ACCESS)


def database(request: Request) -> Database:
    return part_of(request, DATABASE)


def content(request: Request) -> ContentStore:
    return part_of(request, CONTENT)


def library(request: Request) -> LibraryStore:
    return part_of(request, LIBRARY)


def user_state(request: Request) -> UserStateStore:
    return part_of(request, USER_STATE)


def entity_state(request: Request) -> EntityStateStore:
    return part_of(request, ENTITY_STATE)


def queue(request: Request) -> JobQueue:
    return part_of(request, QUEUE)


def work_ahead(request: Request) -> WorkAhead:
    return part_of(request, WORK_AHEAD)


def ledger(request: Request) -> Ledger:
    return part_of(request, LEDGER)


def settings(request: Request) -> Settings:
    return part_of(request, SETTINGS)


def hardware(request: Request) -> HardwareReport:
    return part_of(request, HARDWARE)


def workbench(request: Request) -> Workbench:
    return part_of(request, WORKBENCH)


def enricher(request: Request) -> Enricher:
    return part_of(request, ENRICHER)


def recorder(request: Request) -> Recorder:
    return part_of(request, RECORDER)


def settings_hub(request: Request) -> SettingsSeam:
    return part_of(request, SETTINGS_HUB)


def filter_engine(request: Request) -> FilterEngine:
    return part_of(request, FILTER_ENGINE)


def cover_pictures(request: Request) -> CoverPictures:
    return part_of(request, COVER_PICTURES)


def reindexer(request: Request) -> ReindexSeam:
    return part_of(request, REINDEXER)


def forget_gone(request: Request) -> ForgetGoneSeam:
    return part_of(request, FORGET_GONE)


def stills(request: Request) -> StillSeam:
    return part_of(request, STILLS)


def subject_covers(request: Request) -> SubjectCovers:
    return part_of(request, SUBJECT_COVERS)


async def whereabouts(
    request: Request,
    viewer: Viewer,
    *,
    root_id: str | None = None,
    places: Sequence[tuple[str, str]] | None = None,
) -> where.Whereabouts:
    return await where.whereabouts(
        viewer,
        access=access(request),
        library=library(request),
        settings=settings_hub(request),
        root_id=root_id,
        places=places,
    )
