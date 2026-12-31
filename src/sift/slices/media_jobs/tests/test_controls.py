# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pause, resume and cancel for a pass, a sub-task or the whole queue, and what Run now presses."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.slices.media_jobs.tests.test_api import app, client, seed, sign_in

pytestmark = [pytest.mark.integration]

__all__ = ["app", "client"]


def _named(name: str) -> dict[str, str | None]:
    """The one task a press took, where it is about no file."""
    return {"name": name, "subject": None, "subject_kind": None, "subject_id": None}


def test_every_run_now_on_a_pass_presses_a_task_and_a_part_it_has(client: TestClient) -> None:
    """Run now on a pass presses the tasks `FAMILY_RUNS` names: each id a task Tasks lists, each
    part one of that task's, and every pass has one."""
    from sift.kernel.jobs.families import LONG_PASSES
    from sift.slices.media_jobs.router_controls import FAMILY_RUNS

    sign_in(client, "admin")
    tasks = {one["id"]: one for one in client.get("/api/tasks").json()["tasks"]}
    assert set(FAMILY_RUNS) == set(LONG_PASSES)
    for presses in FAMILY_RUNS.values():
        for _type, task, part in presses:
            assert task in tasks, task
            if part is not None:
                assert part in [one["key"] for one in tasks[task]["parts"]], (task, part)
    page = client.get("/api/jobs").json()
    assert page["families"]["generate"]["runs"] == [{"task": "generate", "parts": None}]


def test_a_pass_a_sub_task_or_the_whole_queue_pauses_and_resumes(client: TestClient) -> None:
    seed(client, "01HX00000000000000000000C1", state="blocked", job_type="face_scan")
    seed(client, "01HX00000000000000000000C2", state="queued", job_type="identify")
    sign_in(client, "admin")

    held = client.post("/api/jobs/pause", json={"family": "identify"}).json()
    assert held["paused"] is False and "face_scan" in held["types"]
    page = client.get("/api/jobs", params={"fold": "true", "limit": 100}).json()
    # No models are here: it says that, since Resume alone would start nothing.
    assert page["families"]["identify"]["record"]["state"] == "cannot_run"
    assert page["families"]["scan"]["record"]["held"] is None
    row = {one["id"]: one for one in page["jobs"]}["01HX00000000000000000000C2"]
    assert row["steps"]["state"] == "paused"
    flat = client.get("/api/jobs", params={"type": "identify"}).json()["jobs"]
    assert [one["state"] for one in flat if one["id"] == "01HX00000000000000000000C2"] == ["paused"]

    assert client.post("/api/jobs/resume", json={"family": "identify"}).json()["types"] == []
    assert client.post("/api/jobs/pause", json={"type": "face_scan"}).json()["types"] == [
        "face_scan"
    ]
    assert client.post("/api/jobs/pause", json={}).json()["paused"] is True
    assert client.get("/api/jobs").json()["paused"] is True
    assert client.post("/api/jobs/resume", json={}).json()["paused"] is False
    assert client.post("/api/jobs/pause", json={"type": "nothing_runs_this"}).status_code == 404

    assert client.post("/api/jobs/cancel-work", json={"type": "face_scan"}).json() == {
        "stopped": 1,
        "runs": None,
        "task": _named("Scanning for faces"),
    }
    assert client.post("/api/jobs/cancel-work", json={}).status_code == 400


async def test_a_sub_task_switched_off_with_nothing_queued_is_drawn_and_counted_in_nothing() -> (
    None
):
    from sift.kernel.jobs.switchboard import Switchboard
    from sift.slices.media_jobs.activity_wire import KindOfWork
    from sift.slices.media_jobs.router_controls import parts_off, runs, switched_off

    board = Switchboard()
    music_on = False

    async def music_starts() -> bool:
        return music_on

    async def broken() -> bool:
        raise OSError("no settings")

    board.declare_shown(music_starts, "audio_fingerprint", "fingerprint_file")
    board.declare_shown(broken, "x")
    work = {
        "audio_fingerprint": KindOfWork(done=0, outstanding=0, failed=0, total=15),
        "fingerprint_file": KindOfWork(done=1, outstanding=2, failed=0, total=9),
    }
    kinds = ["audio_fingerprint", "fingerprint_file", "x", "fingerprint_stash_box"]
    off = await switched_off(board, kinds, work)
    assert off == ["audio_fingerprint"], "pressed work of a switched-off kind still counts"
    music_on = True
    assert await switched_off(board, kinds, work) == []
    (line,) = parts_off([*off, "nothing_counted"], work)
    assert (line.on, line.total, line.product) == (False, 15, "music")
    from sift.kernel.jobs.families import Family

    assert [one.task for one in runs(Family.FINGERPRINT, off)] == ["generate"]


def test_a_pause_where_no_tasks_run_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import HTTPException

    from sift.slices.media_jobs import router_controls

    monkeypatch.setattr(router_controls, "part_or_none", lambda *_args: None)
    with pytest.raises(HTTPException) as refused:
        router_controls._running_pool(object())  # type: ignore[arg-type]
    assert refused.value.status_code == 409


async def test_music_and_duplicate_fingerprints_read_off_by_the_import_gate(
    client: TestClient,
) -> None:
    """Out of the box music fingerprints are off, and nothing refuses their claim-only follow-on."""
    from sift.kernel import wiring

    board = wiring.part_of_app(client.app, wiring.QUEUE).switchboard  # type: ignore[arg-type]
    assert await board.shown_off("audio_fingerprint")
    assert await board.refusal("audio_fingerprint") is None
    assert not await board.shown_off("fingerprint_file")


def test_a_pass_paused_holds_its_products_run_as_another_passs_steps(client: TestClient) -> None:
    """Fingerprint's music runs as Generate's per-file steps: its pause holds the music product,
    not Generate, and its cancel stops the steps that make only music."""
    from sift.kernel import wiring
    from sift.testing.jobs import seed_job

    db = client.app.state.database.path  # type: ignore[attr-defined]
    seed_job(
        db,
        "01HX00000000000000000000D1",
        state="blocked",
        job_type="generate_file",
        payload={"asset_id": "A1", "products": ["music"]},
    )
    seed_job(
        db,
        "01HX00000000000000000000D2",
        state="blocked",
        job_type="generate_file",
        payload={"asset_id": "A2", "products": ["thumbnails", "music"]},
    )
    sign_in(client, "admin")

    client.post("/api/jobs/pause", json={"family": "fingerprint"})
    holding = wiring.part_of_app(client.app, wiring.POOL).holding  # type: ignore[arg-type]
    assert {"music", "fingerprints"} <= holding.products
    assert "generate_file" not in holding.held
    client.post("/api/jobs/resume", json={"family": "fingerprint"})
    assert holding.products == frozenset()

    assert client.post("/api/jobs/cancel-work", json={"family": "fingerprint"}).json() == {
        "stopped": 1,
        "runs": None,
        "task": _named("Generating missing thumbnails and fingerprints"),
    }


def test_a_press_head_reads_in_the_press_words_and_is_no_kind_of_work(client: TestClient) -> None:
    from sift.testing.jobs import seed_job

    db = client.app.state.database.path  # type: ignore[attr-defined]
    head = "01HX00000000000000000000E1"
    seed_job(
        db,
        head,
        state="done",
        job_type="press",
        payload={"title": "Creating hover previews for 2 files"},
    )
    for n, step in enumerate(("01HX00000000000000000000E2", "01HX00000000000000000000E3")):
        seed_job(
            db,
            step,
            state="blocked",
            job_type="generate_file",
            payload={"asset_id": f"A{n}", "products": ["previews"]},
            parent_id=head,
        )
    sign_in(client, "admin")

    page = client.get("/api/jobs", params={"fold": "true", "limit": 100}).json()
    row = {one["id"]: one for one in page["jobs"]}[head]
    assert row["name"] == "Creating hover previews for 2 files"
    assert row["steps"]["count"] == 2
    assert "press" not in page["older"] and "press" not in page["names"]


def test_a_cancel_of_one_pass_stops_its_own_run_and_no_pass_beside_it(
    app: FastAPI, client: TestClient
) -> None:
    """A pass canceled beside a running scan leaves the scan's run open and unflagged."""
    from sift.kernel import wiring

    flagged: list[list[str] | None] = []

    class Watched:
        def stopped_by_hand(self, job_types: list[str] | None = None) -> None:
            flagged.append(job_types)

    app.dependency_overrides[wiring.ledger] = Watched
    seed(client, "01HX00000000000000000000D1", state="queued", job_type="face_scan")
    sign_in(client, "admin")

    assert client.post("/api/jobs/cancel-work", json={"type": "face_scan"}).json() == {
        "stopped": 1,
        "runs": None,
        "task": _named("Scanning for faces"),
    }
    client.post("/api/jobs/cancel-work", json={"family": "fingerprint"})

    from sift.kernel.jobs import registered_families

    fingerprint = sorted(t for t, f in registered_families().items() if f == "fingerprint")
    assert flagged == [["face_scan"], fingerprint] and fingerprint


def test_a_task_still_running_under_a_pause_says_it_is_finishing(client: TestClient) -> None:
    from sift.slices.media_jobs.router_controls import FINISHING

    going = "01HX00000000000000000000F1"
    seed(client, going, state="running", job_type="merge_people")
    sign_in(client, "admin")

    def note() -> str | None:
        page = client.get("/api/jobs", params={"limit": 100}).json()
        said: str | None = {one["id"]: one for one in page["jobs"]}[going]["note"]
        return said

    client.post("/api/jobs/pause", json={"type": "identify"})
    assert note() != FINISHING, "another kind's pause"
    client.post("/api/jobs/pause", json={})
    assert note() == FINISHING
    client.post("/api/jobs/resume", json={})
    assert note() != FINISHING


def test_the_page_counts_the_runs_a_press_over_everything_reaches(client: TestClient) -> None:
    """Pause all and Cancel all reach every run still to finish, and Resume all the ones a pause
    holds some work of, whichever state or kind of run the list shows."""
    from sift.testing.jobs import seed_job

    db = client.app.state.database.path  # type: ignore[attr-defined]
    seed(client, "01HX00000000000000000000E1", state="queued", job_type="dedup_scan")
    seed(client, "01HX00000000000000000000E2", state="queued", job_type="scan")
    seed(client, "01HX00000000000000000000E3", state="done", job_type="suggestion_scan")
    for name, products in (("E4", ["previews"]), ("E5", ["previews", "faces"])):
        seed_job(
            db,
            f"01HX00000000000000000000{name}",
            state="queued",
            job_type="generate_file",
            payload={"asset_id": name, "products": products},
        )
    sign_in(client, "admin")

    def runs(**asked: str) -> dict[str, int]:
        found: dict[str, int] = client.get("/api/jobs", params={"fold": "true", **asked}).json()[
            "runs"
        ]
        return found

    assert client.get("/api/jobs").json()["runs"] is None, "the rail's read counts no runs"
    whole = runs()
    listed = client.get("/api/jobs", params={"fold": "true"}).json()["tallies"]
    assert whole == {"unfinished": listed["queued"], "paused": 0, "to_pause": listed["queued"]}

    client.post("/api/jobs/pause", json={"type": "dedup_scan"})
    assert runs() == {**whole, "paused": 1, "to_pause": whole["to_pause"] - 1}
    assert runs(state="done")["paused"] == 1
    narrowed = client.get("/api/jobs", params={"type": "suggestion_scan"}).json()["runs"]
    assert narrowed == runs()
    client.post("/api/jobs/pause", json={"type": "preview"})
    client.post("/api/jobs/pause", json={"family": "generate"})
    # The file whose previews and faces are both to come goes on with its faces.
    assert runs()["paused"] == 2
    client.post("/api/jobs/pause", json={})
    assert runs() == {**whole, "paused": whole["unfinished"], "to_pause": 0}

    # The whole queue's own Resume leaves what was paused one by one; Resume all starts that too.
    assert client.post("/api/jobs/resume", json={}).json()["types"] != []
    assert runs()["paused"] == 2
    assert client.post("/api/jobs/resume-all").json() == {"paused": False, "types": []}
    assert runs()["paused"] == 0


def test_a_swap_under_way_is_counted_by_neither_a_pause_nor_a_resume(client: TestClient) -> None:
    """A pause of every task lets a swap go on, so no press says it reaches it; Cancel all does."""
    seed(client, "01HX00000000000000000000G1", state="queued", job_type="dedup_scan")
    seed(client, "01HX00000000000000000000G2", state="queued", job_type="swap_session")
    sign_in(client, "admin")

    def runs() -> dict[str, int]:
        found: dict[str, int] = client.get("/api/jobs", params={"fold": "true"}).json()["runs"]
        return found

    whole = runs()
    assert whole["to_pause"] == whole["unfinished"] - 1 and whole["paused"] == 0
    client.post("/api/jobs/pause", json={})
    assert runs() == {**whole, "paused": whole["unfinished"] - 1, "to_pause": 0}
    client.post("/api/jobs/resume-all")
    # Paused by its own name it is held, and is counted.
    client.post("/api/jobs/pause", json={"type": "swap_session"})
    assert runs() == {**whole, "paused": 1, "to_pause": whole["to_pause"]}


def test_a_timed_tasks_next_run_is_counted_by_no_press_over_everything(client: TestClient) -> None:
    """Cancel all leaves it at its moment, so nothing says it ends it."""
    from sift.testing.library import write_rows

    db = client.app.state.database.path  # type: ignore[attr-defined]
    placed = "01HX00000000000000000000H1"
    seed(client, placed, state="queued", job_type="face_subscriptions")
    write_rows(db, [("UPDATE jobs SET run_after = 4000000000 WHERE id = ?", (placed,))])
    seed(client, "01HX00000000000000000000H2", state="queued", job_type="dedup_scan")
    sign_in(client, "admin")

    def page() -> dict[str, Any]:
        found: dict[str, Any] = client.get("/api/jobs", params={"fold": "true"}).json()
        return found

    before = page()
    assert before["runs"]["unfinished"] == before["tallies"]["queued"] - 1
    assert before["runs"]["to_pause"] == before["runs"]["unfinished"]
    client.post("/api/jobs/cancel-all")
    after = page()
    assert after["runs"]["unfinished"] == 0
    assert placed in {one["id"] for one in after["jobs"] if one["state"] == "queued"}


def test_one_task_resumed_while_every_task_is_paused_goes_on_alone(client: TestClient) -> None:
    """Resume on a row is no press that does nothing: that task starts and the others stay held."""
    from sift.kernel import wiring

    seed(client, "01HX00000000000000000000F1", state="queued", job_type="dedup_scan")
    seed(client, "01HX00000000000000000000F2", state="queued", job_type="suggestion_scan")
    sign_in(client, "admin")
    client.post("/api/jobs/pause", json={})

    held = client.post("/api/jobs/resume", json={"type": "dedup_scan"}).json()
    assert held["paused"] is False
    assert "dedup_scan" not in held["types"] and "suggestion_scan" in held["types"]
    pool = wiring.part_of_app(client.app, wiring.POOL)  # type: ignore[arg-type]
    pause = pool.holding.pause
    assert not pause.holds("dedup_scan")
    assert pause.holds("suggestion_scan") and pause.holds("generate_file", ["thumbnails"])
    assert not pause.holds("swap_session"), "what a person is watching goes on, as under the whole"
    page = client.get("/api/jobs", params={"fold": "true"}).json()
    assert page["runs"]["paused"] == page["runs"]["unfinished"] - 1
    assert page["runs"]["to_pause"] == 1

    client.post("/api/jobs/resume-all")
    assert client.get("/api/jobs", params={"fold": "true"}).json()["runs"]["paused"] == 0
