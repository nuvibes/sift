# SPDX-License-Identifier: AGPL-3.0-or-later
"""Three endpoints: start the self-test, read what it found, and describe the machine.

Admin-only. It works the machine hard for minutes and it decides what instance-wide settings on
Automatic use; neither is a guest's business, and hiding the panel in the client is a
courtesy rather than the control.

Starting is separate from reading because the test takes far longer than a request should: a start
queues the benchmark job, which has the queue to itself. The last run is kept per hardware profile
(`rates`), so a changed machine is offered nothing stale.

Nothing here writes a setting. A setting on Automatic uses what was measured the moment a run
finishes; one a person set stays, and going back to Automatic is the ordinary settings route's.
"""

from __future__ import annotations

import asyncio
import dataclasses
import math
import shutil
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from sift.kernel import lanes, lifecycle
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobState
from sift.kernel.jobs.ledger import report_text
from sift.kernel.jobs.run_files import told_of_run
from sift.kernel.log import get_logger
from sift.kernel.machine_acts import record_act
from sift.kernel.ml import accel, dml
from sift.kernel.ml.child import STILL_CHECKING
from sift.kernel.ml.offers import offers
from sift.kernel.wiring import (
    ACCESS,
    DATABASE,
    HARDWARE,
    LEDGER,
    QUEUE,
    SETTINGS,
    SETTINGS_HUB,
    part_of,
)
from sift.slices import performance
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.performance import choosing, models_offer, selftest, selftest_time
from sift.slices.performance.benchmark import BENCHMARK, FIRST_BENCHMARK, HELD, storage_id
from sift.slices.performance.jobs import ACCEL_INSTALL
from sift.slices.performance.measure_encoder import CardCurve
from sift.slices.performance.measure_models import ModelCurve
from sift.slices.performance.models import (
    AcceleratorTestView,
    AcceleratorView,
    BenchmarkChangeView,
    DecodeView,
    FirstBenchmarkView,
    GpuCard,
    GpuPieceView,
    HardwareView,
    LevelView,
    MeasurementView,
    ModelPieceView,
    ModelsOfferView,
    RecommendationView,
    RestartView,
    RunReportView,
    SelfTestView,
    StorageCurveView,
    StorageLevelView,
    card_view,
    model_views,
)
from sift.slices.performance.runner import SELF_TEST_RUNNER, SelfTestRunner, current_settings
from sift.slices.performance.settings import SUGGEST_MODELS_KEY

log = get_logger(__name__)

router = APIRouter(tags=["performance"])


#: Each storage the library sits on now, by its key, with the library folders on it.
_On = dict[str, selftest.StorageToMeasure]


def _storage_view(curve: selftest.StorageCurve, folders: _On) -> StorageCurveView:
    ceiling, small = curve.ceiling, curve.small
    on = folders.get(curve.storage)
    reads = lanes.installed()
    lane = (reads.readings() if reads is not None else {}).get(curve.storage, {})
    achieved = lane.get("achieved_mb_per_second")
    nbytes = lane.get("bytes_read")
    return StorageCurveView(
        ceiling_mb_per_second=None if ceiling is None else round(ceiling, 1),
        small_files_per_second=None if small is None else round(small.files_per_second, 1),
        small_mb_per_second=None if small is None else round(small.megabytes_per_second, 1),
        listed_per_second=None
        if curve.listed_per_second is None
        else round(curve.listed_per_second),
        achieved_mb_per_second=achieved if isinstance(achieved, float) else None,
        achieved_percent=round(100 * achieved / ceiling)
        if isinstance(achieved, float) and ceiling
        else None,
        read_megabytes=round(nbytes / 1_000_000, 1) if isinstance(nbytes, int) and nbytes else None,
        storage=storage_id(curve.storage),
        label=curve.name,
        folders="" if on is None else on.label,
        folder_count=0 if on is None else len(on.roots),
        remote=curve.remote,
        failed=curve.failed,
        best_at_once=curve.best.at_once if curve.best is not None else None,
        reads_at_once=curve.limit,
        levels=[
            StorageLevelView(
                at_once=level.at_once,
                seconds=round(level.seconds, 2),
                megabytes=round(level.bytes_read / 1_000_000, 1),
                megabytes_per_second=round(level.megabytes_per_second, 1),
            )
            for level in curve.levels
        ],
    )


def _view(
    state: selftest.SelfTest,
    *,
    current: dict[str, int],
    rounds: int,
    measured: bool,
    waiting: bool = False,
    notes: list[str] | None = None,
    card: CardCurve | None = None,
    models: tuple[ModelCurve, ...] = (),
    caused: tuple[int, int] = (0, 0),
    progress: selftest.Measurement | None = None,
    folders: _On | None = None,
    whole: tuple[bool, bool] = (False, False),
    timing: tuple[str | None, float | None, tuple[float, bool]] = (None, None, (0.0, False)),
    job_id: str | None = None,
    unmeasured: tuple[selftest.StorageCurve, ...] = (),
    stood: int | None = None,
    unsure: frozenset[str] = frozenset(),
) -> SelfTestView:
    """The run, built field by field so a field reaches the wire only when added here. `current`
    is read now, so a setting put back on Automatic is no longer offered; `waiting` is a queued run.
    `unmeasured` are the storages with no number yet, each with why, in place of their curves."""
    measurement = state.measurement
    if measurement is not None and unmeasured:
        named = {one.storage for one in unmeasured}
        kept = tuple(one for one in measurement.storages if one.storage not in named)
        measurement = dataclasses.replace(measurement, storages=(*kept, *unmeasured))
    said = [*(notes or ()), *(measurement.not_measured() if measurement is not None else ())]
    step, left, (whole_seconds, whole_timed) = timing
    return SelfTestView(
        running=state.running or waiting,
        step=step,
        seconds_left=None if left is None else math.ceil(left),
        job_id=job_id if state.running or waiting else None,
        whole_seconds=round(whole_seconds),
        whole_timed=whole_timed,
        progress=None if progress is None else _measurement_view(progress, folders or {}),
        held_while_measuring=caused[0],
        full_while_measuring=caused[1],
        stands_from=stood,
        whole_to_come=whole[0],
        whole_due=whole[1],
        notes=said,
        warnings=[one for one in said if choosing.DISTURBED in one],
        finished=state.finished_at is not None,
        measured=measured,
        rounds=rounds,
        share_reads_now=performance.resolve_share_reads(
            current.get(performance.SHARE_READS_KEY, 0)
        ),
        measurement=None if measurement is None else _measurement_view(measurement, folders or {}),
        recommendations=[
            RecommendationView(
                key=one.key,
                label=one.label,
                current=one.current,
                suggested=one.suggested,
                reason=one.reason,
                differs=one.differs,
                sure=one.key not in unsure,
            )
            for each in state.recommendations
            for one in (dataclasses.replace(each, current=current.get(each.key, each.current)),)
        ],
        card=card_view(card),
        models=model_views(models),
    )


def _measurement_view(measurement: selftest.Measurement, folders: _On) -> MeasurementView:
    return MeasurementView(
        cores=measurement.cores,
        failed=measurement.failed,
        levels=[
            LevelView(
                at_once=level.at_once,
                seconds=round(level.seconds, 2),
                finished=level.finished,
                per_second=round(level.throughput, 3),
                responsive=level.responsive,
            )
            for level in measurement.levels
        ],
        storages=[_storage_view(curve, folders) for curve in measurement.storages],
        decode=None
        if measurement.decode is None
        else DecodeView(
            frames_per_second=round(measurement.decode.frames_per_second, 1),
            seek_seconds=round(measurement.decode.seek_seconds, 4),
        ),
    )


async def _current_settings(request: Request) -> dict[str, int]:
    """What the settings say now. See `runner.current_settings` for why the hub and not a resolver."""
    return await current_settings(part_of(request, SETTINGS_HUB))


def _rounds(request: Request) -> int:
    """How many rounds a run on THIS machine can reach. See `planned_rounds`."""
    return selftest_time.planned_rounds(part_of(request, HARDWARE).cpu_count)


async def _read(request: Request) -> SelfTestView:
    """The run as the screen reads it, a queued run counted as going."""
    runner = part_of(request, SELF_TEST_RUNNER)
    newest = await part_of(request, QUEUE).newest_of(BENCHMARK, limit=3)
    live = [job for job in newest if job.state in (JobState.QUEUED, JobState.RUNNING)]
    left, whole = await runner.estimated_left(), await runner.whole_length()
    on = {one.storage: one for one in await runner.storages()}
    return _view(
        runner.state,
        current=await _current_settings(request),
        rounds=_rounds(request),
        timing=(runner.step(), left, whole),
        job_id=live[0].id if live else None,
        measured=await runner.measured(),
        waiting=bool(live),
        notes=runner.notes,
        card=runner.card,
        models=runner.models,
        caused=runner.caused,
        progress=runner.progress,
        folders=on,
        whole=(await runner.whole_to_come(), await runner.whole_due()),
        unmeasured=_unmeasured(runner, on),
        stood=runner.stood,
        unsure=runner.unsure,
    )


def _unmeasured(runner: SelfTestRunner, on: _On) -> tuple[selftest.StorageCurve, ...]:
    """Each storage the library sits on with no number yet, as a curve that says why."""
    return tuple(
        selftest.StorageCurve(
            one.storage, one.label, one.remote, failed=runner.unmeasured[one.storage]
        )
        for one in on.values()
        if one.storage in runner.unmeasured
    )


@router.post(
    "/performance/self-test", response_model=SelfTestView, status_code=status.HTTP_202_ACCEPTED
)
async def start(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
    _csrf: Annotated[None, Depends(csrf_protect)],
) -> SelfTestView:
    """Queue a run. Answers straight away; the result is read back below.

    A second request while one is coming is not an error and queues nothing: two runs together
    would measure each other.
    """
    await part_of(request, SELF_TEST_RUNNER).ask(admin.id)
    return await _read(request)


@router.get("/performance/self-test", response_model=SelfTestView)
async def result(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> SelfTestView:
    """What the last run found, or the one kept after a restart, and the run going if one is."""
    await part_of(request, SELF_TEST_RUNNER).recall()
    return await _read(request)


@router.get("/performance/benchmark", response_model=FirstBenchmarkView)
async def first_benchmark(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> FirstBenchmarkView:
    """The benchmark Sift runs by itself when the first library folder is added, if one was.

    What every admin window's toasts read on the jobs bell (`benchmark.FirstBenchmark`): one
    in-memory read and the one point read `measured` costs, so following the bell is cheap.
    """
    run = part_of(request, FIRST_BENCHMARK).run
    runner = part_of(request, SELF_TEST_RUNNER)
    # Not measured while the full run is still to come, so a window keeps asking for it.
    measured = await runner.measured() and not await runner.whole_to_come()
    if run is None:
        return FirstBenchmarkView(state="none", measured=measured)
    return FirstBenchmarkView(
        state=run.state,
        job_id=run.job_id,
        said=run.said,
        changes=[
            BenchmarkChangeView(key=one.key, label=one.label, before=one.before, after=one.after)
            for one in run.changes
        ],
        measured=measured,
        held=HELD if run.going and run.holds else None,
    )


@router.get("/performance/runs/{run_id}/report", response_model=RunReportView)
async def run_report(
    request: Request,
    run_id: str,
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RunReportView:
    """One run as the plain text a person copies and passes on, made here so every screen's copy
    says the same words. While the reader's Hidden is locked it counts what the run's History line
    does, and nothing the whole count can be worked out from."""
    run = await part_of(request, LEDGER).get(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "there's no run with that id")
    told = await told_of_run(part_of(request, DATABASE), part_of(request, ACCESS), viewer, run_id)
    return RunReportView(text=report_text(run, told), hidden_left_out=told is not None)


@router.get("/performance/hardware", response_model=HardwareView)
async def hardware(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> HardwareView:
    """What this machine turned out to be, as the startup probe found it.

    Its own route rather than a wider `/health`: `/health` answers anyone who can reach the port,
    and the processor and graphics card identify a machine. This route is admin-only.
    """
    report = part_of(request, HARDWARE)
    return HardwareView(
        cpu_count=report.cpu_count,
        cpu_model=report.cpu_model,
        total_ram_bytes=report.total_ram_bytes,
        worker_concurrency=report.worker_concurrency,
        gpu_name=report.gpu_name,
        gpu_driver=report.gpu_driver,
        gpu_vram_bytes=report.gpu_vram_bytes,
        gpu_cards=[
            GpuCard(name=one.name, vram_bytes=one.vram_bytes, can_compute=one.can_compute)
            for one in report.gpu_cards
        ],
        installed_ram_bytes=report.installed_ram_bytes,
        cuda=report.cuda,
        rocm=report.rocm,
        transcode_encoders=list(report.transcode_encoders),
        warnings=list(report.warnings),
    )


# --- the graphics card ---------------------------------------------------------------------------


def _capable(settings: Settings, hardware: HardwareReport) -> tuple[bool, bool]:
    """Whether the runtime here already drives the NVIDIA card, and whether that is still being
    checked. Asked only where there is a card and no GPU support Sift fetched; never a wait."""
    if not hardware.cuda or accel.installed(settings):
        return False, False
    known = accel.capable_known()
    return known is True, known is None


def _refused_while_checking() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, f"{STILL_CHECKING} Try again in a moment.")


def _accelerator(request: Request, job_id: str | None = None) -> AcceleratorView:
    report = part_of(request, HARDWARE)
    settings = part_of(request, SETTINGS)
    if not report.cuda and report.dml_device is not None:
        # An AMD card of its own: the DirectML build, a far smaller download.
        return AcceleratorView(
            card=report.dml_card,
            installed=dml.installed(settings),
            already_capable=False,
            supported=dml.pinned() or dml.installed(settings),
            download_bytes=dml.ABOUT_BYTES,
            peak_bytes=dml.PEAK_BYTES,
            version=dml.PIN,
            job_id=job_id,
        )
    capable, checking = _capable(settings, report)
    return AcceleratorView(
        card=report.gpu_name,
        installed=accel.installed(settings),
        already_capable=capable,
        device_checking=checking,
        supported=report.cuda,
        download_bytes=accel.TOTAL_BYTES,
        peak_bytes=accel.PEAK_BYTES,
        version=accel.PIN,
        job_id=job_id,
    )


@router.get("/performance/accelerator", response_model=AcceleratorView)
async def read_accelerator(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> AcceleratorView:
    """Whether the card can be used, and what it would take to make it usable.

    Answers on every machine, including one with no card at all. A screen that could not ask would
    have to infer it from the two device settings being refused, which is how somebody ends up
    believing their card is broken.
    """
    return _accelerator(request)


@router.post("/performance/accelerator", dependencies=[Depends(csrf_protect)])
async def install_accelerator(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
) -> AcceleratorView:
    """Start fetching the card's runtime. Hands back the job doing it.

    Refused where the machine has no card Sift can drive: downloading a gigabyte of libraries for
    hardware that is not there is the one outcome nobody would want, and it is the outcome a button
    that always worked would eventually produce.
    """
    report = part_of(request, HARDWARE)
    if not report.cuda and report.dml_device is not None:
        return await _install_dml(request, admin)
    if not report.cuda:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Sift can't see a GPU it can use on the computer running Sift, so GPU support would "
            "change nothing. GPU support needs an NVIDIA or AMD GPU that isn't built "
            "into the CPU, with a working driver.",
        )
    settings = part_of(request, SETTINGS)
    if accel.installed(settings):
        return _accelerator(request)
    capable, checking = _capable(settings, report)
    if checking:
        raise _refused_while_checking()
    if capable:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The computer running Sift already has its own GPU support, so there's nothing to "
            "download. Sift won't replace GPU support you installed yourself.",
        )
    # The room it needs, checked before a byte comes down. The wheels and what they unpack to
    # are both on the disk while the last one is unpacked; a download that fills the disk three
    # quarters of the way through is the worst of the outcomes, and the cheapest to prevent.
    free = (await asyncio.to_thread(shutil.disk_usage, settings.data_dir)).free
    if free < accel.PEAK_BYTES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Installing GPU support needs about {accel.PEAK_BYTES / 1_000_000_000:.1f} GB free "
            f"on the drive Sift keeps its data on, and there's {free / 1_000_000_000:.1f} GB. "
            "Free some room and try again.",
        )
    queue = part_of(request, QUEUE)
    job_id = await queue.enqueue(ACCEL_INSTALL, {}, requested_by=admin.id)
    log.info("performance.accel.requested", job_id=job_id)
    return _accelerator(request, job_id=job_id)


async def _install_dml(request: Request, admin: Viewer) -> AcceleratorView:
    """The AMD card's support: refused while this version has no checked digest for it."""
    settings = part_of(request, SETTINGS)
    if dml.installed(settings):
        return _accelerator(request)
    if not dml.pinned():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This version of Sift doesn't have GPU support for your GPU yet, so nothing was "
            "downloaded. Faces, Smart Search and Watermarks run on the CPU.",
        )
    job_id = await part_of(request, QUEUE).enqueue(
        ACCEL_INSTALL, {"kind": "amd"}, requested_by=admin.id
    )
    log.info("performance.accel.requested", job_id=job_id, kind="amd")
    return _accelerator(request, job_id=job_id)


@router.post("/performance/accelerator/test", dependencies=[Depends(csrf_protect)])
async def test_accelerator(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> AcceleratorTestView:
    """Load a model onto the card and run it, in a process of its own.

    Not "are the providers listed": that question has a reassuring answer on a machine where every
    call would fail. This one really runs something. The separate process is because a CUDA context
    that fails once is dead for the whole process afterwards, silently, so the question cannot
    safely be asked in the process that serves requests.
    """
    report = part_of(request, HARDWARE)
    settings = part_of(request, SETTINGS)
    if not report.cuda and report.dml_device is not None:
        problem = await dml.works(settings, report.dml_device)
    else:
        problem = await accel.works(settings)
    return AcceleratorTestView(works=problem is None, problem=problem)


@router.delete("/performance/accelerator", dependencies=[Depends(csrf_protect)])
async def remove_accelerator(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> AcceleratorView:
    """Delete it. Over a gigabyte somebody may want back is a gigabyte they can see and remove."""
    settings = part_of(request, SETTINGS)
    await asyncio.to_thread(accel.remove, settings)
    await asyncio.to_thread(dml.remove, settings)
    return _accelerator(request)


# --- every model in one press -----------------------------------------------------------------


async def _models_offer(request: Request) -> ModelsOfferView:
    settings = part_of(request, SETTINGS)
    report = part_of(request, HARDWARE)
    hub = part_of(request, SETTINGS_HUB)
    queue = part_of(request, QUEUE)
    newest = await queue.newest_of(models_offer.MODELS_ALL, limit=1)
    running = bool(await queue.unfinished_among([one.id for one in newest]))
    capable, checking = _capable(settings, report)
    gpu = None if checking else models_offer.gpu_wanted(settings, report, capable=capable)
    from sift.kernel.ml.child import FELL_BACK

    pieces = []
    for offer in sorted(offers(), key=lambda one: one.key):
        device = str(await hub.get_app(offer.device_key))
        pieces.append(
            ModelPieceView(
                key=offer.key,
                feature=offer.feature,
                purpose=offer.purpose,
                download_bytes=models_offer.still_to_download(offer, settings),
                installed=not offer.missing(settings),
                note=offer.note,
                runs_on=models_offer.runs_on(device, settings, report, offer.feature),
            )
        )
    nothing = models_offer.nothing_installed(settings)
    return ModelsOfferView(
        suggested=bool(await hub.get_app(SUGGEST_MODELS_KEY)) and (nothing or running),
        pieces=pieces,
        gpu=None
        if gpu is None
        else GpuPieceView(card=gpu.card, download_bytes=gpu.download_bytes, available=gpu.pinned),
        device_checking=checking,
        missing_bytes=models_offer.missing_bytes(settings, gpu),
        job_id=newest[0].id if newest else None,
        running=running,
        fell_back=sorted(FELL_BACK.values()),
    )


@router.get("/performance/models", response_model=ModelsOfferView)
async def read_models_offer(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> ModelsOfferView:
    """Every model a feature can use, what each is for, what is here, and the GPU support this
    machine would take: what the one press would download, said before anybody presses."""
    return await _models_offer(request)


@router.post("/performance/models", dependencies=[Depends(csrf_protect)])
async def fetch_every_model(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
) -> ModelsOfferView:
    """Download every missing model, then the GPU support where a card needs it; each feature is
    turned on once its files are in, as this admin. A press while one runs joins it."""
    queue = part_of(request, QUEUE)
    newest = await queue.newest_of(models_offer.MODELS_ALL, limit=1)
    if not await queue.unfinished_among([one.id for one in newest]):
        settings = part_of(request, SETTINGS)
        hardware = part_of(request, HARDWARE)
        capable, checking = _capable(settings, hardware)
        if checking:
            raise _refused_while_checking()
        gpu = models_offer.gpu_wanted(settings, hardware, capable=capable)
        need = models_offer.missing_bytes(settings, gpu) + (
            accel.UNPACKED_BYTES if gpu is not None and gpu.kind == "nvidia" else 0
        )
        free = (await asyncio.to_thread(shutil.disk_usage, settings.data_dir)).free
        if free < need:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"The models need about {need / 1_000_000_000:.1f} GB free on the drive Sift "
                f"keeps its data on, and there's {free / 1_000_000_000:.1f} GB. Free some room "
                "and try again.",
            )
        job_id = await queue.enqueue(
            models_offer.MODELS_ALL, {"by": admin.id}, dedupe=True, requested_by=admin.id
        )
        log.info("performance.models.requested", job_id=job_id)
    return await _models_offer(request)


@router.post(
    "/performance/restart",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(csrf_protect)],
)
async def restart_server(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
    device: Annotated[str | None, Query(max_length=256)] = None,
) -> RestartView:
    """Stop this backend cleanly so that whatever started it starts it again.

    IT RESTARTS THE COMPUTER RUNNING THE LIBRARY, whichever one the person asking is sitting at:
    they may be in a browser on another machine, or in a second copy of Sift in client mode.

    ADMIN-ONLY, and it takes nothing but the name of the window's own computer (`device`), for the
    line History keeps of it (`machine_acts.record_act`). There is no argument to get wrong: it is
    the switch a person standing at the machine could throw by closing the window, offered to the
    person who is allowed to administer the library and to nobody else.

    Answered 202 rather than 200 and rather than nothing at all. The work has been ARRANGED, not
    done: the server finishes what it is serving first, and this very response is part of that.
    A screen that got a 200 would be entitled to think the restart had already happened.
    """
    if not lifecycle.ask_to_restart():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Sift can't restart itself here, because nothing would start it again. Close Sift "
            "and open it the way you usually do.",
        )
    log.info("performance.restart_asked")
    # Written while this request is still being served, which the restart waits for.
    await record_act(part_of(request, DATABASE), admin, "restarted", device)
    return RestartView(restarting=True)
