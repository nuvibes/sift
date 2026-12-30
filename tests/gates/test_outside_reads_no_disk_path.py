# SPDX-License-Identifier: AGPL-3.0-or-later
"""An admin's session used from outside the home network is told no path on the computer running
Sift and not its name, by any read. Every GET route is asked over a small library that holds paths
wherever Sift keeps one; a route that does not answer is excused by name, with the reason."""

from __future__ import annotations

import asyncio
import json
import re
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import NoReturn

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.front_door import HOME_ONLY
from sift.kernel.http import CSRF_HEADER_NAME, SECURE_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME
from sift.kernel.ledger import Actor, Object, record_event, record_press
from sift.kernel.machine_acts import record_act_on
from sift.kernel.told_outside import answering
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.kernel.wiring import part_of_app
from sift.main import _add_refusal_handler
from sift.slices.diagnosis import kept
from sift.slices.diagnosis.tests.scene import Scene, cid
from sift.slices.download.sources.net import GuardedResolver
from sift.slices.insights.metrics import METRICS_VERSION
from sift.slices.performance.runner import SELF_TEST_RUNNER
from sift.slices.performance.selftest import Measurement, SelfTest, StorageCurve
from sift.testing.auth import establish_session
from sift.testing.authz import booted
from sift.testing.library import write_rows
from sift.testing.outside import from_outside, open_to_outside
from sift.testing.settings import set_app_setting
from tests.gates.authz.seeds import (
    A_COLLECTION,
    A_DEDUP_CANDIDATE,
    A_FOLDER,
    A_PERSON,
    A_PHOTO_SET,
    A_RECAP,
    A_SITE,
    A_SONG,
    AN_ASSET,
    DELETABLE_ASSET,
    FAILED_JOB,
)
from tests.gates.test_authz_matrix import MATRIX, fill, seed_the_library

pytestmark = [pytest.mark.gate, pytest.mark.integration]

#: The name the computer running Sift goes by here, in no seeded name or path.
MACHINE = "frontdeskpcs"

#: Written on a Windows drive and on a share, whatever system runs the suite.
ON_A_DRIVE = "Q:\\Attic Shelf\\Sunday Clips"
ON_A_SHARE = "\\\\nas\\Reels\\Sunday Clips"

#: A drive letter with its colon and a slash, not the end of a web address's scheme; a share's two
#: backslashes and a name.
_A_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\|/(?!/))|(?<!\\)\\\\[^\\\s]")

A_SWAP = "01HX00000000000000000000W7"
A_REQUEST = "01HX00000000000000000000W8"
A_SELECTION = "01HX00000000000000000000W9"

#: What a press on one file is recorded with, and where its page lists it.
A_THING_WITH_A_PRESS: dict[SubjectKind, str] = {
    "collection": A_COLLECTION,
    "photo_set": A_PHOTO_SET,
    "site": A_SITE,
    "song": A_SONG,
}
PRESSED_AT = {
    "person": "/api/people/",
    "photo_set": "/api/photo-sets/",
    "site": "/api/sites/",
    "song": "/api/songs/",
}

#: One scan's run on a person: a receipt a file, which the person's page folds into one line.
A_RUN = ("01HX00000000000000000000R1", "01HX00000000000000000000R2")
_MATCHED = (
    "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at,"
    " verb, actor_kind, actor_id, object_kind, object_id, object_name)"
    " VALUES (?, 'identified', NULL, 'Sift recognized a face', '', ?, 1700000000, 'linked',"
    " 'sift', 'faces', 'person', ?, 'Sunday')"
)
_MATCHED_ON = (
    "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id) VALUES (?, ?, ?)"
)

#: What the route gate leaves out of an address, where the route needs it to answer.
QUERIES: dict[str, dict[str, str]] = {
    "/api/people/resolve": {"term": "Ada"},
    "/api/search/names-now": {"kind": "person", "id": A_PERSON},
    "/api/sharing": {"object_type": "folder", "object_id": A_FOLDER},
    "/api/sharing/hidden-by": {"object_type": "folder", "object_id": A_FOLDER},
    "/api/sharing/sources": {"object_type": "folder", "object_id": A_FOLDER},
}

#: A seeded row for a route the route gate asks about one that is not there.
NAMED: dict[str, dict[str, str]] = {
    "/api/selections/{selection_id}": {"selection_id": A_SELECTION},
    "/api/swap/keep-out/{subject}/{local_id}": {"local_id": A_PERSON},
    "/api/swap/people/{person_id}/held-faces": {"person_id": A_PERSON},
    "/api/swap/requests/{request_id}/files": {"request_id": A_REQUEST},
    "/api/swap/requests/{request_id}/sent": {"request_id": A_REQUEST},
}

#: What an admin at home is told of the seeded paths and the name.
TOLD_AT_HOME = (
    "/api/assets/{asset_id}",
    "/api/assets/{asset_id}/organize",
    "/api/dedup/groups",
    "/api/downloads",
    "/api/jobs",
    "/api/ledger",
    "/api/libraries",
    "/api/libraries/duplicate",
    "/api/reclaim",
    "/api/settings",
    "/api/tasks",
)

#: Routes that answer neither a page nor the home-only refusal, and why.
FACES_OFF = "refused in a fixed sentence while face recognition is off, and it needs a model"
EXCUSED: dict[str, str] = {
    "/api/assets/{asset_id}/hls/{segment}": "a piece of a video as the encoder writes it",
    "/api/diagnosis/probe": "answers with nothing in it, as its whole answer",
    "/api/faces/fingerprints/offers": FACES_OFF,
    "/api/faces/groups/{pile_id}": FACES_OFF,
    "/api/faces/groups/{pile_id}/tracks": FACES_OFF,
    "/api/faces/known": FACES_OFF,
    "/api/faces/references/strength": FACES_OFF,
    "/api/faces/starters": FACES_OFF,
    "/api/insights/recaps/{recap_id}/keep": "the names a recap with cards would keep",
    "/api/insights/recaps/{recap_id}/session": "the Session a recap with cards would play",
    "/api/stash-boxes/{box_id}/picture": "a picture fetched from the stash-box itself",
    "/api/swap/partners/{device}/again": "a swap partner by its key, which takes a live tunnel",
    "/api/swap/sessions/{session_id}/groups/{key}/files": "read while a swap is connected only",
    "/api/swap/tunnels/{tunnel_id}/probe": "a speed test under way on a live tunnel",
    "/{path:path}": "the client's own page, which is not built where the tests run",
}


def _holding_paths(db_path: Path, tmp_path: Path) -> None:
    """The library of the route gate, and a path in every place Sift keeps one."""
    seed_the_library(db_path, tmp_path)
    set_app_setting(db_path, "backup.folder", json.dumps(ON_A_DRIVE))
    set_app_setting(db_path, "network.public_address", json.dumps("sift.example.com"))
    failed = f"FFmpegError: could not open '{ON_A_DRIVE}\\clip.mp4': no such file"
    write_rows(
        db_path,
        [
            (
                "UPDATE jobs SET error = ?, note = ? WHERE id = ?",
                (failed, f"Read {ON_A_SHARE}\\clip.mp4", FAILED_JOB),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, status, first_seen_at, last_seen_at)"
                " SELECT ?, asset_id, root_id, folder_id, 'second.mp4', 'second.mp4', status, 0, 0"
                "   FROM asset_locations WHERE asset_id = ?",
                ("01HX00000000000000000000S7", AN_ASSET),
            ),
            (
                "INSERT INTO dedup_candidates (id, asset_a, asset_b, method, distance, created_at)"
                " VALUES (?, ?, ?, 'phash', 1, 0)",
                (A_DEDUP_CANDIDATE, AN_ASSET, DELETABLE_ASSET),
            ),
            (
                "INSERT INTO downloads"
                " (id, url, url_hash, dest_folder_id, state, error, created_at)"
                " VALUES (?, 'https://example.invalid/x', 'h', ?, 'failed', 'The page answered 404.', 0)",
                ("01HX00000000000000000000D7", A_FOLDER),
            ),
            (
                "INSERT INTO swap_sessions (id, role, state, dest_folder_id, started_at, ended_at)"
                " VALUES (?, 'guest', 'done', ?, 0, 1)",
                (A_SWAP, A_FOLDER),
            ),
            (
                "INSERT INTO swap_receipts (session_id, written_at) VALUES (?, 1)",
                (A_SWAP,),
            ),
        ],
    )


def _acted(db_path: Path, user_id: str) -> dict[str, str]:
    """History lines that quote the computer's name and a folder on it, and a press on one file
    for each thing whose page lists such a press, by the thing's kind."""
    presses: dict[str, str] = {}

    async def run() -> None:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                for verb in ("signed_in_outside", "storage_moved"):
                    await record_act_on(connection, user_id, verb, None)
                await record_event(
                    connection,
                    actor=Actor.user(user_id),
                    verb="edited",
                    subject=Subject(kind="setting", id="backup.folder", name="Backup folder"),
                    payload=json.dumps(
                        {
                            "key": "backup.folder",
                            "before": json.dumps(ON_A_SHARE),
                            "after": json.dumps(ON_A_DRIVE),
                        }
                    ),
                )
                await record_event(
                    connection,
                    actor=Actor.user(user_id),
                    verb="saved",
                    subject=Subject(kind="backup", id="one.zip", name="the backup from Sunday"),
                    payload=json.dumps({"folder": ON_A_DRIVE}),
                )
                for kind, one in A_THING_WITH_A_PRESS.items():
                    presses[kind] = await record_press(
                        connection,
                        actor=Actor.user(user_id),
                        verb="linked",
                        files=[AN_ASSET],
                        object=Object(kind=kind, id=one, name="Sunday"),
                    )
                matched = json.dumps({"person_id": A_PERSON, "track_ids": []})
                for receipt, file in zip(A_RUN, (AN_ASSET, DELETABLE_ASSET), strict=True):
                    await connection.execute(_MATCHED, (receipt, matched, A_PERSON))
                    await connection.execute(_MATCHED_ON, (receipt, "person", A_PERSON))
                    await connection.execute(_MATCHED_ON, (receipt, "asset", file))
                presses["person"] = A_RUN[1]
        finally:
            await database.close()

    asyncio.run(run())
    return presses


async def _no_internet(_self: GuardedResolver, host: str, *_: object, **__: object) -> NoReturn:
    raise OSError(f"could not resolve {host!r}")


@pytest.fixture
def signed_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """An admin signed in on an app whose public address is set."""
    monkeypatch.setattr(socket, "gethostname", lambda: MACHINE)
    monkeypatch.setattr(GuardedResolver, "resolve", _no_internet)
    with booted(tmp_path, _holding_paths) as client:
        db_path = client.app.state.database.path  # type: ignore[attr-defined]
        user_id, token, csrf = establish_session(
            db_path, role="admin", username="outside-admin", password="Outside-Gate-Passw0rd!"
        )
        client.presses = _acted(db_path, user_id)
        _of_their_own(db_path, user_id)
        _measured(client)
        scene = Scene()
        scene.sample(0.0)
        kept.save(db_path.parent, scene.document())
        open_to_outside(client.app)
        for name in (SESSION_COOKIE_NAME, SECURE_SESSION_COOKIE_NAME):
            client.cookies.set(name, token)
        client.headers[CSRF_HEADER_NAME] = csrf
        yield client


def _measured(client: TestClient) -> None:
    """A finished self-test, whose answer has a storage to name."""
    runner = part_of_app(client.app, SELF_TEST_RUNNER)  # type: ignore[arg-type]
    drive = ON_A_DRIVE[:3]
    runner.state = SelfTest(
        running=False,
        finished_at=1.0,
        measurement=Measurement(
            cores=8, storages=(StorageCurve(storage=drive, label="Disk", remote=False),)
        ),
    )


def _of_their_own(db_path: Path, user_id: str) -> None:
    """An admin's own screenshot folder, recap, request for files, and a wall's files selected
    with the last task on them failed."""
    write_rows(
        db_path,
        [
            (
                "INSERT INTO swap_requests (id, user_id, asked_at, expires_at)"
                " VALUES (?, ?, 0, 99999999999)",
                (A_REQUEST, user_id),
            ),
            (
                "INSERT INTO selections (id, user_id, wall, created_at, files, show_hidden,"
                " concealment, job_id) VALUES (?, ?, 'browse', 0, 1, 0, 'fully_gone', ?)",
                (A_SELECTION, user_id, FAILED_JOB),
            ),
            (
                "INSERT INTO swap_request_files (request_id, asset_id) VALUES (?, ?)",
                (A_REQUEST, AN_ASSET),
            ),
            (
                "INSERT INTO user_settings (user_id, key, value)"
                " VALUES (?, 'playback.screenshot_folder', ?)",
                (user_id, json.dumps(ON_A_DRIVE)),
            ),
            (
                "INSERT INTO recaps (id, user_id, period, made_at, body, metrics_version)"
                " VALUES (?, ?, 'month:2026-01', 0, '[]', ?)",
                (A_RECAP, user_id, METRICS_VERSION),
            ),
        ],
    )


def _asked(path: str, presses: dict[str, str]) -> str:
    """The address asked for a route: the route gate's own, or one that reaches a seeded row."""
    case = MATRIX[("GET", path)]
    params, query = dict(case.params), {**case.query, **QUERIES.get(path, {})}
    if "session_id" in params and "/swap/" in path:
        params["session_id"] = A_SWAP
    if "recording_id" in params:
        params["recording_id"] = cid(99)
    if "{first}" in path:
        params["first"] = AN_ASSET
    params.update(NAMED.get(path, {}))
    if "event_id" in params:
        kind = next((one for one, at in PRESSED_AT.items() if path.startswith(at)), "collection")
        params["event_id"] = presses[kind]
    return fill(path, params, query)


def _texts(held: object) -> Iterator[str]:
    """Every text in an answer, keys included."""
    if isinstance(held, str):
        yield held
    elif isinstance(held, dict):
        for key, value in held.items():
            yield str(key)
            yield from _texts(value)
    elif isinstance(held, list):
        for one in held:
            yield from _texts(one)


def carried(body: bytes, kind: str, base: Path) -> list[str]:
    """What an answer says of the computer running Sift: a path on it, or its name."""
    if kind.startswith("application/json"):
        texts = list(_texts(json.loads(body)))
    elif kind.startswith("text/"):
        texts = [body.decode("utf-8", "replace")]
    else:
        # A picture's bytes can spell a drive by chance, and never the folder or the name.
        texts = [body.decode("latin-1")]
        return [one for one in (str(base), MACHINE) if any(one in text for text in texts)]
    roots = {str(base).casefold(), base.as_posix().casefold()}
    return [
        text[:200]
        for text in texts
        if _A_PATH.search(text)
        or MACHINE in text.casefold()
        or any(root in text.casefold() for root in roots)
    ]


def _reads() -> list[str]:
    return sorted(path for method, path in MATRIX if method == "GET")


def test_no_read_tells_an_admin_outside_a_path_or_the_computers_name(
    signed_in: TestClient, tmp_path: Path
) -> None:
    told: dict[str, list[str]] = {}
    silent: dict[str, int] = {}
    for path in _reads():
        address = _asked(path, signed_in.presses)
        answer = signed_in.get(address, headers=from_outside(), follow_redirects=False)
        told_here = carried(answer.content, answer.headers.get("content-type", ""), tmp_path)
        told_here += carried(
            json.dumps(dict(answer.headers)).encode(), "application/json", tmp_path
        )
        if told_here:
            told[path] = told_here[:4]
        refused = answer.status_code == 403 and answer.json()["detail"] == HOME_ONLY
        if answer.status_code != 200 and not refused:
            silent[path] = answer.status_code
    assert not told, f"told to an admin outside: {json.dumps(told, indent=1)}"
    # The build has a client where somebody built one.
    silent.setdefault("/{path:path}", 503)
    assert set(silent) == set(EXCUSED), (
        f"unaudited and not excused: { {one: silent[one] for one in sorted(set(silent) - set(EXCUSED))} }; "
        f"excused and answering: {sorted(set(EXCUSED) - set(silent))}"
    )


def test_the_same_admin_at_home_is_told_it(signed_in: TestClient, tmp_path: Path) -> None:
    """What the walk above looks for is there to be found, and home loses none of it."""
    untold = []
    for path in TOLD_AT_HOME:
        answer = signed_in.get(_asked(path, signed_in.presses))
        assert answer.status_code == 200, answer.text
        if not carried(answer.content, answer.headers["content-type"], tmp_path):
            untold.append(path)
    assert untold == []


@pytest.mark.parametrize(
    ("outside", "said"), [(True, "clip.mp4"), (False, f"{ON_A_DRIVE}\\clip.mp4")]
)
def test_a_refusal_quotes_no_path_outside(outside: bool, said: str) -> None:
    app = FastAPI()
    _add_refusal_handler(app)

    @app.get("/refused")
    async def refused() -> None:
        answering(outside=outside)
        raise HTTPException(409, f"Sift can't read '{ON_A_DRIVE}\\clip.mp4'.")

    answer = TestClient(app).get("/refused")
    assert (answer.status_code, answer.json()) == (409, {"detail": f"Sift can't read '{said}'."})


def test_history_names_the_computer_at_home_and_by_its_part_outside(signed_in: TestClient) -> None:
    said = "You moved Sift data to another folder on "
    assert f"{said}{MACHINE}" in signed_in.get("/api/ledger").text
    away = signed_in.get("/api/ledger", headers=from_outside()).text
    assert f"{said}the computer running Sift" in away
