# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the queue's rows and passes say under a pause: a swap started before Pause all tasks is
left to run and not drawn Paused, and a pass paused with nothing waiting still says so."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.slices.media_jobs.tests.test_api import app, client, row_for, seed, sign_in

pytestmark = [pytest.mark.integration]

__all__ = ["app", "client"]


def test_a_swap_waiting_for_a_worker_is_not_drawn_paused_by_a_pause_of_every_task(
    client: TestClient,
) -> None:
    seed(client, "01HX00000000000000000000S1", state="queued", job_type="swap_session")
    seed(client, "01HX00000000000000000000S2", state="queued", job_type="identify")
    sign_in(client, "admin")

    assert client.post("/api/jobs/pause", json={}).json()["paused"] is True
    assert row_for(client, "01HX00000000000000000000S1")["state"] == "queued"
    assert row_for(client, "01HX00000000000000000000S2")["state"] == "paused"

    client.post("/api/jobs/pause", json={"type": "swap_session"})
    assert row_for(client, "01HX00000000000000000000S1")["state"] == "paused"


def test_a_pass_paused_with_nothing_waiting_still_says_paused(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/jobs/pause", json={"family": "fingerprint"})

    families = client.get("/api/jobs").json()["families"]
    assert families["fingerprint"]["paused"] is True
    assert families["semantic"]["paused"] is False
