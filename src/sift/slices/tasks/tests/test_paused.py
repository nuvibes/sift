# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which tasks say Paused, and that Activity says the same of the same work: both answers read from
the running application over the same pauses and the same queue."""

from __future__ import annotations

from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import wiring
from sift.kernel.jobs import registry
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.switchboard import Readiness
from sift.slices.media_jobs.tests.support import counted_page
from sift.slices.tasks.tests.test_route import TASKS, app, client, sign_in

__all__ = ["app", "client"]

pytestmark = [pytest.mark.integration]

#: The tasks that are one row of Activity's housekeeping.
CHORES = ("backup", "duplicates", "suggestions", "enrichment")
RECOGNITION = ("identify", "faces", "smart-search", "watermarks")

Row = tuple[str, dict[str, Any]]


def _file(job_type: str, *products: str) -> Row:
    return job_type, {"asset_id": "a-1", "products": list(products)}


def _ready(client: TestClient, ready: bool = True) -> None:
    """Every feature a task belongs to turned on, and recognition able to run here or not."""
    off = [one["off"]["key"] for one in client.get(TASKS).json()["tasks"] if one["off"]]
    saved = client.put("/api/settings", json={"values": dict.fromkeys(off, True)})
    assert saved.status_code == 204, saved.text

    async def answer() -> Readiness:
        return Readiness(ready=ready, problem=None if ready else "No models.")

    board = wiring.part_of_app(client.app, wiring.QUEUE).switchboard  # type: ignore[arg-type]
    for family in (Family.IDENTIFY, Family.SEMANTIC):
        board.declare_ready(family, answer)


def _queue(client: TestClient, rows: list[Row], *, running: bool = False) -> None:
    queue = wiring.part_of_app(client.app, wiring.QUEUE)  # type: ignore[arg-type]
    portal = client.portal
    assert portal is not None, "the client is used inside its context, where its portal is open"
    database = client.app.state.database  # type: ignore[attr-defined]
    portal.call(database.execute, "DELETE FROM jobs", ())
    for job_type, payload in rows:
        portal.call(partial(queue.enqueue, job_type, payload, at="now"))
    if running:
        # Written, not claimed: a claim keeps for a few seconds the answer from before `_ready`,
        # that recognition can't run here, and passes its rows over.
        portal.call(
            database.execute,
            "UPDATE jobs SET state = 'running', claimed_by = 'worker-1',"
            " heartbeat_at = unixepoch(), started_at = unixepoch()",
            (),
        )


def _held(record: dict[str, Any]) -> str | None:
    return record["held"]["by"] if record["held"] else None


def _says_paused(row: dict[str, Any], page: dict[str, Any]) -> bool:
    """Whether a card's line says Paused: its row of Activity, or its own parts of one."""
    chores = {one["job_type"]: one for one in page["housekeeping"]}
    found = page["families"].get(row["key"]) or chores[row["key"]]
    if not row["parts"]:
        return _held(found["record"]) == "paused"
    parts = [one for one in found["parts"] if one["type"] in row["parts"]]
    return _held(found["record"]) == "paused" or (
        bool(parts) and all(one["paused"] for one in parts)
    )


def _said(client: TestClient) -> tuple[set[str], dict[str, Any]]:
    """The tasks with a line that says Paused, and the page of Activity those lines are read off."""
    page = counted_page(client)
    tasks = client.get(TASKS).json()["tasks"]
    paused = {
        one["id"]
        for one in tasks
        if any(_says_paused(row, page) for row in one["rows"])
        or (one["record"] is not None and _held(one["record"]) == "paused")
    }
    for row in [*page["families"].values(), *page["housekeeping"]]:
        if _held(row["record"]) == "paused":
            assert row["record"]["ends"] is None, row["label"]
    return paused, page


@pytest.mark.parametrize(
    ("pauses", "rows", "paused"),
    [
        pytest.param([], [_file("face_scan")], set(), id="nothing paused"),
        pytest.param([{"family": "scan"}], [], {"scan"}, id="one pass, with nothing of it waiting"),
        pytest.param([{"type": "probe"}], [], set(), id="a sub-task, its pass idle"),
        pytest.param(
            [{"type": "probe"}],
            [("probe", {"asset_id": "a-1"})],
            {"scan"},
            id="the only sub-task of a pass with work",
        ),
        pytest.param(
            [{"type": "face_scan"}],
            [_file("identify_file", "faces", "meaning")],
            {"faces"},
            id="one product of a run that makes another too",
        ),
        pytest.param(
            [{"type": "face_scan"}, {"type": "watermark_read"}],
            [_file("identify_file", "faces", "watermarks")],
            {"faces", "watermarks", "identify"},
            id="every product of a run, one by one",
        ),
        pytest.param(
            [{"family": "semantic"}],
            [_file("identify_file", "faces", "meaning")],
            {"smart-search", "identify"},
            id="a pass whose files another pass's run goes on with",
        ),
        pytest.param(
            [{"family": "identify"}],
            [_file("identify_file", "meaning")],
            {"faces", "watermarks", "identify"},
            id="files waiting in another pass's run are that pass's to resume",
        ),
        pytest.param(
            [{"family": "identify"}],
            [_file("semantic_describe")],
            {"faces", "watermarks", "identify"},
            id="a stage whose own pass is paused and the other at work",
        ),
        pytest.param(
            [{"family": "identify"}],
            [],
            {"faces", "watermarks", "identify"},
            id="a stage at rest whose run would be held",
        ),
        pytest.param(
            [{"family": "semantic"}],
            [],
            {"smart-search", "identify"},
            id="a stage at rest whose run would start",
        ),
        pytest.param(
            [{"family": "semantic"}],
            [_file("semantic_describe"), _file("face_scan")],
            {"smart-search", "identify"},
            id="a stage whose other pass is paused and its own at work",
        ),
        pytest.param(
            [{"family": "generate"}],
            [_file("generate_file", "thumbnails", "fingerprints")],
            {"generate"},
            id="Generate, its run making fingerprints too",
        ),
        pytest.param(
            [{"family": "generate"}],
            [_file("generate_file", "thumbnails"), _file("fingerprint_file")],
            {"generate"},
            id="Generate, with fingerprints at work beside it",
        ),
        pytest.param(
            [{"family": "generate"}, {"type": "fingerprint_file"}],
            [_file("audio_fingerprint")],
            {"generate"},
            id="music is another task's",
        ),
        pytest.param([{"type": "backup_run"}], [], {"backup"}, id="one job's task"),
        pytest.param(
            [{"type": "identify_file"}],
            [_file("identify_file", "faces")],
            {"faces", "watermarks", "identify"},
            id="the run of a task's own pass",
        ),
    ],
)
def test_a_task_says_paused_as_activity_says_it(
    client: TestClient, pauses: list[dict[str, str]], rows: list[Row], paused: set[str]
) -> None:
    sign_in(client, "admin")
    _ready(client)
    _queue(client, rows)
    for one in pauses:
        assert client.post("/api/jobs/pause", json=one).status_code == 200

    assert _said(client)[0] == paused

    for one in pauses:
        client.post("/api/jobs/resume", json=one)
    assert _said(client)[0] == set()


@pytest.mark.parametrize(
    "rows", [[], [_file("identify_file", "faces"), ("backup_run", {}), ("dedup_scan", {})]]
)
def test_with_every_task_paused_every_row_says_so(client: TestClient, rows: list[Row]) -> None:
    sign_in(client, "admin")
    _ready(client)
    _queue(client, rows)
    client.post("/api/jobs/pause", json={})

    paused, page = _said(client)

    shown = {one["id"]: one for one in client.get(TASKS).json()["tasks"]}
    assert {*RECOGNITION, *CHORES, "scan", "generate", "music"} <= paused
    assert paused == {one for one, row in shown.items() if row["off"] is None}
    assert all(_held(row["record"]) == "paused" for row in page["families"].values())


def test_a_run_already_going_is_not_said_paused_and_a_passs_files_in_hand_are(
    client: TestClient,
) -> None:
    """A backup under way ends whatever is paused after it began. A pass goes on to its next file
    only at Resume, so it says Paused while the one in hand finishes."""
    sign_in(client, "admin")
    _ready(client)
    _queue(client, [("backup_run", {}), _file("face_scan")], running=True)
    client.post("/api/jobs/pause", json={})

    paused, page = _said(client)

    backup = next(one for one in page["housekeeping"] if one["task"] == "backup")
    assert backup["record"]["state"] == "working" and "backup" not in paused
    assert page["families"]["identify"]["record"]["running"] and "faces" in paused


def test_a_pass_that_cannot_run_here_says_that_and_no_pause(client: TestClient) -> None:
    sign_in(client, "admin")
    _ready(client, ready=False)
    _queue(client, [])
    client.post("/api/jobs/pause", json={})

    paused, page = _said(client)

    assert not paused.intersection(RECOGNITION)
    assert page["families"]["identify"]["record"]["state"] == "cannot_run" and "scan" in paused


def test_a_feature_turned_off_says_that_and_no_pause(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/jobs/pause", json={})

    paused, _page = _said(client)

    off = {one["id"] for one in client.get(TASKS).json()["tasks"] if one["off"]}
    assert "smart-search" in off and not off & paused


def test_a_task_a_person_is_watching_is_not_paused_with_the_rest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    _queue(client, [("dedup_scan", {})])
    monkeypatch.setattr(registry, "_WATCHED", {"dedup_scan"})
    client.post("/api/jobs/pause", json={})

    paused, _page = _said(client)

    assert "duplicates" not in paused and "suggestions" in paused
