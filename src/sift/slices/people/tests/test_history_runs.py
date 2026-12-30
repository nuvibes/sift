# SPDX-License-Identifier: AGPL-3.0-or-later
"""One run's line on a person's History, over HTTP: its files a page at a time, and its Undo."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from sift.slices.people.tests.conftest import (
    NEVER_EXISTED,
    Library,
    db_path,
    make_person,
    sign_in,
    write,
)
from sift.slices.workbench.service import WorkbenchService

pytestmark = [pytest.mark.integration]

_RECEIPT = (
    "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at,"
    " verb, actor_kind, actor_id, object_kind, object_id, object_name)"
    " VALUES (?, 'identified', NULL, 'Sift recognized a face', '', ?, 1700000000, 'linked',"
    " 'sift', 'faces', 'person', ?, 'Neve Alder')"
)
_SUBJECT = (
    "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id) VALUES (?, ?, ?)"
)


def _a_run(client: TestClient, library: Library) -> str:
    """Somebody a scan recognized in two files in one run, as its two receipts."""
    person = make_person(client, "Neve Alder")
    statements: list[tuple[str, tuple[object, ...]]] = []
    for receipt, file in (("R1", library.shared), ("R2", library.private)):
        payload = json.dumps({"person_id": person, "track_ids": []})
        statements.append((_RECEIPT, (receipt, payload, person)))
        statements.append((_SUBJECT, (receipt, "person", person)))
        statements.append((_SUBJECT, (receipt, "asset", file)))
    write(db_path(client), statements)
    return person


def test_a_runs_line_counts_its_files_and_pages_them(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    person = _a_run(client, library)

    thread = client.get(f"/api/people/{person}/history").json()
    (line,) = [one for one in thread["items"] if one["press"]]
    page = client.get(f"/api/people/{person}/history/{line['press']}/files").json()

    assert line["what"].startswith("Sift recognized Neve Alder in 2 files")
    assert (line["files"], line["undo"]["kind"]) == (2, "recognized_run")
    assert (page["total"], page["offset"]) == (2, 0)
    assert {one["id"] for one in page["items"]} == {library.shared, library.private}


def test_an_act_that_is_no_runs_line_pages_nothing(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    person = _a_run(client, library)

    answer = client.get(f"/api/people/{person}/history/{NEVER_EXISTED}/files")

    assert answer.status_code == 404


def test_undo_hands_the_whole_run_to_each_receipts_own_undo(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route decides WHICH receipts; taking one back is each area's own (`undo_each`)."""
    sign_in(client, "admin")
    _a_run(client, library)
    asked: list[list[str]] = []

    async def each(self: WorkbenchService, viewer: object, receipts: list[str]) -> int:
        asked.append(list(receipts))
        return len(receipts)

    monkeypatch.setattr(WorkbenchService, "undo_each", each)

    done = client.post("/api/ledger/R2/undo-run")
    nothing = client.post(f"/api/ledger/{NEVER_EXISTED}/undo-run")

    assert (done.status_code, done.json()) == (200, {"undone": 2, "of": 2, "said": None})
    assert sorted(asked[0]) == ["R1", "R2"]
    assert nothing.status_code == 404


def test_a_search_counts_what_it_found_across_the_whole_history(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    person = _a_run(client, library)
    at = f"/api/people/{person}/history"

    whole = client.get(at).json()
    found = client.get(at, params={"q": "recognized 2 files"}).json()
    by_file = client.get(at, params={"q": "shared"}).json()
    nothing = client.get(at, params={"q": "nothing says this"}).json()

    assert whole["total"] > 1
    assert (found["total"], len(found["items"])) == (1, 1)
    assert by_file["total"] == 1
    assert (nothing["total"], nothing["items"]) == (0, [])
    assert client.get(at, params={"q": "x" * 201}).status_code == 422
