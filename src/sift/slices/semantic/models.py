# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shapes the search-by-meaning endpoints send and accept; none carries a vector."""

from __future__ import annotations

from pydantic import Field

from sift.kernel.wire import Wire
from sift.slices.semantic.service import SmartSearchWhy


class HeldBackFile(Wire):
    """A file the new models haven't described, which holds the switch back."""

    id: str
    name: str | None = None


class HeldBackFiles(Wire):
    """The files that hold the switch back, a page at a time, of those this viewer may see."""

    total: int
    files: list[HeldBackFile]


class SemanticSwitch(Wire):
    """Moving a library to the set every device runs: offered, under way, or switched with the
    old descriptions still being cleared. Percentages are `weights.FOUND_FIRST`; the seconds come from this device's own pace, None with none yet."""

    reading: str
    target: str
    under_way: bool = False
    found_first_now: float
    found_first_after: float
    described: int = 0
    waiting: int | None = None
    download_bytes: int = 0
    disk_bytes: int = 0
    seconds_low: int | None = None
    seconds_high: int | None = None
    running_jobs: int = 0
    clearing: int = 0
    #: With no task of it left, of the files this viewer may see (`service.HeldBack`); 0 before.
    held_back: int = 0
    untried: int = 0
    gone: int = 0
    unreadable: int = 0
    #: The file, where it is one.
    held_back_file: HeldBackFile | None = None
    #: Whether the switch waits, and for no file this viewer may see.
    held_back_unseen: bool = False
    #: Its tasks were canceled: nothing walks until Describe again or Run now is pressed.
    on_hold: bool = False


class SwitchStarted(Wire):
    """A press on the switch-over: the jobs it queued, if any."""

    job_id: str | None = None


class SemanticStatus(Wire):
    """What the settings screen draws, and what the feature can currently do."""

    supported: bool
    enabled: bool
    ready: bool
    family: str
    device: str
    indexed_frames: int = 0
    described_files: int = 0
    #: False while the library's kept counts are built: `waiting_files` is no figure yet.
    counted: bool = True
    waiting_files: int = 0
    unread_files: int = 0
    running_jobs: int = 0
    problem: str | None = None
    why: SmartSearchWhy | None = None
    #: The model runtime has not said yet what it can run on here: ask again.
    device_checking: bool = False
    #: Files from a previous model: out of every search until Build describes them again.
    described_by_another_model: int = 0
    installed: list[str] = Field(default=[])
    #: Moving to the set every device runs; None where there is nothing to move or clear.
    switch: SemanticSwitch | None = None


class SemanticAvailable(Wire):
    """If Smart Search can answer anything right now, and what is in the way when not."""

    available: bool
    why: SmartSearchWhy | None


class SemanticCoverage(Wire):
    """How much of the library a search by meaning can currently reach, for this viewer."""

    described: int = 0
    library: int = 0


class ModelsFetchStarted(Wire):
    """The job now downloading the models."""

    job_id: str


class IndexRemoved(Wire):
    """What removing the index will take, and the job taking it."""

    removed_frames: int = 0
    job_id: str | None = None


class SimilarItem(Wire):
    """One file that looks like the one asked about."""

    id: str
    media_type: str = ""
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    art: str | None = None
    #: No copy of the file is anywhere Sift can read now.
    unreachable: bool = False


class SimilarPage(Wire):
    """What looks like this file, and which of the two ways found it."""

    tier: str
    items: list[SimilarItem] = Field(default=[])
