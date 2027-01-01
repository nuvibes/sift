# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.quiet_hours import WHEN_WORK
from sift.kernel.jobs.schedules import PER_FILE, ScheduledTask, register_schedule
from sift.slices.faces import forgetting, schema, settings, tidy
from sift.slices.faces.evidence import FaceEvidence
from sift.slices.faces.jobs import (
    FACE_BOX_QUESTIONS,
    FACE_FETCH_WEIGHTS,
    FACE_FLOOR,
    FACE_PEOPLE_FROM_FILES,
    FACE_REGROUP,
    FACE_REMATCH,
    FACE_REMEASURE,
    FACE_SCAN,
    FACE_WHOLE_PICTURE,
    AskedOnlyRecords,
    StarterRecords,
    register_handlers,
)
from sift.slices.faces.jobs import (
    scan as scan_file,
)
from sift.slices.faces.jobs_agree import register_agreeing
from sift.slices.faces.jobs_refuse import register_refusing
from sift.slices.faces.jobs_subscriptions import (
    CHECK_EVERY_SECONDS,
    FACE_SUBSCRIPTIONS,
    register_subscription_handlers,
)
from sift.slices.faces.models import (
    Attribution,
    Depth,
    Finding,
    Origin,
    PileStatus,
    ScanStatus,
    ToCheckKind,
    ToCheckShow,
)
from sift.slices.faces.names_on_files import NamesOnFiles
from sift.slices.faces.packs import Pack, PackError
from sift.slices.faces.queue import (
    DISAGREEMENTS,
    IDENTIFIED,
    IGNORED,
    PEOPLE_KNOWN,
    SUGGESTIONS,
    TO_NAME,
    DisagreementsRecords,
    IdentifiedRecords,
    IgnoredRecords,
    PeopleKnownQueue,
    SuggestionsQueue,
    ToNameQueue,
)
from sift.slices.faces.references import PersonReport
from sift.slices.faces.router import router
from sift.slices.faces.runner import DeviceUnavailable
from sift.slices.faces.service import (
    FACE_STARTERS,
    MODELS_NOT_INSTALLED,
    SERVICE,
    WAITS_FOR_THE_MODELS,
    FacesDisabled,
    FaceService,
    Recognition,
    SettingsReader,
    status_of,
)
from sift.slices.faces.service_box import BoxQuestionRecords
from sift.slices.faces.service_fingerprints import FingerprintRecords
from sift.slices.faces.service_learning import RetiredPickRecords
from sift.slices.faces.service_pack_removal import RemovedPackRecords
from sift.slices.faces.service_pack_update import UpdatedPackRecords
from sift.slices.faces.service_pairs import DifferentPeopleRecords
from sift.slices.faces.service_subscriptions import (
    FACE_SUBSCRIPTION_CHECK,
    SUBSCRIPTIONS,
    Subscriptions,
)
from sift.slices.faces.service_waiting import RemovedFingerprintRecords
from sift.slices.faces.settings import (
    BUDGET_KEY,
    CORE_SHARE_KEY,
    ENABLED_KEY,
    MODEL_KEY,
    PEOPLE_FROM_FILES_KEY,
    THREAD_COUNT_KEY,
    resolve_core_share,
    scans_at_once,
)
from sift.slices.faces.store import PRODUCT, Store
from sift.slices.faces.store_subscriptions import SubscriptionsStore
from sift.slices.faces.subscription_fetch import Opener, Vet
from sift.slices.faces.weights import CATALOG, WeightError

settings.register()
tidy.register()

register_schedule(
    ScheduledTask(
        id="faces",
        title="Identify faces",
        explain=(
            "Finds faces in new files and files Sift hasn't scanned yet, and matches "
            "the faces to your People."
        ),
        job_type=FACE_SCAN,
        needs_starter=True,
        when_default=WHEN_WORK,
        set_in="faces",
        unit=PER_FILE,
        switch=ENABLED_KEY,
    )
)

register_schedule(
    ScheduledTask(
        id="face-subscriptions",
        title="Check subscribed facial fingerprints",
        explain=(
            "Checks the facial fingerprints files you subscribed to for a new version. Sift"
            " doesn't send anything about your library."
        ),
        job_type=FACE_SUBSCRIPTIONS,
        every=lambda _values: CHECK_EVERY_SECONDS,
        set_in="faces",
        shown=False,
        switch=ENABLED_KEY,
    )
)

__all__ = [
    "BUDGET_KEY",
    "CATALOG",
    "CORE_SHARE_KEY",
    "DISAGREEMENTS",
    "ENABLED_KEY",
    "FACE_BOX_QUESTIONS",
    "FACE_FETCH_WEIGHTS",
    "FACE_FLOOR",
    "FACE_PEOPLE_FROM_FILES",
    "FACE_REGROUP",
    "FACE_REMATCH",
    "FACE_REMEASURE",
    "FACE_SCAN",
    "FACE_STARTERS",
    "FACE_SUBSCRIPTIONS",
    "FACE_SUBSCRIPTION_CHECK",
    "FACE_WHOLE_PICTURE",
    "IDENTIFIED",
    "IGNORED",
    "MODELS_NOT_INSTALLED",
    "MODEL_KEY",
    "PEOPLE_FROM_FILES_KEY",
    "PEOPLE_KNOWN",
    "PRODUCT",
    "SERVICE",
    "SUBSCRIPTIONS",
    "SUGGESTIONS",
    "THREAD_COUNT_KEY",
    "TO_NAME",
    "WAITS_FOR_THE_MODELS",
    "AskedOnlyRecords",
    "Attribution",
    "BoxQuestionRecords",
    "Depth",
    "DeviceUnavailable",
    "DifferentPeopleRecords",
    "DisagreementsRecords",
    "FaceEvidence",
    "FaceService",
    "FacesDisabled",
    "Finding",
    "FingerprintRecords",
    "IdentifiedRecords",
    "IgnoredRecords",
    "NamesOnFiles",
    "Opener",
    "Origin",
    "Pack",
    "PackError",
    "PeopleKnownQueue",
    "PersonReport",
    "PileStatus",
    "Recognition",
    "RemovedFingerprintRecords",
    "RemovedPackRecords",
    "RetiredPickRecords",
    "ScanStatus",
    "SettingsReader",
    "StarterRecords",
    "Store",
    "Subscriptions",
    "SubscriptionsStore",
    "SuggestionsQueue",
    "ToCheckKind",
    "ToCheckShow",
    "ToNameQueue",
    "UpdatedPackRecords",
    "Vet",
    "WeightError",
    "forgetting",
    "register_agreeing",
    "register_handlers",
    "register_refusing",
    "register_subscription_handlers",
    "resolve_core_share",
    "router",
    "scan_file",
    "scans_at_once",
    "schema",
    "settings",
    "status_of",
    "tidy",
]
