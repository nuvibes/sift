# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from functools import partial

from fastapi import FastAPI

from sift.kernel import media, wiring
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import DuplicateReads
from sift.kernel.covers import CoverHandle, SubjectCovers
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobQueue
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.records import Subject
from sift.kernel.vocabulary import VIA_STASH_LIBRARY
from sift.kernel.wiring import provide
from sift.kernel.workbench import Workbench
from sift.slices import (
    dedup,
    faces,
    library_roots,
    people,
    photo_sets,
    semantic,
    settings_hub,
    stash_boxes,
    stash_migration,
    suggestions,
    tags_ratings,
    watermarks,
    workbench,
)
from sift.slices.faces.store_left_out import LeftOutStore
from sift.slices.swap.landed_folders import folders_made
from sift.slices.workbench.person_runs import ScanRuns
from sift.wiring.built import Storage, Understanding
from sift.wiring.face_subscriptions import build_face_subscriptions
from sift.wiring.file_actions import Returning
from sift.wiring.stash_doors import stash_doors

log = get_logger(__name__)


class _PhotoSetMaker:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def _service(self) -> photo_sets.PhotoSetService:
        return wiring.part_of_app(self._app, photo_sets.SERVICE)

    async def make(self, asset_ids: Sequence[str], *, name: str) -> str | None:
        return await photo_sets.set_from_stash_library(
            asset_ids,
            name=name,
            content=wiring.part_of_app(self._app, wiring.CONTENT),
            service=self._service(),
        )

    async def holding(self, asset_ids: Sequence[str]) -> str | None:
        return await self._service().holding(asset_ids)


def _photo_set_maker(app: FastAPI) -> _PhotoSetMaker:
    return _PhotoSetMaker(app)


def _post_sets(app: FastAPI, store: Storage) -> suggestions.PostSets:

    async def derive(asset_ids: Sequence[str], name: str) -> suggestions.MadeSet | None:
        made = await photo_sets.set_from_post(
            asset_ids,
            name=name,
            content=store.content,
            service=wiring.part_of_app(app, photo_sets.SERVICE),
        )
        return None if made is None else suggestions.MadeSet(id=made.id, name=made.name)

    async def forget(photo_set_id: str, by: Viewer) -> None:
        await wiring.part_of_app(app, photo_sets.SERVICE).delete(
            photo_set_id, actor=Actor.user(by.id)
        )

    return suggestions.PostSets(derive=derive, forget=forget)


def _picture_fields(store: Storage, settings: Settings) -> suggestions.PictureFields:

    async def read(asset_id: str) -> suggestions.PictureMetadata:
        try:
            source = await media.resolve_decodable(store.content, asset_id, settings=settings)
        except media.NoReadableCopy:
            return suggestions.PictureMetadata()
        return await suggestions.read_picture_fields(source.path, settings=settings)

    return suggestions.PictureFields(read=read)


def _swap_folders(store: Storage) -> suggestions.SwapFolders:

    async def made() -> suggestions.Arrivals:
        found = await folders_made(store.database)
        return suggestions.Arrivals(containers=found.containers, by_name=found.people)

    return suggestions.SwapFolders(made=made)


def _build_faces(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    hub: settings_hub.SettingsService,
    workbench_store: workbench.Store,
    queue: JobQueue,
) -> tuple[faces.FaceService, faces.FaceEvidence]:
    reindexer = wiring.part_of_app(app, wiring.REINDEXER)
    face_store = faces.Store(store.database, data_dir=settings.data_dir)
    face_service = faces.FaceService(
        store=face_store,
        content=store.content,
        repository=store.access,
        preferences=hub,
        settings=settings,
        hardware=hardware,
        reindexer=reindexer,
        recorder=workbench_store,
    )
    provide(app, faces.SERVICE, face_service)
    build_face_subscriptions(app, store.database, face_service, queue)
    box_pictures = stash_boxes.StarterPictures(wiring.part_of_app(app, stash_boxes.SERVICE))
    provide(app, wiring.BOX_PICTURES, box_pictures)
    faces.register_handlers(
        service=face_service,
        door=box_pictures,
        regroup_settles_into=(suggestions.SUGGESTION_SCAN,),
        left_out=LeftOutStore(store.database),
    )
    faces.register_agreeing(face_service)
    faces.register_refusing(face_service)
    provide(app, wiring.RECOGNITION, faces.Recognition(face_service, queue=queue))
    face_evidence = faces.FaceEvidence(
        store.database, preferences=hub, store=face_store, teacher=face_service, queue=queue
    )
    provide(app, wiring.FACE_EVIDENCE, face_evidence)
    provide(app, wiring.FILE_FACES, faces.NamesOnFiles(face_store, queue=queue))
    return face_service, face_evidence


def _build_suggestions(
    app: FastAPI,
    settings: Settings,
    store: Storage,
    hub: settings_hub.SettingsService,
    workbench_store: workbench.Store,
    queue: JobQueue,
    face_evidence: faces.FaceEvidence,
) -> suggestions.SuggestionService:
    folder_suggestions = suggestions.SuggestionService(
        store=suggestions.Store(store.database),
        access=store.access,
        faces=face_evidence,
        preferences=hub,
        recorder=workbench_store,
        sets=_post_sets(app, store),
        pictures=_picture_fields(store, settings),
        swap_folders=_swap_folders(store),
    )
    provide(app, suggestions.SERVICE, folder_suggestions)
    suggestions.register_handlers(service=folder_suggestions)
    return folder_suggestions


def _register_piles(
    app: FastAPI,
    settings: Settings,
    store: Storage,
    hub: settings_hub.SettingsService,
    board: Workbench,
    folder_suggestions: suggestions.SuggestionService,
) -> None:
    reindexer = wiring.part_of_app(app, wiring.REINDEXER)
    board.register(suggestions.FolderQueue(folder_suggestions))
    board.register(suggestions.ShowingOthersQueue(folder_suggestions))
    board.register(suggestions.FiledQueue(folder_suggestions))
    board.register(suggestions.FiledFromFilenamesQueue(folder_suggestions))
    board.register(dedup.DedupQueue(wiring.part_of_app(app, dedup.SERVICE), store.access, hub))
    board.register(dedup.ReclaimQueue(wiring.part_of_app(app, dedup.SERVICE), store.access))
    board.register_reverser(
        dedup.CarriedAttributions(wiring.part_of_app(app, dedup.SERVICE), store.access)
    )
    board.register_reverser(
        dedup.CopiesRemoved(
            wiring.part_of_app(app, dedup.COPIES),
            Returning(app),
            hub,
        )
    )
    board.register(library_roots.QuarantineQueue(settings, hub))
    board.register(library_roots.SkippedQueue(wiring.part_of_app(app, library_roots.SERVICE)))
    board.register(
        people.UsernameQueue(
            wiring.part_of_app(app, people.SERVICE), store.access, touched=reindexer.touched_many
        )
    )
    off_files = people.OffFiles(
        store.database,
        store.access,
        faces=wiring.part_of_app(app, wiring.FILE_FACES),
        recorder=wiring.part_of_app(app, wiring.RECORDER),
        touched=reindexer.touched_many,
    )
    provide(app, people.OFF_FILES, off_files)
    board.register_reverser(off_files)
    board.register_reverser(
        people.OnFiles(store.database, store.access, touched=reindexer.touched_many)
    )
    board.register_reverser(
        tags_ratings.TagsOnFiles(store.database, store.access, touched=reindexer.touched_many)
    )
    off_sites = people.OffSites(
        store.database,
        store.access,
        recorder=wiring.part_of_app(app, wiring.RECORDER),
        touched=reindexer.touched_many,
    )
    provide(app, people.OFF_SITES, off_sites)
    board.register_reverser(off_sites)


def _register_face_piles(
    board: Workbench, face_service: faces.FaceService, queue: JobQueue
) -> None:
    board.register(faces.SuggestionsQueue(face_service))
    board.register(faces.ToNameQueue(face_service))
    board.register(faces.PeopleKnownQueue(face_service))
    board.register_reverser(faces.DisagreementsRecords(face_service))
    board.register_reverser(faces.IgnoredRecords(face_service))
    board.register_reverser(faces.IdentifiedRecords(face_service, queue=queue))
    board.register_reverser(faces.DifferentPeopleRecords(face_service))
    board.register_reverser(faces.AskedOnlyRecords())
    board.register_reverser(faces.RetiredPickRecords())
    board.register_reverser(faces.BoxQuestionRecords())
    board.register_reverser(faces.StarterRecords(face_service))
    board.register_reverser(faces.FingerprintRecords(face_service))
    board.register_reverser(faces.RemovedFingerprintRecords())
    board.register_reverser(faces.RemovedPackRecords(face_service))
    board.register_reverser(faces.UpdatedPackRecords())


def _register_stash_piles(app: FastAPI, store: Storage, board: Workbench) -> None:
    stash_service = wiring.part_of_app(app, stash_boxes.SERVICE)
    board.register(
        stash_boxes.TaggerQueue(
            stash_service,
            store.access,
            writer=lambda: stash_boxes.file_writer(
                wiring.part_of_app_or_none(app, wiring.ENRICHER)
            ),
        )
    )
    board.register(stash_boxes.LinkedQueue(stash_service, store.access))
    board.register(stash_boxes.UndecidedQueue(stash_service, store.access))
    board.register(
        stash_boxes.StudioQueue(stash_boxes.CreatorStudios(store.database), store.access)
    )
    reconciler = stash_boxes.Reconciler(
        stash_service,
        wiring.part_of_app(app, wiring.ENRICHER),
        wiring.part_of_app(app, wiring.SETTINGS_HUB),
        store.access,
    )
    provide(app, stash_boxes.RECONCILER, reconciler)
    provide(app, wiring.DISAGREEMENTS, reconciler)
    board.register_reverser(stash_boxes.ReconcileReceipts(reconciler))


def _subject_covers(app: FastAPI) -> SubjectCovers:
    subject_covers = SubjectCovers(wiring.part_of_app(app, wiring.COVER_PICTURES))
    people_service = wiring.part_of_app(app, people.SERVICE)
    tag_service = wiring.part_of_app(app, tags_ratings.SERVICE)
    subject_covers.register(
        Subject.PERSON,
        CoverHandle(
            chosen=partial(people_service.chosen_cover, "person"),
            point_at=lambda local_id, upload_id, actor, box: people_service.set_person_cover(
                local_id, None, None, upload_id, actor=actor, box=box
            ),
        ),
    )
    subject_covers.register(
        Subject.SITE,
        CoverHandle(
            chosen=partial(people_service.chosen_cover, "site"),
            point_at=lambda local_id, upload_id, actor, box: people_service.set_site_cover(
                local_id, None, None, upload_id, actor=actor, box=box
            ),
        ),
    )
    subject_covers.register(
        Subject.TAG,
        CoverHandle(
            chosen=tag_service.chosen_cover,
            point_at=lambda local_id, upload_id, actor, box: tag_service.set_cover(
                local_id, None, None, upload_id, actor=actor, box=box
            ),
        ),
    )
    provide(app, wiring.SUBJECT_COVERS, subject_covers)
    return subject_covers


def _build_stash_entities(
    app: FastAPI, settings: Settings, store: Storage, face_service: faces.FaceService
) -> None:
    stash_service = wiring.part_of_app(app, stash_boxes.SERVICE)
    subject_covers = _subject_covers(app)
    entity_enricher = stash_boxes.EntityEnricher(
        stash_service,
        store.access,
        wiring.part_of_app(app, wiring.ENRICHER),
        wiring.part_of_app(app, wiring.SETTINGS_HUB),
        subject_covers,
        naming=wiring.part_of_app(app, wiring.NAMING),
        recognition=wiring.part_of_app(app, wiring.RECOGNITION),
    )
    provide(app, stash_boxes.ENTITIES, entity_enricher)
    stash_boxes.register_handlers(
        service=stash_service,
        deps=stash_boxes.ScanDeps(
            access=store.access,
            settings=wiring.part_of_app(app, wiring.SETTINGS_HUB),
            enricher=wiring.part_of_app(app, wiring.ENRICHER),
            naming=wiring.part_of_app(app, wiring.NAMING),
            viewer_for=face_service.viewer_for,
        ),
        entities=entity_enricher,
    )
    migration = stash_migration.StashMigration(
        store.database,
        settings,
        store.library,
        stash_boxes.filing_as(wiring.part_of_app(app, wiring.ENRICHER), VIA_STASH_LIBRARY),
        wiring.part_of_app(app, wiring.NAMING),
        wiring.part_of_app(app, wiring.USER_STATE),
        _photo_set_maker(app),
        content=store.content,
        doors=stash_doors(app),
    )
    provide(app, stash_migration.SERVICE, migration)
    stash_migration.register_stash_handlers(migration)


def _build_semantic(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    hub: settings_hub.SettingsService,
    queue: JobQueue,
) -> semantic.SemanticService:
    vectors = semantic.VectorStore(store.database)
    provide(app, semantic.STORE, vectors)
    if not vectors.available:
        log.info("semantic.unavailable", reason="the vector add-on did not load")
    described = semantic.Records(store.database)
    meaning = semantic.SemanticService(
        store=vectors,
        records=described,
        content=store.content,
        repository=store.access,
        similar=semantic.SimilarFinder(DuplicateReads(store.database), store.database),
        preferences=hub,
        settings=settings,
        hardware=hardware,
    )
    provide(app, semantic.SERVICE, meaning)
    tiles = semantic.WholePicture(content=store.content, records=described)
    provide(app, semantic.WHOLE_PICTURE, tiles)
    semantic.register_handlers(service=meaning, tiles=tiles, queue=queue)
    provide(app, wiring.SEMANTIC_SEARCH, semantic.SemanticSearch(meaning))
    return meaning


def _build_watermarks(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    hub: settings_hub.SettingsService,
    workbench_store: workbench.Store,
    board: Workbench,
) -> watermarks.WatermarkService:
    marks = watermarks.WatermarkService(
        store=watermarks.Store(store.database),
        content=store.content,
        repository=store.access,
        settings=settings,
        hardware=hardware,
        preferences=hub,
        recorder=workbench_store,
    )
    provide(app, watermarks.SERVICE, marks)
    watermarks.register_handlers(service=marks)
    board.register_reverser(watermarks.WatermarkFilings(marks))
    return marks


def _build_photo_sets(
    app: FastAPI,
    store: Storage,
    workbench_store: workbench.Store,
    board: Workbench,
    queue: JobQueue,
) -> None:
    service = wiring.part_of_app(app, photo_sets.SERVICE)
    photo_sets.register_handlers(service=service)
    filling = photo_sets.Filling(database=store.database, service=service)
    photo_sets.register_filling(filling)
    provide(app, photo_sets.FILLING, filling)
    by_hand = photo_sets.SetsByHand(
        database=store.database,
        service=service,
        content=store.content,
        access=store.access,
        recorder=workbench_store,
        filling=filling,
        queue=queue,
    )
    provide(app, photo_sets.BY_HAND, by_hand)
    board.register_reverser(by_hand)
    board.register_reverser(photo_sets.shoots_retired.RetiredShoots())


def build_understanding(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    store: Storage,
    hub: settings_hub.SettingsService,
    workbench_store: workbench.Store,
    queue: JobQueue,
) -> Understanding:
    face_service, face_evidence = _build_faces(
        app, settings, hardware, store, hub, workbench_store, queue
    )
    board = Workbench(person_runs=ScanRuns())
    provide(app, wiring.WORKBENCH, board)
    provide(
        app,
        workbench.SERVICE,
        workbench.WorkbenchService(store=workbench_store, workbench=board),
    )
    folder_suggestions = _build_suggestions(
        app, settings, store, hub, workbench_store, queue, face_evidence
    )
    _register_piles(app, settings, store, hub, board, folder_suggestions)
    _register_face_piles(board, face_service, queue)
    _register_stash_piles(app, store, board)
    _build_stash_entities(app, settings, store, face_service)
    meaning = _build_semantic(app, settings, hardware, store, hub, queue)
    marks = _build_watermarks(app, settings, hardware, store, hub, workbench_store, board)
    _build_photo_sets(app, store, workbench_store, board, queue)
    return Understanding(faces=face_service, semantic=meaning, watermarks=marks, workbench=board)
