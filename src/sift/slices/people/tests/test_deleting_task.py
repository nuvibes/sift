# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large delete of a person or a Site answers at its press and is finished by a task; a small one
is finished as the press waits, by the same pages. Between the two no screen names what is going."""

from __future__ import annotations

import json
import math
import re
from functools import partial
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from sift.kernel.access import Repository, Viewer, merging
from sift.kernel.access.catalog import people_named
from sift.kernel.access.job_lines import SAID, lines_for
from sift.kernel.access.search_index import _read_named
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobQueue,
    registered_handlers,
)
from sift.kernel.ledger import Actor
from sift.slices.people import deleting, deleting_task
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    grant_on,
    make_person,
    read,
    share,
    sign_in,
    write,
)
from sift.slices.people.tests.test_site_merge import _attribute, _make_site, _username
from sift.testing.fixtures import create_user
from sift.testing.writes import count_of, some_files

FILES = 7
PAGE = 2
NAME = "Bryn Calloway"
_MARKS = "SELECT COUNT(*) AS n FROM merging"
_TABLE = {PERSON: "people", SITE: "sites"}
_ROW = {
    PERSON: "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
    SITE: "INSERT INTO sites (id, name, created_at) VALUES (?, ?, 0)",
}
_DELETED = "SELECT payload FROM workbench_decisions WHERE verb = 'deleted'"


class _Told:
    """The search index and the face feature, as the task tells them."""

    def __init__(self) -> None:
        self.queued: list[list[str]] = []
        self.released = 0

    async def queue_many(self, asset_ids: Any) -> None:
        self.queued.append(list(asset_ids))

    async def faces(self) -> None:
        self.released += 1


async def _filed(database: Database, kind: str, name: str, files: list[str]) -> str:
    one, under = new_id(), new_id()
    async with database.write() as connection:
        await connection.execute(
            _ROW[kind],
            (one, name),
        )
        if kind == SITE:
            await connection.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'bryn', 0)",
                (under, one),
            )
        link = (
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)"
            if kind == PERSON
            else "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"
        )
        await connection.executemany(
            link, [(file, one if kind == PERSON else under) for file in files]
        )
    return one


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deleting, "PagePacer", partial(PagePacer, target_ms=math.inf))
    monkeypatch.setattr(deleting, "PAGE_FIRST", PAGE)
    monkeypatch.setattr(deleting, "PAGE_MOST", PAGE)


async def _context(queue: JobQueue) -> JobContext:
    job = await queue.claim("worker")
    assert job is not None
    return JobContext(job=job, worker_id="worker", queue=queue)


async def _begun(
    database: Database, access: Repository, kind: str, names: list[str]
) -> tuple[_Told, Viewer, list[str], list[str]]:
    told, admin = _Told(), await create_user(database, Role.ADMIN)
    deleting_task.register(
        database=database,
        access=access,
        reindexer=told,  # type: ignore[arg-type]
        released=told.faces,
    )
    files = await some_files(database, FILES)
    going = [await _filed(database, kind, name, files) for name in names]
    for one in going:
        assert await deleting.begin(database, kind, one, actor=Actor.user(admin.id))
    return told, admin, going, files


@pytest.mark.integration
@pytest.mark.parametrize("kind", [PERSON, SITE])
async def test_a_start_hands_a_delete_cut_short_to_its_task_which_finishes_and_names_it(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    clean_handlers: None,
    small_pages: None,
    kind: str,
) -> None:
    told, admin, (going,), files = await _begun(temp_db, access, kind, [NAME])
    assert await deleting_task.resume(job_queue, temp_db) == 1
    assert await deleting_task.resume(job_queue, temp_db) == 0
    context = await _context(job_queue)
    assert context.job.type == {PERSON: "delete_people", SITE: "delete_sites"}[kind]

    await registered_handlers()[context.job.type](context)

    assert await count_of(temp_db, _MARKS) == 0
    assert [sorted(one) for one in told.queued] == [sorted(files), []]
    assert told.released == (1 if kind == PERSON else 0)
    assert context.noted == (
        "Finished deleting 1 Person." if kind == PERSON else "Finished deleting 1 Site."
    )
    running = await job_queue.get(context.job.id)
    assert running is not None and 0 < running.progress <= 0.99
    # Named by what its History line kept, with nowhere to go.
    said = await lines_for(temp_db, access, admin, {"row": running.payload})
    named = "".join(one.text for one in said["row"].note)
    assert NAME in named and going not in repr(said["row"])
    assert not running.payload[SAID].get("which")
    assert await deleting_task.resume(job_queue, temp_db) == 0


@pytest.mark.integration
async def test_several_are_counted_and_one_begun_meanwhile_is_taken_too(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    clean_handlers: None,
    small_pages: None,
) -> None:
    told, admin, going, files = await _begun(temp_db, access, PERSON, ["Wren", "Wren Halloway"])
    late = await _filed(temp_db, PERSON, NAME, files)
    real = told.queue_many

    async def then_another(asset_ids: Any) -> None:
        await real(asset_ids)
        await deleting.begin(temp_db, PERSON, late, actor=Actor.user(admin.id))

    told.queue_many = then_another  # type: ignore[method-assign]
    await deleting_task.start(job_queue, PERSON, by=admin.id)
    context = await _context(job_queue)
    await registered_handlers()[context.job.type](context)
    assert context.noted == "Finished deleting 3 People."
    kept = await job_queue.get(context.job.id)
    assert kept is not None
    assert sorted(kept.payload[SAID]["which"]["ids"]) == sorted([*going, late])
    assert await count_of(temp_db, _MARKS) == 0


@pytest.mark.integration
async def test_sift_stopping_hands_the_delete_back_between_two_pages(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    clean_handlers: None,
    small_pages: None,
) -> None:
    _told, admin, (going,), _files = await _begun(temp_db, access, PERSON, [NAME])
    await deleting_task.start(job_queue, PERSON, by=admin.id)
    context = await _context(job_queue)
    context.told_to_stop(STOP_TO_HAND_BACK)
    with pytest.raises(JobCanceled):
        await registered_handlers()[context.job.type](context)
    left = "SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?"
    assert await count_of(temp_db, left, (going,)) == FILES - PAGE
    assert await count_of(temp_db, _MARKS) == 1
    assert await job_queue.is_live(deleting_task.DELETE_PEOPLE, {})


@pytest.mark.integration
async def test_the_press_lets_go_of_the_answers_that_she_is_somebody_else(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    going, *others = [await _filed(temp_db, PERSON, name, []) for name in ("Ada", "Bea", "Cy")]
    pairs = [sorted((going, others[0])), sorted((going, others[1])), sorted(others)]
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO face_pair_answers (id, person_id, other_person_id, answer, answered_at)"
            " VALUES (?, ?, ?, 'different', 0)",
            [(str(place), *pair) for place, pair in enumerate(pairs)],
        )

    assert await deleting.begin(temp_db, PERSON, going, actor=Actor.user(admin.id))

    left = await temp_db.fetch_all("SELECT id FROM face_pair_answers")
    assert [row["id"] for row in left] == ["2"]


@pytest.mark.unit
def test_the_task_says_what_it_did() -> None:
    assert deleting_task.note_of(PERSON, []) == ["This task is up to date."]
    assert deleting_task.note_of(SITE, ["a", "b"]) == ["Finished deleting ", "2 Sites", "."]


@pytest.mark.integration
@pytest.mark.parametrize("kind", [PERSON, SITE])
async def test_the_words_a_file_is_found_by_leave_out_what_is_going(
    temp_db: Database, access: Repository, kind: str
) -> None:
    files = await some_files(temp_db, 1)
    going = await _filed(temp_db, kind, NAME, files)
    admin = await create_user(temp_db, Role.ADMIN)

    async def words() -> str:
        async with temp_db.read() as connection:
            rows = await _read_named(connection, files)
        return repr([tuple(one) for one in rows])

    assert NAME in await words()
    await deleting.begin(temp_db, kind, going, actor=Actor.user(admin.id))
    assert NAME not in await words() and "bryn" not in (await words()).lower()


# --- the app ----------------------------------------------------------------------------------

#: Reads that name what is gone: the record of the delete, and the files' own words for where they
#: came from.
_RECORDS = re.compile(r"/(ledger|history|activity|jobs|tasks|decisions|recent)\b")
_NOT_ASKED = re.compile(r"/(events|stream|logs|export|download-file|diagnostics)\b")


_IN_A_GROUP = "/api/sharing/groups/{group_id}/things"
_BY_GROUP = "/api/sharing/groups/{group_id}/losing"
#: Reads that ask by a name, a kind or a column, filled as a screen fills them.
_ASKED = (
    *(f"/api/assets/facets?facet={one}" for one in ("people", "sites", "network", "usernames")),
    "/api/assets/facets/columns?facet=people&facet=sites&facet=usernames",
    "/api/people/facets?facet=sites",
    "/api/sites/facets?facet=parent",
    "/api/people/resolve?term={name}",
    "/api/people/resolve?term={name} alias",
    "/api/related/person/{person_id}",
    "/api/related/site/{site_id}",
    "/api/search/names-now?kind=person&id={person_id}",
    "/api/search/names-now?kind=site&id={site_id}",
    "/api/search/suggest?q={name}",
    *(f"/api/search/suggest?field={one}&prefix=" for one in ("people", "sites", "usernames")),
    "/api/sharing/sources?object_type=item&object_id={asset_id}",
    "/api/sharing/hidden-by?object_type=item&object_id={asset_id}",
    "/api/sharing/granted?user={user_id}",
    "/api/sharing/granted/things?user={user_id}&kind=person&effect=share",
    "/api/sharing/granted/things?user={user_id}&kind=site&effect=share",
)


def _reads(client: TestClient, ids: dict[str, str], *, of: str = "") -> dict[str, str]:
    """Every read of the API that these ids fill (only those `of` one of them), and its answer."""
    app = client.app
    assert isinstance(app, FastAPI)
    said: dict[str, str] = {}
    for route in _routes(app):
        wanted = re.findall(r"{(\w+)", route)
        if of not in route or _NOT_ASKED.search(route) or any(one not in ids for one in wanted):
            continue
        path = re.sub(r"{(\w+)[^}]*}", lambda one: ids[one.group(1)], route)
        answer = client.get(path)
        assert answer.status_code < 500, (path, answer.text)
        kind = answer.headers.get("content-type", "")
        said[route] = answer.text if answer.status_code == 200 and "json" in kind else ""
    for asked in _ASKED if not of else ():
        answer = client.get(asked.format(**ids))
        assert answer.status_code < 500, (asked, answer.text)
        said[asked] = answer.text if answer.status_code == 200 else ""
    return said


def _routes(app: FastAPI) -> list[str]:
    found: list[str] = []

    def walk(routes: Any) -> None:
        for one in routes:
            if isinstance(one, APIRoute):
                if "GET" in (one.methods or ()):
                    found.append(one.path)
            elif hasattr(one, "routes"):  # pragma: no cover (how a router is held)
                walk(one.routes)

    walk(app.routes)
    if len(found) < 100:
        paths = app.openapi()["paths"]
        found = [path for path, methods in paths.items() if "get" in methods]
    return [one for one in found if one.startswith("/api/")]


def _all_filed(client: TestClient, library: Library, person: str, site: str, name: str) -> None:
    """A row of the person or the Site in every table a screen names one from."""
    under, track = _username(client, site, f"{name}-handle"), new_id()
    _attribute(client, library.shared, under)
    write(
        db_path(client),
        [
            ("UPDATE usernames SET person_id = ? WHERE id = ?", (person, under)),
            (
                "INSERT INTO people_aliases (id, person_id, alias, added_at) VALUES (?, ?, ?, 0)",
                (new_id(), person, f"{name} alias"),
            ),
            (
                "INSERT INTO site_aliases (id, site_id, alias, added_at) VALUES (?, ?, ?, 0)",
                (new_id(), site, f"{name} alias"),
            ),
            (
                "INSERT INTO people_links (id, person_id, url, site_id, created_at)"
                " VALUES (?, ?, 'https://example.com/a', ?, 0)",
                (new_id(), person, site),
            ),
            (
                "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES (?, ?, 0)",
                (library.folder, person),
            ),
            (
                "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
                " created_at, person_id, attribution, attributed_at)"
                " VALUES (?, ?, 0, 1, 1, 1.0, 0, ?, 'matched', 1)",
                (track, library.shared, person),
            ),
            (
                "INSERT INTO face_asset_people (asset_id, person_id, created_at) VALUES (?, ?, 0)",
                (library.shared, person),
            ),
            (
                "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality,"
                " origin, recognizer, created_at) VALUES (?, ?, 'd', x'00', 1.0, 'added', 'r', 0)",
                (new_id(), person),
            ),
            (
                "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, created_at)"
                " VALUES (?, ?, ?, x'00', 1)",
                (new_id(), library.shared, person),
            ),
            (
                "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at)"
                " VALUES (?, ?, 1)",
                (library.private, person),
            ),
            (
                "INSERT INTO watermark_reads (asset_id, text, site, confidence, read_at, site_id)"
                " VALUES (?, 'x', 'letters', 1.0, 1, ?)",
                (library.shared, site),
            ),
            (
                "INSERT INTO downloads (id, url, url_hash, created_at, site, site_id, person_id,"
                " asset_id) VALUES (?, 'https://example.com/b', 'h', 1, 'letters', ?, ?, ?)",
                (new_id(), site, person, library.shared),
            ),
        ],
    )


@pytest.mark.integration
@pytest.mark.parametrize("kind", [PERSON, SITE])
def test_from_the_press_on_no_read_of_the_app_names_what_is_going(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Every read, by every id there is, before the press and after it: a guest's too."""
    guest = sign_in(client, "guest")
    as_guest = (dict(client.cookies), dict(client.headers))
    sign_in(client)
    as_admin = (dict(client.cookies), dict(client.headers))
    person, site = make_person(client, f"{NAME} P"), _make_site(client, f"{NAME} S")
    child = _make_site(client, "alphasite")
    assert assign(client, [library.shared, library.private], [person]).status_code == 200
    _all_filed(client, library, person, site, NAME)
    write(db_path(client), [("UPDATE sites SET parent_id = ? WHERE id = ?", (site, child))])
    for file in (library.shared, library.private):
        share(client, file, guest)
    group = str(client.post("/api/sharing/groups", json={"name": "Zebrafinch"}).json()["id"])
    client.put(f"/api/sharing/groups/{group}/members", json={"user_ids": [guest]})
    for kind_of, thing in (("person", person), ("site", site)):
        given = {"group_id": group, "object_type": kind_of, "object_id": thing, "effect": "share"}
        assert client.put("/api/sharing/groups/grants", json=given).status_code == 200
    grant_on(client, "person", person, guest)
    grant_on(client, "site", site, guest)
    ids = {
        "asset_id": library.shared,
        "person_id": person,
        "site_id": site,
        "folder_id": library.folder,
        "root_id": library.root,
        "user_id": guest,
        "group_id": group,
        "name": NAME,
    }
    going, said_name = (person, f"{NAME} P") if kind == PERSON else (site, f"{NAME} S")

    def named(role: tuple[dict[str, str], dict[str, str]]) -> set[str]:
        client.cookies.clear()
        client.cookies.update(role[0])
        client.headers.update(role[1])
        reads = {**_reads(client, ids), **_reads(client, {**ids, "site_id": child}, of="{site_id}")}
        return {
            route
            for route, text in reads.items()
            if not _RECORDS.search(route) and (said_name in text or going in text)
        }

    before = named(as_admin)
    assert {_IN_A_GROUP, _BY_GROUP, "/api/usernames"} <= before and named(as_guest)
    named(as_admin)
    monkeypatch.setattr(deleting, "MOST_WHILE_WAITING", 0)
    handed: list[str] = []

    async def held(_queue: object, kind: str, *, by: str | None) -> None:
        handed.append(kind)

    # The task is held back, so the delete stays under way while the screens are asked.
    monkeypatch.setattr(deleting_task, "start", held)
    client.headers.update(as_admin[1])
    client.cookies.clear()
    client.cookies.update(as_admin[0])
    at = "people" if kind == PERSON else "sites"

    assert client.delete(f"/api/{at}/{going}").status_code == 204

    assert handed == [kind]
    assert read(db_path(client), "SELECT COUNT(*) AS n FROM merging")[0]["n"] == (
        1 if kind == PERSON else 2
    )
    assert client.delete(f"/api/{at}/{going}").status_code == 404
    assert named(as_admin) == set()
    assert named(as_guest) == set()
    (line,) = read(db_path(client), _DELETED)
    assert json.loads(str(line["payload"]))["was_on" if kind == PERSON else "filed"] > 0


@pytest.mark.integration
@pytest.mark.parametrize("kind", [PERSON, SITE])
def test_a_small_delete_is_finished_as_the_press_waits_with_no_task(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    sign_in(client)
    started: list[str] = []

    async def held(_queue: object, kind: str, *, by: str | None) -> None:
        started.append(kind)

    monkeypatch.setattr(deleting_task, "start", held)
    if kind == PERSON:
        going = make_person(client, NAME)
        assert assign(client, [library.shared], [going]).status_code == 200
    else:
        going = _make_site(client, NAME)
        _attribute(client, library.shared, _username(client, going, "bryn"))
    assert client.delete(f"/api/{_TABLE[kind]}/{going}").status_code == 204
    table = _TABLE[kind]
    assert read(db_path(client), f"SELECT id FROM {table} WHERE id = ?", (going,)) == []  # noqa: S608
    assert read(db_path(client), "SELECT losing_id FROM merging") == []
    assert started == []


@pytest.mark.integration
async def test_what_a_press_waits_for_is_few_files_and_no_waiting_move(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = await some_files(temp_db, deleting.MOST_WHILE_WAITING + 1)
    for kind in (PERSON, SITE):
        few = await _filed(temp_db, kind, "few", files[1:])
        many = await _filed(temp_db, kind, "many", files)
        assert await deleting.small(temp_db, kind, few)
        assert not await deleting.small(temp_db, kind, many)
        if kind == SITE:
            await temp_db.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (many, few))
            assert not await deleting.small(temp_db, kind, many)
    monkeypatch.setattr(deleting, "MOST_OTHER_ROWS", -1)
    assert not await deleting.small(temp_db, kind, few)
    monkeypatch.undo()
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO visibility_move (kind, object_id, seq, after, waits)"
            " VALUES ('site', ?, 1, 0, 1)",
            (few,),
        )
        await connection.commit()
        assert not await deleting.small(temp_db, kind, few)
        await connection.execute("DELETE FROM visibility_move")


@pytest.mark.integration
async def test_a_service_delete_of_nothing_there_does_nothing(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    service = PeopleService(temp_db, access)
    assert not await service.delete_person(admin, new_id())
    assert not await service.delete_site(admin, new_id())
    assert await people_named(temp_db, NAME) == []
    assert await merging.deleting(temp_db, PERSON) == []
