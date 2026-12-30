# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the self-test looks like on the wire: declared, so a new field reaches the client only
when it is added here."""

from __future__ import annotations

from pydantic import Field

from sift.kernel import sizes
from sift.kernel.wire import Wire
from sift.slices.performance.measure_encoder import CardCurve
from sift.slices.performance.measure_models import ModelCurve


class LevelView(Wire):
    """One run at one many-at-once level."""

    at_once: int
    seconds: float
    finished: int
    per_second: float
    responsive: bool
    """False: Sift stopped keeping up at this level, so it is never recommended."""


class StorageLevelView(Wire):
    """One run against one storage: this many files read at the same time, and what came back."""

    at_once: int
    seconds: float
    megabytes: float
    megabytes_per_second: float


class DecodeView(Wire):
    """How fast this machine decodes and seeks, measured with the test clip at 720p."""

    frames_per_second: float
    seek_seconds: float


class StorageCurveView(Wire):
    """One storage as more files were read at the same time; `best_at_once` None where nothing was."""

    storage: str
    """An id for the storage, never its path: the answer may leave the home network."""
    label: str
    folders: str = ""
    """The library folders on it now; `label` is the storage's own short name."""
    folder_count: int = 0
    """How many library folders are on it now, counted rather than read off `folders`."""
    remote: bool
    levels: list[StorageLevelView] = Field(default=[])
    failed: str | None = None
    best_at_once: int | None = None
    reads_at_once: int | None = None
    """The most files Sift reads here at the same time; null for a local drive it doesn't limit."""
    ceiling_mb_per_second: float | None = None
    """The most any level gave: what the storage can give."""
    small_files_per_second: float | None = None
    """Small files read whole a second at the answer's width, as a scan reads pictures."""
    small_mb_per_second: float | None = None
    listed_per_second: float | None = None
    """Entries listed a second, as a scan's walk lists a folder."""
    achieved_mb_per_second: float | None = None
    """What Sift's own reads got here over the last minutes of reading; null before any."""
    achieved_percent: int | None = None
    """The achieved rate as a share of the ceiling."""
    read_megabytes: float | None = None
    """What Sift has read here since it started; null where it has read nothing."""


class MeasurementView(Wire):
    cores: int
    levels: list[LevelView] = Field(default=[])
    failed: str | None = None
    """Why nothing was measured, so a test that could not run does not read as a slow machine."""
    storages: list[StorageCurveView] = Field(default=[])
    """Every storage the library sits on, local disks included."""
    decode: DecodeView | None = None
    """The decoder's rates, or null where it could not be run."""


class CardLevelView(Wire):
    """Previews built on the GPU at one width, with the command previews use."""

    at_once: int
    seconds: float
    finished: int
    per_second: float
    responsive: bool
    busy: bool = False
    card_megabytes: int | None = None


class CardView(Wire):
    encoder: str
    decodes_on_card: bool
    levels: list[CardLevelView] = Field(default=[])
    failed: str | None = None
    best_at_once: int | None = None


def card_view(curve: CardCurve | None) -> CardView | None:
    if curve is None:
        return None
    best = curve.best
    return CardView(
        encoder=curve.encoder,
        decodes_on_card=curve.decodes_on_card,
        failed=curve.failed,
        best_at_once=None if best is None else best.at_once,
        levels=[
            CardLevelView(
                at_once=one.at_once,
                seconds=round(one.seconds, 2),
                finished=one.finished,
                per_second=round(one.throughput, 3),
                responsive=one.responsive,
                busy=one.busy,
                card_megabytes=sizes.megabytes(one.card_memory_bytes),
            )
            for one in curve.levels
        ],
    )


class ModelLevelView(Wire):
    at_once: int
    files_per_second: float
    """0 where no reading counted. With `failed`, the width was timed before its files failed."""
    failed: int = 0
    """How many of the width's files failed in the run that ruled it out, so it is never the best."""
    busy: bool = False
    megabytes: int | None = None
    card_megabytes: int | None = None


class ModelView(Wire):
    name: str
    device: str
    levels: list[ModelLevelView] = Field(default=[])
    failed: str | None = None
    best_at_once: int | None = None
    seconds_per_file: float | None = None
    """One worker's seconds for one file at the chosen width: the price before any history."""
    megabytes: int | None = None
    card_megabytes: int | None = None


def model_views(curves: tuple[ModelCurve, ...]) -> list[ModelView]:
    views = []
    for curve in curves:
        best, each = curve.best, curve.seconds_per_file
        views.append(
            ModelView(
                name=curve.name,
                device=curve.device,
                failed=curve.failed,
                best_at_once=None if best is None else best.at_once,
                seconds_per_file=None if each is None else round(each, 2),
                megabytes=sizes.megabytes(curve.memory_bytes),
                card_megabytes=sizes.megabytes(curve.card_memory_bytes),
                levels=[
                    ModelLevelView(
                        at_once=one.at_once,
                        files_per_second=round(one.files_per_second, 3),
                        failed=one.failed,
                        busy=one.busy,
                        megabytes=sizes.megabytes(one.memory_bytes),
                        card_megabytes=sizes.megabytes(one.card_memory_bytes),
                    )
                    for one in curve.levels
                ],
            )
        )
    return views


class RecommendationView(Wire):
    """One setting, and what the measurement says it should be, which Automatic uses by itself."""

    key: str
    label: str
    current: int
    """What is stored now: a number a person set, or 0 on Automatic."""
    suggested: int
    reason: str
    differs: bool
    """A person set another number, which stays until they choose Automatic."""
    sure: bool = True
    """False where the run got this number only in part, so Automatic doesn't use it."""


class SelfTestView(Wire):
    running: bool
    measurement: MeasurementView | None = None
    """The result on screen: the last run that ended, never the one going."""
    progress: MeasurementView | None = None
    """How far the run going has measured; None while it waits for the work it paused."""
    recommendations: list[RecommendationView] = Field(default=[])
    finished: bool
    rounds: int = 0
    """How many rounds this device's ladder can reach, at most, the step back included: the "up to"."""
    step: str | None = None
    """The stage the run going is in: encoding, decoder, storage, previews, models or together."""
    seconds_left: int | None = None
    """The run going's time left by this device's last full run, or the most it can still take
    where `whole_timed` is false; null while that is unknown."""
    job_id: str | None = None
    """The benchmark job waiting or running, which Cancel stops; None when none is."""
    whole_seconds: int = 0
    """How long a full run took on this device last, or the run's limit where it never ran."""
    whole_timed: bool = False
    """Whether that comes from this device's last full run; false, it's the limit, an "up to"."""
    measured: bool = False
    """Whether this machine has rates on file at all, from this run or from any earlier one.

    Not the same as `finished`, which is about this process's run: stored rates come back with
    `finished` false and `measured` true. The pane needs the difference, because until something
    has been measured every file is read by seeking.
    """
    share_reads_now: int = 0
    """How many files Sift reads at the same time from each network share, RIGHT NOW.

    The effective number, not the stored one: zero means each share reads as measured, and the rule
    that resolves it lives on this side (`resolve_share_reads`) so the screen cannot disagree with
    the reads that run. Sent even when no share was measured, because the sentence it feeds is about
    the setting.
    """
    notes: list[str] = Field(default=[])
    """What the last run could not measure, or paused while it measured, in sentences to show."""
    warnings: list[str] = Field(default=[])
    """Those of `notes` that say a reading may be wrong because other programs were busy, which
    stay in view where the rest are folded."""
    card: CardView | None = None
    models: list[ModelView] = Field(default=[])
    held_while_measuring: int = 0
    full_while_measuring: int = 0
    """The loop's and the threads' stalls since Sift started that the benchmark caused."""
    stands_from: int | None = None
    """When `measurement` was measured (epoch seconds), where the last run got too few usable
    readings to replace it."""
    whole_to_come: bool = False
    whole_due: bool = False
    """The kept result is short of a full run, and whether Sift still runs one by itself."""


class GpuCard(Wire):
    """One graphics adapter. Every field independently absent: an older driver reports less."""

    name: str | None = None
    vram_bytes: int | None = None
    can_compute: bool = False
    """Whether Sift can run its models on it, with GPU support downloaded or not: an NVIDIA card,
    or on a machine without one an AMD card that isn't built into the processor."""


class HardwareView(Wire):
    """The machine, as the startup probe found it.

    Admin-only because it names the processor and the graphics card, which `/health` does not.
    """

    cpu_count: int
    cpu_model: str | None
    total_ram_bytes: int | None
    installed_ram_bytes: int | None = None
    """What the machine HAS, where `total_ram_bytes` is what the operating system can address. The
    difference is what the firmware and the hardware reserve, which can be gigabytes, so
    the addressable figure alone reads as Sift being unable to count."""
    worker_concurrency: int
    gpu_name: str | None
    """The card that would do the work: the first one. Kept beside `gpu_cards` because most of the
    screen asks about that one, and reading `[0]` in four places is four places to get it wrong."""
    gpu_driver: str | None
    gpu_vram_bytes: int | None = None
    """Its memory. The figure that decides what will FIT: a model too big for the card fails at the
    point of loading rather than running slowly."""
    gpu_cards: list[GpuCard] = Field(default=[])
    """Every card the driver reports. More than one is ordinary on a machine built for this, and
    naming only the first is a description of somebody's computer that is quietly wrong."""
    cuda: bool
    rocm: bool
    transcode_encoders: list[str]
    warnings: list[str]


class AcceleratorView(Wire):
    """Whether the graphics card can be used, and what it would take.

    ONE SHAPE FOR FOUR STATES, because the screen has to tell them apart and they are easy to
    confuse: no card in the machine at all; a card and no runtime; a runtime downloading; a runtime
    installed. The fourth splits again into working and not, and that last distinction is the one
    that cannot be guessed: a runtime lists every provider it was compiled with, whether or not
    the hardware behind it can be reached.
    """

    card: str | None
    """What the card is called, or null when the machine has none. From the startup probe."""
    installed: bool
    already_capable: bool
    """The runtime this Sift can already import drives a card without any of this: somebody who
    installed it themselves, at a version they chose. Then there is nothing to offer, and offering
    anyway would spend a gigabyte replacing something that works."""
    device_checking: bool = False
    """The runtime has not said yet whether it drives the card, so `already_capable` is no answer
    and nothing is offered: ask again."""
    supported: bool
    """Whether this machine could use it at all: an NVIDIA card, or an AMD card that isn't
    built into the processor."""
    download_bytes: int
    """How much would be fetched. Shown BEFORE anybody agrees to it: 1.3 GB is not a thing to
    start on somebody's connection and mention afterwards."""
    peak_bytes: int = 0
    """How much room the install needs at its widest: the wheels and what comes out of them, both
    on the disk together. The download is refused without it, and the screen says this figure."""
    version: str
    """Which set is pinned, so a screen can say what it would install."""
    job_id: str | None
    """The download in flight, when there is one, so the screen can follow it."""


class ModelPieceView(Wire):
    """One feature's part of the press that downloads every model."""

    key: str
    """The feature's settings section, for a link to it."""
    feature: str
    purpose: str
    """What it is for, in a line."""
    download_bytes: int
    """What the press still downloads for it: a file already here is left out, as in the total."""
    installed: bool
    """Every file of the press is on this device."""
    note: str
    """What a person has to know before pressing, such as a licence that limits use; or empty."""
    runs_on: str
    """What the feature's device setting settles on here: `CPU`, or `GPU: <the card's name>`.
    Where the GPU support is not here yet, that is the CPU, which is the truth until it is."""


class GpuPieceView(Wire):
    """The GPU support the press would take, where a card needs it."""

    card: str
    download_bytes: int
    available: bool
    """False where this version of Sift cannot fetch it yet; the press then leaves it out."""


class ModelsOfferView(Wire):
    """The press that downloads every model, as Browse suggests it and Settings keeps it."""

    suggested: bool
    """Whether Browse shows the suggestion: not put off, and no model on this device yet."""
    pieces: list[ModelPieceView]
    gpu: GpuPieceView | None
    device_checking: bool = False
    """Whether a card here needs GPU support is still being checked, so `gpu` is no answer yet and
    a press is refused: ask again."""
    missing_bytes: int
    """What a press would still download, the GPU support included where it is available."""
    job_id: str | None
    """The newest press, running or ended, so a screen can follow it or say how it ended."""
    running: bool
    fell_back: list[str]
    """A sentence for each feature whose GPU stopped working, so it runs on the CPU now."""


class AcceleratorTestView(Wire):
    """What happened when the card was actually asked to run a model."""

    works: bool
    problem: str | None


class RestartView(Wire):
    """That a restart has been arranged. Not that it has happened. See the route."""

    restarting: bool


class RunReportView(Wire):
    """One run as the block of plain text a person copies and passes on."""

    text: str
    hidden_left_out: bool = Field(
        description="Whether Hidden is locked and the text leaves out what the reader may have "
        "hidden, for the screen to say: the text is passed on, so it does not."
    )


class BenchmarkChangeView(Wire):
    """One setting the automatic benchmark set: its key, its name on the screen, and both values.
    0 is automatic, as everywhere on the Performance screen."""

    key: str
    label: str
    before: int
    after: int


class FirstBenchmarkView(Wire):
    """The benchmark Sift runs by itself, as the toasts read it.

    `state` is `none` until one was queued in this process; `job_id` is what a window compares, so
    one run is said once; `said` is Activity's note for the same moment. `measured` lets a window
    stop asking: it's true once nothing more is run by itself."""

    state: str
    job_id: str | None = None
    said: str | None = None
    changes: list[BenchmarkChangeView] = Field(default=[])
    measured: bool
    held: str | None = None
    """While the run waits or runs, the sentence for the folder whose files it holds back: what the
    wall says in place of its files, and what the toast of whoever added the folder says."""
