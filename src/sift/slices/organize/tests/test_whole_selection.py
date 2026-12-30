# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, moved into one folder: the task every pressed Move already has."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobContext, JobFailedPermanently
from sift.kernel.selections import SELECTIONS
from sift.kernel.selections.store import GONE
from sift.kernel.wiring import QUEUE, part_of_app
from sift.slices.organize.moving import MOVE_FILES, MOVER
from sift.slices.organize.tests.test_api import (  # noqa: F401 (fixtures)
    OTHER_FILE,
    RIGHT_FOLDER,
    TOP_FOLDER,
    _with_two_folders,
    app,
    app_history,
    client,
    library,
    seed_a_second_file,
    sign_in,
    words,
)
from sift.testing.library import hide_for, share_folder
from sift.testing.whole_selection import press_on_selection, select_everything

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


def test_every_file_moves_in_one_task_and_is_one_line_in_history(
    client: TestClient,  # noqa: F811 (the fixture)
    library: Path,  # noqa: F811 (the fixture)
    tmp_path: Path,
) -> None:
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    sign_in(client, "admin")
    selected = select_everything(client)

    press_on_selection(client, "/api/assets/move", selected, folder_id=RIGHT_FOLDER)

    task = client.get(f"/api/selections/{selected}").json()["task"]
    assert task["title"] == "Moving files"
    assert sorted(one.name for one in (library / "right").iterdir()) == ["b.mp4", "clip.mp4"]
    (line,) = app_history(client)
    assert words(line) == "You moved 2 files to the folder right"
    # The task's own Undo is the line's, whichever of its files it names.
    assert task["undo"]["kind"] == "press"
    undone = client.post(f"/api/ledger/{task['undo']['id']}/undo-all").json()
    assert (undone["undone"], undone["of"]) == (2, 2)
    assert sorted(one.name for one in (library / "left").iterdir()) == ["a.mp4", "b.mp4"]


def test_a_line_of_more_than_the_task_moved_is_not_offered_as_its_undo(
    client: TestClient,  # noqa: F811 (the fixture)
    library: Path,  # noqa: F811 (the fixture)
    tmp_path: Path,
) -> None:
    """History folds what one person moves to one folder within a minute into one line, and its
    Undo takes all of it back: here a file moved by hand a moment before."""
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    sign_in(client, "admin")
    by_hand = {"asset_ids": [OTHER_FILE], "folder_id": RIGHT_FOLDER}
    assert client.post("/api/assets/move", json=by_hand).json()["changed"] == 1
    selected = select_everything(client)

    press_on_selection(client, "/api/assets/move", selected, folder_id=RIGHT_FOLDER)

    (line,) = app_history(client)
    assert words(line) == "You moved 2 files to the folder right"
    assert client.get(f"/api/selections/{selected}").json()["task"]["undo"] is None


@pytest.mark.parametrize(
    ("hidden", "said"), [(False, ["1 of 2 files", "2 of 2 files"]), (True, [None, None])]
)
def test_the_count_is_said_as_the_files_move_unless_one_is_in_somebodys_hidden(
    client: TestClient,  # noqa: F811 (the fixture)
    library: Path,  # noqa: F811 (the fixture)
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    hidden: bool,
    said: list[str | None],
) -> None:
    """Every admin reads the row, so a count would tell them of a file they are not shown."""
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    if hidden:
        guest = sign_in(client, "guest")
        path = client.app.state.database.path  # type: ignore[attr-defined]
        share_folder(path, TOP_FOLDER, guest, grant_id=NEVER_EXISTED)
        hide_for(path, "asset", OTHER_FILE, guest)
    sign_in(client, "admin")
    counts: list[str | None] = []

    async def report(_self: JobContext, _fraction: float, note: str | None = None) -> None:
        counts.append(note)

    monkeypatch.setattr(JobContext, "report_progress", report)
    press_on_selection(
        client, "/api/assets/move", select_everything(client), folder_id=RIGHT_FOLDER
    )

    assert counts == said


def test_a_file_unticked_stays_and_a_folder_nobody_has_is_refused(
    client: TestClient,  # noqa: F811 (the fixture)
    library: Path,  # noqa: F811 (the fixture)
    tmp_path: Path,
) -> None:
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    sign_in(client, "admin")
    selected = select_everything(client)
    asked = {"id": selected, "except_ids": [OTHER_FILE]}

    refused = client.post("/api/assets/move", json={"selection": asked, "folder_id": NEVER_EXISTED})
    press_on_selection(
        client, "/api/assets/move", selected, folder_id=RIGHT_FOLDER, selection=asked
    )

    assert (refused.status_code, refused.json()["detail"]) == (404, "Sift can't find that folder.")
    assert [one.name for one in (library / "right").iterdir()] == ["clip.mp4"]
    assert (library / "left" / "b.mp4").exists()


def test_a_move_whose_selection_is_gone_says_so(
    client: TestClient,  # noqa: F811 (the fixture)
    library: Path,  # noqa: F811 (the fixture)
    tmp_path: Path,
) -> None:
    _with_two_folders(client, library, tmp_path)
    admin = sign_in(client, "admin")
    running: Any = client.app

    async def move_it() -> None:
        queue = part_of_app(running, QUEUE)
        assert part_of_app(running, SELECTIONS) is part_of_app(running, MOVER).selections
        job_id = await queue.enqueue(
            MOVE_FILES,
            {
                "actor_id": admin,
                "folder_id": RIGHT_FOLDER,
                "selection": {"id": NEVER_EXISTED, "except_ids": []},
            },
            run_after=4_000_000_000,
        )
        job = await queue.get(job_id)
        assert job is not None
        await part_of_app(running, MOVER).run(JobContext(job=job, worker_id="w", queue=queue))

    assert client.portal is not None
    with pytest.raises(JobFailedPermanently, match=GONE):
        client.portal.call(move_it)
    assert (library / "left" / "a.mp4").exists()
