# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one press that downloads every model: what it would take, the order it works in, that each
feature is turned on only once its files are in, and that nothing unchecked is ever fetched."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.hardware import Card, HardwareReport
from sift.kernel.jobs import JobCanceled
from sift.kernel.ml import accel, dml, offers
from sift.kernel.ml.offers import Offer
from sift.kernel.ml.weights import Weight, WeightStore
from sift.slices.performance import jobs, models_offer

pytestmark = pytest.mark.anyio

ADMIN = "an-admin"


@dataclass
class Context:
    payload: dict[str, Any] = field(default_factory=lambda: {"by": ADMIN})
    progress: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    canceled: bool = False

    async def set_progress(self, value: float) -> None:
        self.progress.append(value)

    async def set_note(self, value: str) -> None:
        self.notes.append(value)

    async def raise_if_canceled(self) -> None:
        if self.canceled:
            raise JobCanceled("stopped")


@dataclass
class Switches:
    """The settings, as the admin who pressed writes them; every write kept in order."""

    values: dict[str, Any] = field(default_factory=dict)
    writes: list[dict[str, Any]] = field(default_factory=list)

    async def get_app(self, key: str) -> Any:
        return self.values.get(key, False)

    async def app_is_stored(self, key: str) -> bool:
        return key in self.values

    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None:
        assert viewer.is_admin
        self.writes.append(dict(updates))
        self.values.update(updates)


class AnAdmin:
    is_admin = True


async def _admin(user_id: str) -> Any:
    return AnAdmin() if user_id == ADMIN else None


def _weight(name: str, size: int) -> Weight:
    return Weight(
        id=name, role="reader", family="f", revision="1", url=f"https://example.invalid/{name}",
        digest="", size_bytes=size, archive_member=None, licence="MIT",
    )  # fmt: skip


def _machine(**facts: Any) -> HardwareReport:
    return replace(
        HardwareReport(
            cpu_count=4, total_ram_bytes=None, worker_concurrency=3, cuda=False, rocm=False,
            transcode_encoders=(), warnings=(),
        ),
        **facts,
    )  # fmt: skip


async def _press(context: Context, **parts: Any) -> None:
    """The job as the queue runs it; `Context` is enough of a job context for it."""
    await models_offer.fetch_all(cast(Any, context), **parts)


async def _install(context: Context, **parts: Any) -> None:
    await jobs.install_accelerator(cast(Any, context), **parts)


@pytest.fixture
def three(monkeypatch: pytest.MonkeyPatch) -> list[Offer]:
    """Three features, largest declared first, so the order of the press is seen to be its own."""
    table = [
        Offer("faces", "Faces", "faces", "faces", (_weight("f", 400),), "faces.on", "faces.dev",
              chooses={"faces.model": "accurate"}, note="research only"),
        Offer("semantic", "Smart Search", "words", "semantic", (_weight("s", 300),), "s.on", "s.dev"),
        Offer("watermarks", "Watermarks", "marks", "watermarks", (_weight("w", 10),), "w.on", "w.dev"),
    ]  # fmt: skip
    monkeypatch.setattr(offers, "_OFFERS", {one.key: one for one in table})
    return table


@pytest.fixture
def fetched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A fetch that puts the file in place, as a verified download would, and says so."""
    order: list[str] = []

    async def fetch(self: WeightStore, weight: Weight, *, progress: Any = None, **_: Any) -> None:
        order.append(weight.id)
        if progress is not None:
            progress(weight.size_bytes, weight.size_bytes)
        path = self.path_of(weight)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"model")

    monkeypatch.setattr(WeightStore, "fetch", fetch)
    return order


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models_offer, "_PROGRESS_TICK", 0.005)


async def test_each_feature_is_turned_on_only_once_its_files_are_in(
    settings: Settings, three: list[Offer], fetched: list[str], quick: None
) -> None:
    switches = Switches()
    await _press(
        Context(), settings=settings, hardware=_machine(), switches=switches, viewers=_admin
    )

    # Smallest first, so the first feature is on soonest.
    assert fetched == ["w", "s", "f"]
    # Each switch is written after its own file and never before.
    assert switches.writes == [
        {"w.on": True},
        {"s.on": True},
        {"faces.model": "accurate"},
        {"faces.on": True},
    ]


async def test_a_choice_already_made_is_never_overwritten(
    settings: Settings, three: list[Offer], fetched: list[str], quick: None
) -> None:
    switches = Switches(values={"faces.model": "permissive"})
    await _press(
        Context(), settings=settings, hardware=_machine(), switches=switches, viewers=_admin
    )
    assert {"faces.model": "accurate"} not in switches.writes


async def test_a_press_after_a_failure_fetches_only_what_is_missing(
    settings: Settings, three: list[Offer], fetched: list[str], quick: None
) -> None:
    store = three[2].store(settings)
    store.path_of(three[2].weights[0]).parent.mkdir(parents=True)
    store.path_of(three[2].weights[0]).write_bytes(b"model")
    switches = Switches(values={"w.on": True})

    await _press(
        Context(), settings=settings, hardware=_machine(), switches=switches, viewers=_admin
    )

    assert fetched == ["s", "f"]
    assert {"w.on": True} not in switches.writes


async def test_a_stopped_download_turns_nothing_on(
    settings: Settings, three: list[Offer], monkeypatch: pytest.MonkeyPatch, quick: None
) -> None:
    async def stopped(self: WeightStore, weight: Weight, **_: Any) -> None:
        return None

    monkeypatch.setattr(WeightStore, "fetch", stopped)
    switches = Switches()
    await _press(
        Context(), settings=settings, hardware=_machine(), switches=switches, viewers=_admin
    )
    assert switches.writes == []


async def test_nobody_but_an_admin_can_have_pressed_it(
    settings: Settings, three: list[Offer], fetched: list[str]
) -> None:
    switches = Switches()
    await _press(
        Context(payload={"by": "a-guest"}),
        settings=settings,
        hardware=_machine(),
        switches=switches,
        viewers=_admin,
    )
    assert fetched == [] and switches.writes == []


async def test_a_cancel_stops_the_press_and_keeps_what_arrived(
    settings: Settings, three: list[Offer], monkeypatch: pytest.MonkeyPatch, quick: None
) -> None:
    context = Context()

    async def slow(self: WeightStore, weight: Weight, *, progress: Any = None, **_: Any) -> None:
        context.canceled = True
        await asyncio.sleep(0.05)

    monkeypatch.setattr(WeightStore, "fetch", slow)
    with pytest.raises(JobCanceled):
        await _press(
            context, settings=settings, hardware=_machine(), switches=Switches(), viewers=_admin
        )


def test_a_built_in_chip_or_no_card_wants_no_gpu_support(settings: Settings) -> None:
    assert models_offer.gpu_wanted(settings, _machine()) is None


def test_an_nvidia_card_wants_its_runtime_unless_one_already_drives_it(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    card = _machine(cuda=True, gpu_cards=(Card(name="NVIDIA Test Card", can_compute=True),))
    monkeypatch.setattr(accel, "already_capable", lambda: False)
    wanted = models_offer.gpu_wanted(settings, card)
    assert wanted is not None and (wanted.kind, wanted.card, wanted.pinned) == (
        "nvidia",
        "NVIDIA Test Card",
        True,
    )
    monkeypatch.setattr(accel, "already_capable", lambda: True)
    assert models_offer.gpu_wanted(settings, card) is None


def test_an_amd_card_wants_its_runtime_said_unavailable_until_it_is_pinned(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, three: list[Offer]
) -> None:
    card = _machine(dml_device=1, dml_card="AMD test card")
    monkeypatch.setattr(dml, "pinned", lambda: False)
    wanted = models_offer.gpu_wanted(settings, card)
    assert wanted is not None and (wanted.kind, wanted.pinned) == ("amd", False)
    # Left out of what a press would download.
    assert models_offer.missing_bytes(settings, wanted) == 710


async def test_an_unpinned_amd_runtime_is_left_out_and_said(
    settings: Settings, three: list[Offer], fetched: list[str], quick: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setattr(dml, "pinned", lambda: False)

    async def never(*_a: Any, **_k: Any) -> bool:
        raise AssertionError("fetched something unchecked")

    monkeypatch.setattr(dml, "install", never)
    context = Context()
    await _press(
        context,
        settings=settings,
        hardware=_machine(dml_device=1, dml_card="AMD test card"),
        switches=Switches(),
        viewers=_admin,
    )
    assert models_offer.GPU_NOT_YET in context.notes


async def test_the_gpu_support_comes_last_and_is_proved(
    settings: Settings, three: list[Offer], fetched: list[str], quick: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    order: list[str] = []

    async def install(_s: Settings, *, progress: Any = None) -> bool:
        order.append("gpu after " + ",".join(fetched))
        return True

    async def refuses(_s: Settings, _device: Any = None) -> str:
        return "The card would not run a model."

    monkeypatch.setattr(dml, "pinned", lambda: True)
    monkeypatch.setattr(dml, "install", install)
    monkeypatch.setattr(dml, "works", refuses)
    context = Context()
    await _press(
        context,
        settings=settings,
        hardware=_machine(dml_device=1, dml_card="AMD test card"),
        switches=Switches(),
        viewers=_admin,
    )
    assert order == ["gpu after w,s,f"]
    assert any("run on the CPU" in one for one in context.notes)


def test_the_offer_counts_what_is_here_and_what_comes_down(
    settings: Settings, three: list[Offer], tmp_path: Path
) -> None:
    assert models_offer.nothing_installed(settings)
    assert models_offer.missing_bytes(settings, None) == 710
    store = three[0].store(settings)
    store.directory().mkdir(parents=True)
    (store.directory() / "permissive.detector.onnx").write_bytes(b"m")
    # Any model at all of a feature means this is not the install the suggestion is for.
    assert not models_offer.nothing_installed(settings)
    assert three[0].download_bytes == 400


def test_what_a_feature_runs_on_is_said_without_starting_a_process(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.ml import child

    monkeypatch.setattr(child, "DEVICES", child.DeviceQuestion(lambda _s: ()))
    monkeypatch.setattr(child, "FELL_BACK", {})
    card = _machine(cuda=True, gpu_cards=(Card(name="NVIDIA Test Card", can_compute=True),))
    assert models_offer.runs_on("auto", settings, card, "Faces") == "CPU"
    monkeypatch.setattr(accel, "installed", lambda _s: True)
    on_card = models_offer.runs_on("auto", settings, card, "Faces")
    assert on_card.startswith("GPU: NVIDIA Test Card"), "with how many it reads together"
    monkeypatch.setattr(dml, "installed", lambda _s: True)
    assert "DmlExecutionProvider" in models_offer.available_now(settings)
    child.FELL_BACK["Faces"] = "it stopped"
    assert models_offer.runs_on("auto", settings, card, "Faces") == "CPU"
    child.DEVICES._answer = ("CPUExecutionProvider",)
    assert models_offer.available_now(settings) == ("CPUExecutionProvider",)


async def test_beside_a_card_the_screen_says_how_many_pictures_it_reads_together(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, temp_db: Any
) -> None:
    from sift.kernel.ml import child, tuned

    await temp_db.initialize_schema()
    tuned.forget()
    monkeypatch.setattr(child, "DEVICES", child.DeviceQuestion(lambda _s: ()))
    monkeypatch.setattr(child, "FELL_BACK", {})
    monkeypatch.setattr(accel, "installed", lambda _s: True)
    pictures = replace(_weight("p", 1), role="picture reader", digest="d")
    words = replace(_weight("t", 1), role="word reader", digest="e")
    table = [
        Offer("semantic", "Smart Search", "words", "semantic", (pictures, words), "s.on", "s.dev")
    ]
    monkeypatch.setattr(offers, "_OFFERS", {one.key: one for one in table})
    card = _machine(cuda=True, gpu_cards=(Card(name="NVIDIA Test Card", can_compute=True),))
    try:
        said = models_offer.runs_on("auto", settings, card, "Smart Search")
        assert said == "GPU: NVIDIA Test Card, 8 pictures together"

        await tuned.keep(temp_db, pictures, "nvidia", card, tuned.Tuned(rows=16))
        said = models_offer.runs_on("nvidia", settings, card, "Smart Search")
        assert said == "GPU: NVIDIA Test Card, 16 pictures together"
        await tuned.keep(temp_db, pictures, "nvidia", card, tuned.Tuned(rows=1))
        said = models_offer.runs_on("auto", settings, card, "Smart Search")
        assert said == "GPU: NVIDIA Test Card, one picture at a time"

        # Measured quicker on the processor for these models: Automatic says so.
        both = (pictures, words)
        await tuned.keep_automatic(temp_db, both, "nvidia", card, "cpu")
        assert models_offer.runs_on("auto", settings, card, "Smart Search") == "CPU"
        said = models_offer.runs_on("nvidia", settings, card, "Smart Search")
        assert said == "GPU: NVIDIA Test Card, one picture at a time", "chosen by hand"
        assert models_offer.runs_on("cpu", settings, card, "Smart Search") == "CPU"
    finally:
        tuned.forget()


def test_the_press_is_registered_only_where_it_is_wired(settings: Settings) -> None:
    from sift.kernel.jobs.registry import registered_handlers

    jobs.register_handlers(
        settings=settings, hardware=_machine(), switches=Switches(), viewers=_admin
    )
    assert models_offer.MODELS_ALL in registered_handlers()


# --- the routes ----------------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi.testclient import TestClient

    from sift.kernel.config import get_settings
    from sift.main import create_app

    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(create_app()) as booted:
        report = cast(Any, booted.app).state.hardware
        # No card, so reading the offer never starts a model process to ask about one.
        object.__setattr__(report, "cuda", False)
        object.__setattr__(report, "dml_device", None)
        yield booted
    get_settings.cache_clear()


def _as(client: Any, role: str) -> Any:
    from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
    from sift.slices.auth.crypto import derive_csrf_token
    from sift.testing.auth import establish_session

    _, token, _ = establish_session(
        client.app.state.database.path,
        role=role,
        username=f"models-{role}",
        password="Models-Test-Passw0rd!",
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers.update({CSRF_HEADER_NAME: derive_csrf_token(token)})
    return client


@pytest.mark.integration
def test_a_new_install_is_suggested_all_three_with_sizes_and_the_licence(client: Any) -> None:
    body = _as(client, "admin").get("/api/performance/models").json()

    assert body["suggested"] is True
    assert [one["key"] for one in body["pieces"]] == ["faces", "semantic", "watermarks"]
    faces = body["pieces"][0]
    assert round(faces["download_bytes"] / 1_000_000) == 416
    assert (
        "The license for the Accurate models only allows non-commercial research. "
        "You can choose Permissive, which allows any use, in Settings > Faces."
    ) in faces["note"]
    assert all(one["runs_on"] == "CPU" and not one["installed"] for one in body["pieces"])
    assert body["gpu"] is None and body["job_id"] is None


@pytest.mark.integration
def test_a_guest_is_never_told_of_it(client: Any) -> None:
    assert _as(client, "guest").get("/api/performance/models").status_code == 403
    assert _as(client, "guest").post("/api/performance/models").status_code == 403


@pytest.mark.integration
def test_put_off_it_is_suggested_no_more(client: Any) -> None:
    admin = _as(client, "admin")
    assert admin.put(
        "/api/settings", json={"values": {"performance.suggest_models": False}}
    ).is_success
    assert admin.get("/api/performance/models").json()["suggested"] is False


@pytest.fixture
def fetch_held_open(client: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fetch that downloads nothing and stays open until the test ends."""
    release = threading.Event()

    async def held(_context: object, **_: object) -> None:
        await asyncio.to_thread(release.wait)

    monkeypatch.setattr(models_offer, "fetch_all", held)
    yield
    # Before the app stops, which waits for the job.
    release.set()


@pytest.mark.integration
def test_a_press_queues_one_job_and_a_second_press_joins_it(
    client: Any, fetch_held_open: None
) -> None:
    admin = _as(client, "admin")
    first = admin.post("/api/performance/models").json()
    second = admin.post("/api/performance/models").json()
    assert first["job_id"] is not None
    assert second["job_id"] == first["job_id"]
    from sift.testing.auth import signed_in_id

    job = client.portal.call(client.app.state.queue.get, first["job_id"])
    assert job.requested_by == signed_in_id(admin), "the task is the press of whoever pressed it"


@pytest.mark.integration
def test_a_drive_without_room_is_refused_before_anything_comes_down(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil
    from types import SimpleNamespace

    monkeypatch.setattr(shutil, "disk_usage", lambda _p: SimpleNamespace(free=1_000))
    answer = _as(client, "admin").post("/api/performance/models")
    assert answer.status_code == 409
    assert "GB of free space on the drive with Sift's data, which has" in answer.json()["detail"]


@pytest.mark.integration
def test_an_amd_card_is_offered_its_own_small_runtime_and_refused_while_unchecked(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    object.__setattr__(client.app.state.hardware, "dml_device", 1)
    object.__setattr__(client.app.state.hardware, "dml_card", "AMD test card")
    admin = _as(client, "admin")

    monkeypatch.setattr(dml, "pinned", lambda: False)
    read = admin.get("/api/performance/accelerator").json()
    assert (read["card"], read["version"], read["supported"]) == (
        "AMD test card",
        dml.PIN,
        False,
    )
    refused = admin.post("/api/performance/accelerator")
    assert (
        refused.status_code == 409
        and (
            "This version of Sift doesn't support your GPU yet. Faces, Smart Search "
            "and Watermarks use the CPU."
        )
        in refused.json()["detail"]
    )
    offer = admin.get("/api/performance/models").json()
    assert offer["gpu"] == {
        "card": "AMD test card",
        "download_bytes": dml.ABOUT_BYTES,
        "available": False,
    }

    async def stopped(_s: Settings, *, progress: Any = None) -> bool:
        return False

    # The press queues a job, which would download the runtime.
    monkeypatch.setattr(dml, "install", stopped)
    monkeypatch.setattr(dml, "pinned", lambda: True)
    started = admin.post("/api/performance/accelerator").json()
    assert started["job_id"] is not None

    async def proved(_s: Settings, device: Any) -> None:
        assert device == 1

    monkeypatch.setattr(dml, "works", proved)
    assert admin.post("/api/performance/accelerator/test").json() == {
        "works": True,
        "problem": None,
    }
    monkeypatch.setattr(dml, "installed", lambda _s: True)
    assert admin.post("/api/performance/accelerator").json()["installed"] is True


async def test_the_amd_runtime_job_fetches_the_directml_build_and_proves_it(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    took: list[str] = []

    async def install(_s: Settings, *, progress: Any = None) -> bool:
        took.append("dml")
        return True

    async def proved(_s: Settings, device: Any) -> None:
        took.append(f"proved on {device}")

    monkeypatch.setattr(dml, "install", install)
    monkeypatch.setattr(dml, "works", proved)
    await _install(
        Context(payload={"kind": "amd"}),
        settings=settings,
        hardware=_machine(dml_device=3, dml_card="AMD"),
    )
    assert took == ["dml", "proved on 3"]


async def test_a_gpu_support_download_that_stops_proves_nothing_and_one_that_works_says_nothing(
    settings: Settings, three: list[Offer], fetched: list[str], quick: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    proved: list[str] = []

    async def stopped(_s: Settings, *, progress: Any = None) -> bool:
        return False

    async def works(_s: Settings) -> None:
        proved.append("asked")

    monkeypatch.setattr(accel, "already_capable", lambda: False)
    monkeypatch.setattr(accel, "install", stopped)
    monkeypatch.setattr(accel, "works", works)
    card = _machine(cuda=True, gpu_cards=(Card(name="NVIDIA Test Card", can_compute=True),))
    context = Context()
    await _press(context, settings=settings, hardware=card, switches=Switches(), viewers=_admin)
    assert proved == []

    async def finished(_s: Settings, *, progress: Any = None) -> bool:
        return True

    monkeypatch.setattr(accel, "install", finished)
    await _press(context, settings=settings, hardware=card, switches=Switches(), viewers=_admin)
    assert proved == ["asked"]
    assert not any("run on the CPU" in one for one in context.notes)


def test_without_its_wiring_the_press_is_not_registered(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.jobs import registry

    monkeypatch.setattr(registry, "_HANDLERS", {}, raising=False)
    jobs.register_handlers(settings=settings)
    assert models_offer.MODELS_ALL not in registry.registered_handlers()


def test_each_line_and_the_total_count_only_what_is_still_to_download(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A feature with one of its files already here: its line leaves that file out, as the total
    does, so the lines add up to the total."""
    faces = Offer(
        "faces", "Faces", "faces", "faces", (_weight("f", 400), _weight("g", 4)), "f.on", "f.dev"
    )
    marks = Offer("watermarks", "Watermarks", "marks", "marks", (_weight("w", 10),), "w.on", "w.d")
    monkeypatch.setattr(offers, "_OFFERS", {one.key: one for one in (faces, marks)})
    monkeypatch.setattr(WeightStore, "installed", lambda _self, weight: weight.id == "g")
    lines = [models_offer.still_to_download(one, settings) for one in (faces, marks)]
    assert lines == [400, 10] and faces.download_bytes == 404
    assert sum(lines) == models_offer.missing_bytes(settings, None)


@dataclass
class _Queue:
    asked: list[tuple[str, dict[str, Any], str | None]] = field(default_factory=list)

    async def enqueue(
        self, job_type: str, payload: dict[str, Any], *, requested_by: str | None, **_: Any
    ) -> str:
        self.asked.append((job_type, payload, requested_by))
        return "tuning-1"


@dataclass
class _WithQueue(Context):
    queue: _Queue = field(default_factory=_Queue)


class _NamedAdmin:
    is_admin = True
    id = ADMIN


async def _named_admin(user_id: str) -> Any:
    return _NamedAdmin() if user_id == ADMIN else None


@pytest.mark.parametrize("card", [True, False])
async def test_models_fetched_beside_a_ready_card_ask_for_their_own_tuning_run(
    settings: Settings,
    three: list[Offer],
    fetched: list[str],
    quick: None,
    monkeypatch: pytest.MonkeyPatch,
    card: bool,
) -> None:
    from sift.slices.performance import benchmark

    monkeypatch.setattr(accel, "installed", lambda _s: True)
    context = _WithQueue()
    await _press(
        context,
        settings=settings,
        hardware=_machine(cuda=card),
        switches=Switches(),
        viewers=_named_admin,
    )
    tuning = [
        (benchmark.BENCHMARK, {benchmark.TUNE: ["Watermarks", "Smart Search", "Faces"]}, ADMIN)
    ]
    assert context.queue.asked == (tuning if card else [])


def test_a_feature_with_no_model_read_together_says_only_its_card(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.ml import child

    monkeypatch.setattr(child, "DEVICES", child.DeviceQuestion(lambda _s: ()))
    monkeypatch.setattr(child, "FELL_BACK", {})
    monkeypatch.setattr(accel, "installed", lambda _s: True)
    marks = Offer("watermarks", "Watermarks", "marks", "marks", (_weight("w", 10),), "w.on", "w.d")
    monkeypatch.setattr(offers, "_OFFERS", {marks.key: marks})
    card = _machine(cuda=True, gpu_cards=(Card(name="NVIDIA Test Card", can_compute=True),))
    assert models_offer.runs_on("nvidia", settings, card, "Watermarks") == "GPU: NVIDIA Test Card"
