# SPDX-License-Identifier: AGPL-3.0-or-later
"""The semantic endpoints over HTTP, against the real application.

What spends the machine's time is admin-only (and refused with 409 while the feature is off);
what a search needs is open to anybody signed in. Status answers on every install.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.jobs.worker_pool import registered_alone
from sift.kernel.ml.child import ChildRunner
from sift.kernel.ml.runtime import Runner
from sift.main import create_app
from sift.slices.semantic import service as service_module
from sift.slices.semantic import settings as semantic_settings
from sift.slices.semantic.embed import Embedder
from sift.slices.semantic.jobs import SEMANTIC_FETCH_MODELS
from sift.slices.semantic.service import Readiness, SemanticService, SmartSearchWhy
from sift.testing.auth import establish_session
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until_here
from sift.testing.jobs import pressed_by
from sift.testing.library import seed_asset, seed_root
from sift.testing.settings import set_app_setting

pytestmark = pytest.mark.integration

PASSWORD = "A-Semantic-Test-Passw0rd!"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as running:
        yield running


@pytest.fixture
def fetch_held_open(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fetch that downloads nothing and stays open until the test ends."""
    release = threading.Event()

    async def held(self: SemanticService, **_: object) -> list[str]:
        await asyncio.to_thread(release.wait)
        return []

    monkeypatch.setattr(SemanticService, "install_models", held)
    yield
    # Before the app stops, which waits for the job.
    release.set()


def db_path(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def sign_in(client: TestClient, role: str) -> str:
    user_id, token, csrf = establish_session(
        db_path(client), role=role, username=f"semantic-{role}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def switch_on(client: TestClient) -> None:
    set_app_setting(db_path(client), semantic_settings.ENABLED_KEY, "true")


# --- who gets through the door ---------------------------------------------------------------


def test_a_guest_is_refused_every_one_of_them(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.get("/api/semantic/status").status_code == 403
    assert client.post("/api/semantic/models/fetch").status_code == 403
    assert client.delete("/api/semantic/index").status_code == 403


def test_nobody_signed_in_is_refused_every_one_of_them(client: TestClient) -> None:
    """Signed out, a read is 401 and a write is turned away first by the cross-site check."""
    assert client.get("/api/semantic/status").status_code == 401
    assert client.post("/api/semantic/models/fetch").status_code == 403


# --- what the screen reads ---------------------------------------------------------------------


def test_status_answers_on_a_fresh_install(client: TestClient) -> None:
    """Switched off, no models, nothing described, and every one of those is a different fact
    the screen has to be able to tell apart."""
    sign_in(client, "admin")

    body = client.get("/api/semantic/status").json()

    assert body["enabled"] is False
    assert body["ready"] is False
    assert body["installed"] == []
    assert body["described_files"] == 0
    # Off is a decision somebody made, not a fault to report.
    assert body["problem"] is None


def test_status_says_the_models_are_missing_once_it_is_switched_on(client: TestClient) -> None:
    sign_in(client, "admin")
    switch_on(client)

    body = client.get("/api/semantic/status").json()

    assert body["enabled"] is True
    assert body["ready"] is False
    assert "You need to download the models first. Use Settings > Smart Search." in body["problem"]
    assert body["why"] == "no_models"


def test_status_counts_the_files_not_read_yet_once_it_can_describe(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seed_root(
        db_path(client),
        "01HX00000000000000000000R1",
        folder_id="01HX00000000000000000000F1",
        path=tmp_path / "library",
    )
    seed_asset(
        db_path(client),
        "01HX00000000000000000000A1",
        root_id="01HX00000000000000000000R1",
        folder_id="01HX00000000000000000000F1",
        root_path=tmp_path / "library",
        cache_dir=tmp_path / "cache",
    )
    sign_in(client, "admin")
    assert client.get("/api/semantic/status").json()["unread_files"] == 0

    async def can_run(self: SemanticService) -> Readiness:
        return Readiness(supported=True, enabled=True, ready=True, family="stub", device="cpu")

    async def none(self: SemanticService, *_: object) -> int:
        return 0

    monkeypatch.setattr(SemanticService, "readiness", can_run)
    monkeypatch.setattr(SemanticService, "described_count", none)
    monkeypatch.setattr(SemanticService, "waiting_count", none)

    assert client.get("/api/semantic/status").json()["unread_files"] == 1


def test_status_reads_its_settings_once_and_an_admins_count_off_the_library(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pane's settings come from one read, and an admin's waiting files from the library's
    kept count rather than a walk of what they may see."""
    import asyncio
    from collections import Counter
    from contextlib import contextmanager
    from typing import Any

    from sift.kernel import db as db_module
    from sift.kernel.content import ContentStore

    sign_in(client, "admin")
    switch_on(client)
    client.get("/api/semantic/status")
    # Each statement with the task that ran it: the first status queued the models' fetch, whose
    # own settings reads run on the pool's task and are not the request's.
    ran: list[tuple[asyncio.Task[Any] | None, str]] = []
    judged = db_module._judged

    def on_task() -> asyncio.Task[Any] | None:
        try:
            return asyncio.current_task()
        except RuntimeError:
            return None

    @contextmanager
    def counted(stage: str, statement: Any, *rest: Any, **options: Any) -> Iterator[Any]:
        ran.append((on_task(), db_module.statement_name(statement)))
        with judged(stage, statement, *rest, **options) as timing:
            yield timing

    monkeypatch.setattr(db_module, "_judged", counted)
    asked: list[str] = []
    serving: list[asyncio.Task[Any] | None] = []
    kept = ContentStore.count_lacking_visible_kept
    visible = ContentStore.count_lacking_visible

    async def spied(self: ContentStore, *args: Any, **options: Any) -> Any:
        asked.append("kept")
        serving.append(on_task())
        return await kept(self, *args, **options)

    async def walked(self: ContentStore, *args: Any, **options: Any) -> Any:
        asked.append("walked")
        return await visible(self, *args, **options)

    monkeypatch.setattr(ContentStore, "count_lacking_visible_kept", spied)
    monkeypatch.setattr(ContentStore, "count_lacking_visible", walked)

    assert client.get("/api/semantic/status").status_code == 200
    heard: Counter[str] = Counter(name for task, name in ran if task is serving[0])
    assert heard["settings.app_value"] == 0, sorted(heard.items())
    assert sum(n for name, n in heard.items() if name.startswith("select:app_settings")) == 1
    assert asked == ["kept"]


def test_status_says_no_figure_while_the_library_is_counted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the kept counts are built the poll says so, rather than walking every file."""
    from sift.kernel.content import ContentStore

    async def building(self: ContentStore, *_: object) -> None:
        return None

    monkeypatch.setattr(ContentStore, "count_lacking_visible_kept", building)
    sign_in(client, "admin")
    switch_on(client)

    body = client.get("/api/semantic/status").json()
    assert (body["counted"], body["waiting_files"]) == (False, 0)


def test_status_names_which_models_and_device_are_chosen(client: TestClient) -> None:
    sign_in(client, "admin")

    body = client.get("/api/semantic/status").json()

    assert body["family"] == "standard"
    assert body["device"] == "auto"


# --- what it refuses to start ------------------------------------------------------------------


def test_the_models_are_not_fetched_while_the_feature_is_off(client: TestClient) -> None:
    """The one network call the switch exists to prevent."""
    sign_in(client, "admin")

    answer = client.post("/api/semantic/models/fetch")

    assert answer.status_code == 409


def test_fetching_the_models_queues_a_job_once_it_is_on(
    client: TestClient, fetch_held_open: None
) -> None:
    sign_in(client, "admin")
    switch_on(client)

    answer = client.post("/api/semantic/models/fetch")

    assert answer.status_code == 200
    assert answer.json()["job_id"]
    # A second press joins it: two downloads would append to one partial file.
    again = client.post("/api/semantic/models/fetch", params={"again": "true"})
    assert again.json()["job_id"] == answer.json()["job_id"]
    database = client.app.state.database.path  # type: ignore[attr-defined]
    assert [who is not None for who in pressed_by(database, SEMANTIC_FETCH_MODELS)] == [True]
    assert SEMANTIC_FETCH_MODELS in registered_alone()


# --- removing the index --------------------------------------------------------------------------


def test_the_index_can_be_removed_even_with_the_feature_off(client: TestClient) -> None:
    """Clearing up what an earlier decision left behind is exactly what somebody does after
    switching it off, so this one does not refuse."""
    sign_in(client, "admin")

    answer = client.delete("/api/semantic/index")

    assert answer.status_code == 200
    assert answer.json()["removed_frames"] == 0
    # Queued: on a large library removing it is minutes of writes, never one request's.
    assert answer.json()["job_id"]


# --- what looks like this, and who may ask ---------------------------------------------------


def test_anybody_signed_in_may_ask_what_looks_like_a_file(client: TestClient) -> None:
    """The one route here that is not admin-only. It is a way of browsing rather than a control
    over the install, and refusing a guest would make the feature admin-only in effect."""
    sign_in(client, "guest")

    answer = client.get("/api/assets/01HX0000000000000000000099/similar")

    assert answer.status_code == 200


def test_a_file_nothing_knows_about_answers_nothing_rather_than_refusing(
    client: TestClient,
) -> None:
    """The same answer a file they may not see gives. A refusal that differs from an empty answer
    is a way to ask whether a file exists."""
    sign_in(client, "admin")

    body = client.get("/api/assets/01HX0000000000000000000099/similar").json()

    assert body["items"] == []


def test_the_answer_says_which_of_the_two_ways_found_it(client: TestClient) -> None:
    """They are not interchangeable, and a screen that drew them identically would have somebody
    comparing "nearly the same picture" against "a model thinks these resemble each other"."""
    sign_in(client, "admin")

    body = client.get("/api/assets/01HX0000000000000000000099/similar").json()

    assert body["tier"] in {"looks", "matches"}


def test_anybody_signed_in_is_told_what_is_in_the_way(client: TestClient) -> None:
    sign_in(client, "guest")

    answer = client.get("/api/semantic/available")

    assert answer.status_code == 200
    assert answer.json() == {"available": False, "why": "off"}

    switch_on(client)
    # Exactly these two: the sentence with this machine's hardware in it is an admin's.
    assert client.get("/api/semantic/available").json() == {
        "available": False,
        "why": "no_models",
    }


def test_every_reason_crosses_as_its_own_word(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    why: SmartSearchWhy | None = None

    async def answered(_self: SemanticService) -> Readiness:
        return Readiness(
            supported=True,
            enabled=True,
            ready=why is None,
            family="stub",
            device="cpu",
            problem="An NVIDIA GPU stopped answering.",
            why=why,
        )

    monkeypatch.setattr(SemanticService, "readiness", answered)
    sign_in(client, "guest")

    assert client.get("/api/semantic/available").json() == {"available": True, "why": None}
    for why in SmartSearchWhy:
        assert client.get("/api/semantic/available").json() == {
            "available": False,
            "why": why.value,
        }


def test_asking_why_starts_no_model(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def loads(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a model was loaded to answer")

    monkeypatch.setattr(Runner, "load", loads)
    monkeypatch.setattr(ChildRunner, "load", loads)
    sign_in(client, "guest")
    switch_on(client)
    monkeypatch.setattr(Embedder, "installed", lambda _self: True)
    monkeypatch.setattr(
        service_module, "devices_known", lambda *_a, **_k: ("CPUExecutionProvider",)
    )

    assert client.get("/api/semantic/available").json() == {"available": True, "why": None}


def test_nobody_signed_in_is_not_told_whether_it_can(client: TestClient) -> None:
    assert client.get("/api/semantic/available").status_code == 401


def test_asking_for_the_word_model_answers_while_it_is_still_loading(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Anybody who may search by look may ask; the answer comes before the load ends."""
    import asyncio
    import threading

    held = threading.Event()
    started = threading.Event()
    finished = threading.Event()

    class Held:
        async def load_words(self) -> None:
            started.set()
            await asyncio.to_thread(held.wait, HELD_SECONDS)
            finished.set()

    embedder = Held()

    async def can_run(self: SemanticService) -> Readiness:
        return Readiness(supported=True, enabled=True, ready=True, family="stub", device="cpu")

    async def the_stub() -> Held:
        return embedder

    monkeypatch.setattr(SemanticService, "readiness", can_run)
    client.app.state.semantic.embedder = the_stub  # type: ignore[attr-defined]
    sign_in(client, "guest")
    try:
        answer = client.post("/api/semantic/prepare")
        assert answer.status_code == 204
        assert not finished.is_set()
        assert started.wait(EVENTUALLY_SECONDS)
    finally:
        held.set()


def test_nobody_signed_in_may_ask_for_the_word_model(client: TestClient) -> None:
    assert client.post("/api/semantic/prepare").status_code == 403


def test_anybody_signed_in_may_ask_how_much_has_been_described(client: TestClient) -> None:
    """Anybody signed in may ask how much is described; an unready install answers two zeroes."""
    sign_in(client, "guest")

    answer = client.get("/api/semantic/coverage")

    assert answer.status_code == 200
    assert answer.json() == {"described": 0, "library": 0}


def test_an_install_that_can_run_the_feature_is_told_the_scoped_counts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ready install answers the service's scoped counts."""

    async def can_run(self: SemanticService) -> Readiness:
        return Readiness(supported=True, enabled=True, ready=True, family="stub", device="cpu")

    monkeypatch.setattr(SemanticService, "readiness", can_run)
    sign_in(client, "guest")

    answer = client.get("/api/semantic/coverage")

    assert answer.status_code == 200
    assert answer.json() == {"described": 0, "library": 0}


def test_nobody_signed_in_is_not_told_how_much_has_been_described(client: TestClient) -> None:
    """Scoped counts, and the scope starts with being signed in at all."""
    assert client.get("/api/semantic/coverage").status_code == 401


def test_lookalikes_come_back_resolved_against_whoever_asked(client: TestClient) -> None:
    """The candidates are found without any notion of who is asking (it is arithmetic over
    numbers), so the answer goes back through the ordinary read. That is what narrows it to what
    this user may actually see, in the one statement every other screen uses."""
    import asyncio

    from sift.kernel.db import Database
    from sift.slices.semantic.similar import Similar, Tier

    sign_in(client, "admin")
    first, second = "01HX0000000000000000000101", "01HX0000000000000000000102"
    root_id = "01HX0000000000000000000100"

    async def seed() -> None:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            await database.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) "
                "VALUES (?, 'Videos', '/library/videos', 1700000000)",
                (root_id,),
            )
            for index, asset_id in enumerate((first, second)):
                await database.execute(
                    "INSERT INTO assets (id, identity, media_type, size_bytes, added_at) "
                    "VALUES (?, ?, 'video', 1, ?)",
                    (asset_id, f"digest-{asset_id}", 1700000000 + index),
                )
                await database.execute(
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                    "filename, first_seen_at, last_seen_at) "
                    "VALUES (?, ?, ?, NULL, ?, ?, 1700000000, 1700000000)",
                    (f"loc-{asset_id}", asset_id, root_id, f"{asset_id}.mp4", f"{asset_id}.mp4"),
                )
        finally:
            await database.close()

    asyncio.run(seed())

    async def pretend(asset_id: str, *, limit: int = 200, asker: object = None) -> Similar:
        return Similar(tier=Tier.LOOKS, neighbours=((second, 0.2),))

    client.app.state.semantic.similar_to = pretend  # type: ignore[attr-defined]

    body = client.get(f"/api/assets/{first}/similar").json()

    assert body["tier"] == "looks"
    assert [item["id"] for item in body["items"]] == [second]
    assert body["items"][0]["media_type"] == "video"
    assert body["items"][0]["unreachable"] is False


def test_a_file_the_asker_may_not_see_answers_exactly_as_an_invented_id_does(
    client: TestClient, tmp_path: Path
) -> None:
    """A file the asker may not see answers exactly as an invented id: the subject is resolved
    before the lookalikes. The stand-in answers per subject and the neighbour is shared, so the two
    replies would really differ without the guard."""
    from sift.slices.semantic.similar import Similar, Tier
    from sift.testing.library import seed_asset, seed_root, share_folder

    # Asset ids differ before their last character: `seed_asset` derives the location id from it.
    withheld_id, neighbour_id = "01HX0000000000000000000201", "01HX0000000000000000000212"
    private_root, private_folder = "01HX0000000000000000000200", "01HX0000000000000000000203"
    shared_root, shared_folder = "01HX0000000000000000000204", "01HX0000000000000000000205"
    invented_id = "01HX0000000000000000000299"

    settings = get_settings()
    # Separate directories, because a root's path is unique: two roots sharing one is a state the
    # application cannot produce.
    private_path = tmp_path / "library" / "private"
    shared_path = tmp_path / "library" / "shared"
    for directory in (private_path, shared_path):
        directory.mkdir(parents=True, exist_ok=True)

    guest_id = sign_in(client, "guest")

    # One file nobody shared, and one the guest may see. The similarity runs from the first to the
    # second, which is precisely the direction the guard has to stop.
    seed_root(
        db_path(client), private_root, folder_id=private_folder, path=private_path, name="Priv"
    )
    seed_root(
        db_path(client), shared_root, folder_id=shared_folder, path=shared_path, name="Shared"
    )
    seed_asset(
        db_path(client),
        withheld_id,
        root_id=private_root,
        folder_id=private_folder,
        root_path=private_path,
        cache_dir=settings.cache_dir,
        filename="withheld.mp4",
    )
    seed_asset(
        db_path(client),
        neighbour_id,
        root_id=shared_root,
        folder_id=shared_folder,
        root_path=shared_path,
        cache_dir=settings.cache_dir,
        filename="neighbour.mp4",
    )
    share_folder(db_path(client), shared_folder, guest_id, grant_id="01HX0000000000000000000206")

    async def pretend(asset_id: str, *, limit: int = 200, asker: object = None) -> Similar:
        """The service's own shape: neighbours for a file it has described, nothing for anything
        else. An id that names no file has no fingerprint to compare, which is the cheap tier."""
        if asset_id == withheld_id:
            return Similar(tier=Tier.LOOKS, neighbours=((neighbour_id, 0.2),))
        return Similar(tier=Tier.MATCHES, neighbours=())

    client.app.state.semantic.similar_to = pretend  # type: ignore[attr-defined]

    # The guest really can reach the neighbour, so an unguarded reply would carry its id.
    assert client.get(f"/api/assets/{neighbour_id}/similar").status_code == 200

    invented = client.get(f"/api/assets/{invented_id}/similar")
    withheld = client.get(f"/api/assets/{withheld_id}/similar")

    assert withheld.status_code == invented.status_code == 200
    assert withheld.json() == invented.json()
    assert withheld.json() == {"tier": "matches", "items": []}


# --- moving a library to the new models ------------------------------------------------------


def on_compact(client: TestClient) -> None:
    """A library made when `compact` was chosen: it reads that set until the switch."""
    from sift.testing.library import write_rows

    write_rows(
        db_path(client), [("UPDATE semantic_set SET reading = 'compact', beside = NULL", ())]
    )
    _read_the_set_again(client)


def _read_the_set_again(client: TestClient) -> None:
    """After a write to `semantic_set` from here: the running service reads it once and keeps it,
    as only its own switch changes it, and any task of its own may have been the one to read it."""
    from sift.kernel.wiring import part_of_app
    from sift.slices.semantic.service import SERVICE

    part_of_app(client.app, SERVICE)._library_set = None  # type: ignore[arg-type]


def test_a_guest_may_not_move_the_library_to_the_new_models(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.post("/api/semantic/switch").status_code == 403
    assert client.post("/api/semantic/switch/now").status_code == 403
    assert client.delete("/api/semantic/switch").status_code == 403


def test_a_library_on_the_new_models_has_nothing_to_switch(client: TestClient) -> None:
    sign_in(client, "admin")
    switch_on(client)

    assert client.get("/api/semantic/status").json()["switch"] is None
    refused = client.post("/api/semantic/switch")
    assert refused.status_code == 409
    assert refused.json()["detail"] == ("This library already uses the new models.")
    assert client.post("/api/semantic/switch/now").status_code == 409
    assert client.delete("/api/semantic/switch").status_code == 409


def test_a_library_on_compact_is_offered_the_switch_and_it_begins_only_on_a_press(
    client: TestClient,
) -> None:
    from sift.slices.semantic.jobs import SEMANTIC_CLEAR, SEMANTIC_SWITCH

    sign_in(client, "admin")
    switch_on(client)
    on_compact(client)

    offered = client.get("/api/semantic/status").json()["switch"]
    assert offered["reading"] == "compact" and offered["target"] == "standard"
    assert offered["under_way"] is False
    assert (offered["found_first_now"], offered["found_first_after"]) == (83.6, 91.4)
    assert offered["download_bytes"] > 0
    assert offered["running_jobs"] == 0
    assert "same_top_ten" not in offered

    begun = client.post("/api/semantic/switch")
    assert begun.status_code == 200
    again = client.post("/api/semantic/switch")
    assert again.json()["job_id"] == begun.json()["job_id"]
    going = client.get("/api/semantic/status").json()["switch"]
    assert going["under_way"] is True and going["running_jobs"] > 0
    assert SEMANTIC_SWITCH in registered_alone() and SEMANTIC_CLEAR in registered_alone()

    stopped = client.delete("/api/semantic/switch")
    assert stopped.status_code == 200
    assert client.get("/api/semantic/status").json()["switch"]["under_way"] is False

    client.post("/api/semantic/switch")
    switched = client.post("/api/semantic/switch/now")
    assert switched.status_code == 200
    # No going back: a library on the new models has nothing beside to stop.
    assert client.delete("/api/semantic/switch").status_code == 409


def test_stopping_the_switch_hands_back_the_files_only_the_new_set_described(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.semantic.jobs import SEMANTIC_DESCRIBE
    from sift.slices.semantic.service import SemanticService

    async def alone(_self: SemanticService) -> list[str]:
        return ["only-the-new-set"]

    sign_in(client, "admin")
    switch_on(client)
    on_compact(client)
    client.post("/api/semantic/switch")
    monkeypatch.setattr(SemanticService, "described_beside_alone", alone)

    assert client.delete("/api/semantic/switch").status_code == 200

    asked = client.get("/api/jobs", params={"type": SEMANTIC_DESCRIBE, "fold": "false"}).json()
    assert len(asked["jobs"]) == 1


def test_every_press_of_the_switch_says_its_files_are_to_be_counted_anew(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.jobs import WorkAhead
    from sift.slices.semantic.jobs import SEMANTIC_DESCRIBE_BESIDE

    sign_in(client, "admin")
    switch_on(client)
    on_compact(client)
    told: list[tuple[str, ...]] = []
    monkeypatch.setattr(WorkAhead, "moved_by_hand", lambda _self, *kinds: told.append(kinds))

    for press in (client.post, client.delete, client.post):
        assert press("/api/semantic/switch").status_code == 200
    assert client.post("/api/semantic/switch/now").status_code == 200

    assert [one for one in told if one] == [(SEMANTIC_DESCRIBE_BESIDE,)] * 4


def switch_figures(client: TestClient) -> dict[str, object]:
    figures = client.get("/api/semantic/status").json()["switch"]
    assert isinstance(figures, dict)
    return figures


def _held_back(
    client: TestClient, tmp_path: Path, *names: str, transient: int | None = 1
) -> list[str]:
    """A switch-over whose tasks are done, and these files described by the old models only:
    tried with the new ones, or given up on (0), or never tried (None)."""
    from sift.slices.semantic import weights
    from sift.testing.library import write_rows

    root = tmp_path / "library"
    folder = {"root_id": "01HX00000000000000000000R1", "folder_id": "01HX00000000000000000000F1"}
    seed_root(db_path(client), folder["root_id"], folder_id=folder["folder_id"], path=root)
    ids = [f"01HX0000000000000000000{index}A1" for index in range(1, len(names) + 1)]
    for asset_id, name in zip(ids, names, strict=True):
        seed_asset(
            db_path(client),
            asset_id,
            **folder,
            root_path=root,
            cache_dir=tmp_path / "cache",
            filename=name,
        )
    on_compact(client)
    compact = weights.revision_of(weights.COMPACT)
    write_rows(
        db_path(client),
        [
            ("UPDATE semantic_set SET beside = ?", (weights.STANDARD,)),
            ("UPDATE assets SET probed_at = 1", ()),
        ]
        + [
            (
                "INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at)"
                " VALUES (?, ?, 1, 1)",
                (asset_id, compact),
            )
            for asset_id in ids
        ]
        + [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'meaning', 'no_copy', 'Away.', ?, 1)",
                (asset_id, transient),
            )
            for asset_id in ids
            if transient is not None
        ],
    )
    _read_the_set_again(client)
    return ids


def test_files_never_tried_are_counted_apart_from_the_ones_that_were(
    client: TestClient, tmp_path: Path
) -> None:
    """Nothing is queued for them and nothing failed: no file is said to have been tried."""
    sign_in(client, "admin")
    switch_on(client)
    _held_back(client, tmp_path, "a.mp4", "b.mp4", transient=None)

    figures = switch_figures(client)
    assert (figures["untried"], figures["held_back"], figures["held_back_file"]) == (2, 0, None)
    assert (figures["gone"], figures["unreadable"], figures["held_back_unseen"]) == (0, 0, False)
    assert client.get("/api/semantic/switch/held-back").json() == {"total": 0, "files": []}


def test_files_the_switch_does_not_wait_for_are_counted_by_why(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.testing.library import write_rows

    sign_in(client, "admin")
    switch_on(client)
    ids = _held_back(client, tmp_path, "a.mp4", "b.mp4", "c.mp4", transient=0)
    # Off the disk too: a read of the folder by the running app brings back a file it finds there.
    (tmp_path / "library" / "a.mp4").unlink()
    write_rows(
        db_path(client),
        [("UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (ids[0],))],
    )

    figures = switch_figures(client)
    assert (figures["gone"], figures["unreadable"]) == (1, 2)
    assert (figures["untried"], figures["held_back"], figures["held_back_unseen"]) == (0, 0, False)


def test_a_switch_over_says_the_same_two_numbers_here_and_on_its_row(
    client: TestClient, tmp_path: Path
) -> None:
    """A file in the reader's Hidden is described like any other, and one whose copies are gone is
    not waited for: each stood in one screen's figures and not in the other's."""
    from sift.slices.media_jobs.tests.support import counted_page
    from sift.slices.semantic import weights
    from sift.testing.auth import hide_for_caller
    from sift.testing.library import write_rows

    sign_in(client, "admin")
    switch_on(client)
    ids = _held_back(client, tmp_path, "a.mp4", "b.mp4", "c.mp4", "d.mp4", transient=None)
    (tmp_path / "library" / "a.mp4").unlink()
    described = (
        "INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at)"
        " VALUES (?, ?, 1, unixepoch() + 60)"
    )
    standard = weights.revision_of(weights.STANDARD)
    write_rows(
        db_path(client),
        [
            ("UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (ids[0],)),
            (described, (ids[0], standard)),
            (described, (ids[1], standard)),
        ],
    )
    hide_for_caller(client, "asset", ids[2])

    client.app.state.work_ahead._asked_at = None  # type: ignore[attr-defined]
    record = counted_page(client)["families"]["semantic"]["record"]
    figures = switch_figures(client)
    assert (figures["described"], figures["waiting"]) == (1, 2)
    assert (record["done"], record["total"]) == (1, 3)


def test_one_file_that_holds_the_switch_back_is_named(client: TestClient, tmp_path: Path) -> None:
    sign_in(client, "admin")
    switch_on(client)
    (held,) = _held_back(client, tmp_path, "a.mp4")

    figures = switch_figures(client)
    assert (figures["held_back"], figures["held_back_unseen"]) == (1, False)
    assert figures["held_back_file"] == {"id": held, "name": "a.mp4"}


def test_the_files_that_hold_the_switch_back_are_listed_a_page_at_a_time(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    switch_on(client)
    ids = _held_back(client, tmp_path, "a.mp4", "b.mp4", "c.mp4")

    figures = switch_figures(client)
    assert (figures["held_back"], figures["held_back_file"]) == (3, None)
    first = client.get("/api/semantic/switch/held-back", params={"limit": 2}).json()
    rest = client.get("/api/semantic/switch/held-back", params={"limit": 2, "offset": 2}).json()
    assert first["total"] == rest["total"] == 3
    assert [one["id"] for one in first["files"] + rest["files"]] == ids
    assert [one["name"] for one in first["files"]] == ["a.mp4", "b.mp4"]


def test_a_file_in_hidden_that_holds_the_switch_back_is_neither_counted_nor_named(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.testing.auth import hide_for_caller

    sign_in(client, "admin")
    switch_on(client)
    secret, shown = _held_back(client, tmp_path, "a.mp4", "b.mp4")
    hide_for_caller(client, "asset", secret)

    listed = client.get("/api/semantic/switch/held-back").json()
    assert listed == {"total": 1, "files": [{"id": shown, "name": "b.mp4"}]}
    assert switch_figures(client)["held_back"] == 1

    hide_for_caller(client, "asset", shown)
    figures = switch_figures(client)
    assert (figures["held_back"], figures["held_back_file"]) == (0, None)
    assert figures["held_back_unseen"] is True


def test_nothing_holds_a_library_back_that_is_not_being_moved(client: TestClient) -> None:
    sign_in(client, "admin")
    assert client.get("/api/semantic/switch/held-back").json() == {"total": 0, "files": []}


def test_a_cancel_holds_the_switch_over_until_describe_again(client: TestClient) -> None:
    """Told from the queue: no check has run, so no note says it."""
    sign_in(client, "admin")
    switch_on(client)
    on_compact(client)
    assert switch_figures(client)["on_hold"] is False
    first = client.post("/api/semantic/switch").json()["job_id"]
    assert switch_figures(client)["on_hold"] is False

    canceled = client.post("/api/jobs/cancel-work", json={"family": "semantic"})
    assert canceled.status_code == 200 and canceled.json()["stopped"] >= 1
    held = switch_figures(client)
    assert held["on_hold"] is True and held["under_way"] is True

    assert client.post("/api/semantic/switch").json()["job_id"] != first
    assert switch_figures(client)["on_hold"] is False

    def the_walk_alone() -> bool:
        return switch_figures(client)["running_jobs"] == 1

    # The check the cancel asked for may still be running beside the new walk.
    assert until_here(the_walk_alone, "the check after the cancel ended")


def test_run_now_carries_on_a_switch_over_no_task_is_queued_for(client: TestClient) -> None:
    from functools import partial

    from sift.kernel import wiring
    from sift.kernel.jobs import JobQueue
    from sift.kernel.wiring import part_of_app
    from sift.slices import semantic

    admin = sign_in(client, "admin")
    on_compact(client)
    queue: JobQueue = part_of_app(client.app, wiring.QUEUE)  # type: ignore[arg-type]
    service = part_of_app(client.app, semantic.SERVICE)  # type: ignore[arg-type]
    press = partial(semantic.carry_on, queue, service, requested_by=admin, at="now")
    assert client.portal is not None

    switch_on(client)
    assert client.portal.call(press) == [], "none under way"
    client.post("/api/semantic/switch")
    assert client.portal.call(press) == [], "walking already"
    client.post("/api/jobs/cancel-work", json={"family": "semantic"})

    (walk,) = client.portal.call(press)
    queued = client.portal.call(queue.get, walk)
    assert queued is not None and queued.type == "semantic_switch"
    assert switch_figures(client)["on_hold"] is False

    client.post("/api/jobs/cancel-work", json={"family": "semantic"})
    set_app_setting(db_path(client), semantic_settings.ENABLED_KEY, "false")
    assert client.portal.call(press) == [], "Smart Search is off"


def test_the_switch_over_is_not_begun_while_the_feature_is_off(client: TestClient) -> None:
    sign_in(client, "admin")
    on_compact(client)

    refused = client.post("/api/semantic/switch")

    assert refused.status_code == 409
    assert refused.json()["detail"] == "Smart Search is off. Turn it on in Settings > Smart Search."


def test_models_already_on_the_device_are_not_fetched_again_for_the_switch_over(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from sift.kernel.db import Database
    from sift.slices.semantic import weights

    monkeypatch.setattr(weights, "download_bytes", lambda *_: 0)
    sign_in(client, "admin")
    switch_on(client)
    on_compact(client)

    assert client.post("/api/semantic/switch").status_code == 200

    async def fetches() -> int:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            row = await database.fetch_one(
                "SELECT COUNT(*) AS n FROM jobs WHERE type = ?", (SEMANTIC_FETCH_MODELS,)
            )
        finally:
            await database.close()
        return int(row["n"]) if row is not None else -1

    assert asyncio.run(fetches()) == 0


async def test_the_switch_over_is_timed_from_the_pace_and_the_workers() -> None:
    """With files waiting and every kind priced, the time is the work spread over the workers
    the describing pool runs, or the measured pace once there is one. That is the offer's: once
    under way, its task's record times it."""
    from dataclasses import replace
    from importlib import import_module
    from types import SimpleNamespace

    from sift.kernel.access import Role, Viewer
    from sift.kernel.jobs import time_left
    from sift.slices.semantic.jobs import SEMANTIC_DESCRIBE, SEMANTIC_DESCRIBE_BESIDE
    from sift.slices.semantic.service import SwitchState

    state = SwitchState(
        reading="compact",
        target="standard",
        under_way=False,
        described=1,
        waiting=10,
        download_bytes=0,
        disk_bytes=0,
        clearing=0,
    )

    left: dict[str, object] = {"image": SimpleNamespace(files=10, lengths={})}

    class Content:
        async def count_lacking_by_kind(self, lacks: object, **_: object) -> dict[str, object]:
            return left

    class Service:
        content = Content()

        async def switch_state(self, viewer: Viewer) -> SwitchState:
            return state

        async def switch_lack(self) -> object:
            return object()

        async def library_set(self) -> object:
            return SimpleNamespace(beside=None)

    class Queue:
        async def outstanding(self, *types: str) -> int:
            return 3

    class Ledger:
        def __init__(self, rate: float | None, moved: float | None = None) -> None:
            self.rate = rate
            self.moved = moved

        def prices(self) -> dict[tuple[str, str], float]:
            return {(SEMANTIC_DESCRIBE_BESIDE, time_left.ANY_KIND): 6.0}

        def realized(self, *_: object) -> float | None:
            return self.rate

        def fitted(self, *_: object) -> SimpleNamespace | None:
            if self.moved is None:
                return None
            return SimpleNamespace(
                prices={(SEMANTIC_DESCRIBE_BESIDE, time_left.ANY_KIND): self.moved}
            )

    pool = SimpleNamespace(limits={SEMANTIC_DESCRIBE: 2})
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))
    alone = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    admin = Viewer(id="admin", role=Role.ADMIN, show_hidden=True)
    # The package exports the router itself under the module's name.
    switch = import_module("sift.slices.semantic.router")._switch

    async def timed(ledger: Ledger, asked: object) -> tuple[int | None, int | None]:
        found = await switch(Service(), Queue(), ledger, asked, admin)
        assert found is not None and found.running_jobs == 3
        return found.seconds_low, found.seconds_high

    assert await timed(Ledger(None), request) == time_left.measured(60.0, None, 2)
    assert await timed(Ledger(None), alone) == time_left.measured(60.0, None, 1)
    # A video is as many pictures as the frames read of it: eleven of one this long.
    left["video"] = SimpleNamespace(files=2, lengths={11: 2})
    assert await timed(Ledger(None), request) == time_left.measured(192.0, None, 2)
    del left["video"]
    assert await timed(Ledger(4.0), request) == time_left.measured(60.0, 4.0, 2)
    # The kinds as this run's minutes priced them, not the live price alone.
    assert await timed(Ledger(4.0, moved=15.0), request) == time_left.measured(150.0, 4.0, 2)
    # Under way, its task's record says when it ends, and nothing here says otherwise.
    state = replace(state, under_way=True, held_back=0)
    assert await timed(Ledger(4.0), request) == (None, None)


def test_the_running_service_asks_the_folders_as_a_run_by_hand_does(client: TestClient) -> None:
    from sift.kernel import wiring
    from sift.slices.semantic import SERVICE
    from sift.slices.semantic import service as semantic

    running = wiring.part_of_app(client.app, SERVICE)  # type: ignore[arg-type]

    assert running._within is not semantic._every_folder_wants_it
