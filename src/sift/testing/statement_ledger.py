# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterator, MutableMapping
from contextlib import AbstractContextManager, AsyncExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from sift.kernel import workbench
from sift.kernel.access import Repository, visibility_refill
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.content.backlog import BUILD_TASK
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.db_base import DATABASE_FILENAME
from sift.kernel.db_writer import PagePacer
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.log import root_handed_back
from sift.kernel.wiring import DATABASE, QUEUE, part_of_app
from sift.main import create_app
from sift.slices.auth.tuning import SESSION_TOUCH_INTERVAL_SECONDS
from sift.slices.messages.jobs import ASKING_TASK
from sift.testing import statement_asks, statement_passes, statement_selection, statement_steps
from sift.testing.auth import TEST_PIN, establish_session, give_pin
from sift.testing.authz import _conditions
from sift.testing.fixture_library import FixtureLibrary, fixture_library, questions
from sift.testing.library import seed_claim
from sift.testing.statement_plans import walked_by
from sift.wiring import lifespan

SIZES = (20_000, 80_000)
SEED = 7

RISE_SHARE = 0.10
RISE_SLACK = 200

HELD_GROWTH = 1.5

SUBJECTS = {
    "page": HELD_GROWTH,
    "file": 4.4,
    "person": 4.4,
    "folder": 4.4,
    "photo_set": 6.8,
    "library": 4.4,
    "viewer": 4.4,
}

VIEWER_ROWS = SIZES[1] / SIZES[0]

RECORD = Path(__file__).resolve().parents[3] / "tests" / "gates" / "data" / "statement_ledger.json"

SWEEP = "db.sweep"

_PASSWORD = "fixture-ledger"

_DURING: ContextVar[str | None] = ContextVar("statement_ledger_during", default=None)

_LABEL_HEADER = "x-statement-ledger"


@dataclass
class Seen:
    stage: str
    steps: int = 0
    count: int = 0
    requests: set[str] = field(default_factory=set)
    sql: str = ""
    params: Any = ()
    scans: list[str] = field(default_factory=list)


@dataclass
class Walk:
    seen: dict[str, Seen]
    statuses: dict[str, int]
    library: FixtureLibrary


BOOT = "boot"


class _Heard(list[StatementRun]):
    def __init__(self) -> None:
        super().__init__()
        self.by_request: list[tuple[str, StatementRun]] = []
        self.ready = False

    def append(self, run: StatementRun) -> None:
        during = _DURING.get()
        if during is not None and not (during == BOOT and self.ready):
            self.by_request.append((during, run))


class _ReadySpy:
    def __init__(self, log: Any, heard: _Heard) -> None:
        self._log = log
        self._heard = heard

    def info(self, event: str, *args: Any, **fields: Any) -> Any:
        if event == "boot.ready":
            self._heard.ready = True
        return self._log.info(event, *args, **fields)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._log, name)


class _Labelled:
    def __init__(self, app: Callable[..., Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        label = BOOT if scope["type"] == "lifespan" else None
        if scope["type"] == "http":
            for name, value in scope["headers"]:
                if name.decode("latin-1") == _LABEL_HEADER:
                    label = value.decode("latin-1")
        token = _DURING.set(label)
        try:
            await self.app(scope, receive, send)
        finally:
            _DURING.reset(token)


@dataclass(frozen=True)
class Ask:
    who: str
    label: str
    method: str
    path: str
    body: dict[str, Any] | None = None


@dataclass(frozen=True)
class Named:
    folder: str
    person: str
    tag: str
    photo_set: str
    unscanned: str
    claim: str


OWN_TAG_EVERY = 8
_OWN_TAGGED = (
    ("SELECT id FROM people ORDER BY id", "INSERT INTO person_tags VALUES (?, ?, 0)"),
    ("SELECT id FROM sites ORDER BY id", "INSERT INTO site_tags VALUES (?, ?, 0)"),
    ("SELECT id FROM collections ORDER BY id", "INSERT INTO collection_tags VALUES (?, ?, 0)"),
    ("SELECT id FROM photo_sets ORDER BY id", "INSERT INTO photo_set_tags VALUES (?, ?, 0)"),
)
_ONE_FOLDER = """
SELECT f.name FROM folders f
 WHERE NOT EXISTS (SELECT 1 FROM folders o WHERE o.id <> f.id AND instr(o.name, f.name) > 0)
 ORDER BY (SELECT COUNT(*) FROM asset_locations l WHERE l.folder_id = f.id) DESC, f.id
 LIMIT 1
"""
_NAME_OF = {
    "person": "SELECT name FROM people WHERE id = ?",
    "tag": "SELECT name FROM tags WHERE id = ?",
    "photo_set": "SELECT name FROM photo_sets WHERE id = ?",
}
_UNSCANNED = (
    "SELECT a.id FROM assets a WHERE NOT EXISTS"
    " (SELECT 1 FROM face_scans f WHERE f.asset_id = a.id) ORDER BY a.id LIMIT 1"
)


CLAIM = "01HX0000000000000000000C01"
_GROUPS = ("01HX0000000000000000000G01", "01HX0000000000000000000G02")
_UNDER = (
    "SELECT DISTINCT l.asset_id FROM folder_ancestry an"
    " JOIN asset_locations l ON l.folder_id = an.folder_id"
    " WHERE an.ancestor_id = ? ORDER BY l.asset_id LIMIT 3"
)
_A_GROUP = (
    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
    " VALUES (?, 'open', X'0000803F', ?, 0, 0)"
)
_A_SCAN = (
    "INSERT INTO face_scans (asset_id, status, depth, coverage, frames_sampled, track_count,"
    " identified_count, detector, recognizer, settings_digest, scanned_at)"
    " VALUES (?, 'none_identified', 'fast', 1.0, 1, 1, 0, 'fixture', 'fixture', 'fixture', 0)"
    " ON CONFLICT(asset_id) DO NOTHING"
)
_A_FACE = (
    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, pile_id,"
    " created_at) VALUES (?, ?, 0, 0, 1, 0.8, ?, 0)"
)


def _faces_under(connection: sqlite3.Connection, lib: FixtureLibrary) -> None:
    files = [row[0] for row in connection.execute(_UNDER, (lib.folder,))]
    assert len(files) == 3, "the walk's folder holds fewer than three files"
    first, second = _GROUPS
    connection.executemany(_A_GROUP, [(first, 2), (second, 1)])
    connection.executemany(_A_SCAN, [(one,) for one in files])
    connection.executemany(
        _A_FACE,
        [
            (f"01HX0000000000000000000F0{n}", one, pile)
            for n, (one, pile) in enumerate(zip(files, (first, first, second), strict=True))
        ],
    )


def named(db_path: Path, lib: FixtureLibrary) -> Named:
    connection = sqlite3.connect(db_path)
    try:
        with connection:
            for listed, insert in _OWN_TAGGED:
                ids = [row[0] for row in connection.execute(listed)]
                connection.executemany(insert, [(one, lib.tag) for one in ids[::OWN_TAG_EVERY]])
            _faces_under(connection, lib)
        asked = {"person": lib.person, "tag": lib.tag, "photo_set": lib.photo_set}
        names = {
            kind: quote(str(connection.execute(sql, (asked[kind],)).fetchone()[0]))
            for kind, sql in _NAME_OF.items()
        }
        folder = quote(str(connection.execute(_ONE_FOLDER).fetchone()[0]))
        unscanned = str(connection.execute(_UNSCANNED).fetchone()[0])
    finally:
        connection.close()
    seed_claim(db_path, CLAIM, folder_id=lib.folder)
    return Named(folder=folder, unscanned=unscanned, claim=CLAIM, **names)


def _everyones_reads(lib: FixtureLibrary, who: str, names: Named) -> dict[str, str]:
    asset, video = (lib.guest_asset, lib.guest_video) if who == "guest" else (lib.asset, lib.video)
    return {
        "GET /api/auth/me": "/api/auth/me",
        "GET /api/messages/unread": "/api/messages/unread",
        "GET /api/messages": "/api/messages?offset=0&limit=5",
        "GET /api/settings": "/api/settings",
        "GET /api/settings/interface": "/api/settings/interface",
        "GET /api/vault": "/api/vault",
        "GET /api/semantic/available": "/api/semantic/available",
        "GET /api/jobs": "/api/jobs?limit=50&offset=0",
        "GET /api/downloads/glance": "/api/downloads/glance",
        "GET /api/site-connections": "/api/site-connections",
        "GET /api/library/folders": "/api/library/folders",
        "GET /api/library/roots": "/api/library/roots",
        "GET /api/insights/recaps": "/api/insights/recaps",
        **_walls(lib),
        "GET /api/people": "/api/people?prefix=&anywhere=true&sort=largest&limit=60&offset=0",
        "GET /api/tags": "/api/tags?prefix=&anywhere=true&sort=largest&limit=60&offset=0",
        "GET /api/sites": "/api/sites?prefix=&anywhere=true&sort=largest&limit=60&offset=0",
        "GET /api/collections": (
            "/api/collections?prefix=&anywhere=true&sort=largest&limit=60&offset=0"
        ),
        "GET /api/photo-sets": (
            "/api/photo-sets?prefix=&anywhere=true&limit=24&offset=0&sort=largest"
        ),
        "GET /api/songs": "/api/songs?prefix=&anywhere=true&limit=16&offset=0&sort=largest",
        "GET /api/people/{id}": f"/api/people/{lib.person}",
        "GET /api/related/person/{id}": f"/api/related/person/{lib.person}",
        "GET /api/related/site/{id}": f"/api/related/site/{lib.site}",
        "GET /api/related/tag/{id}": f"/api/related/tag/{lib.tag}",
        "GET /api/related/collection/{id}": f"/api/related/collection/{lib.collection}",
        "GET /api/related/photo_set/{id}": f"/api/related/photo_set/{lib.photo_set}",
        "GET /api/related/song/{id}": f"/api/related/song/{lib.song}",
        "GET /api/insights": "/api/insights?period=day",
        "GET /api/downloads": "/api/downloads?limit=50&offset=0&show=all&sort=newest",
        **_file_reads(asset, video),
        **_facet_reads(lib),
        **_searched_facets(lib, names),
        **_tag_walls(lib),
    }


def _tag_walls(lib: FixtureLibrary) -> dict[str, str]:
    page = f"tag={lib.tag}&sort=largest&limit=60&offset=0"
    return {
        "GET /api/people tag": f"/api/people?{page}",
        "GET /api/sites tag": f"/api/sites?{page}",
        "GET /api/collections tag": f"/api/collections?{page}",
        "GET /api/photo-sets tag": f"/api/photo-sets?{page}",
    }


def _searched_facets(lib: FixtureLibrary, names: Named) -> dict[str, str]:
    reads = {
        "GET /api/assets/facets match in": f"/api/assets/facets?facet=folder&match={names.folder}",
        "GET /api/assets/facets match in video": (
            f"/api/assets/facets?facet=folder&match={names.folder}&media=video"
        ),
        "GET /api/people/facets match tags": f"/api/people/facets?facet=tags&match={names.tag}",
    }
    for facet, typed in (
        ("people", names.person),
        ("photo_sets", names.photo_set),
        ("tags", names.tag),
    ):
        asked = f"/api/assets/facets?facet={facet}&match={typed}"
        reads[f"GET /api/assets/facets match {facet}"] = asked
        reads[f"GET /api/assets/facets match {facet} video"] = f"{asked}&media=video"
        reads[f"GET /api/assets/facets match {facet} person"] = f"{asked}&people={lib.person}"
    return reads


def _file_reads(asset: str, video: str) -> dict[str, str]:
    return {
        "GET /api/assets/{id}": f"/api/assets/{asset}",
        "GET /api/assets/{id}/people": f"/api/assets/{asset}/people",
        "GET /api/assets/{id}/filings": f"/api/assets/{asset}/filings",
        "GET /api/assets/{id}/tags": f"/api/assets/{asset}/tags",
        "GET /api/assets/{id}/organize": f"/api/assets/{asset}/organize",
        "GET /api/assets/{id}/faces": f"/api/assets/{asset}/faces",
        "GET /api/assets/{id}/same-music": f"/api/assets/{video}/same-music",
        "GET /api/assets/{id}/replays": f"/api/assets/{video}/replays",
        "GET /api/collections?asset=": f"/api/collections?asset={asset}",
        "GET /api/photo-sets?asset=": f"/api/photo-sets?asset={asset}",
        "GET /api/songs?asset=": f"/api/songs?asset={video}",
    }


def _facet_reads(lib: FixtureLibrary) -> dict[str, str]:
    reads = {
        f"GET /api/assets/facets {facet}": f"/api/assets/facets?facet={facet}"
        for facet in (
            "media",
            "rating",
            "tags",
            "people",
            "sites",
            "collections",
            "photo_sets",
            "sharing",
        )
    }
    for page, facets, wall in (
        ("opening", ("media", "tags", "people", "in", "rating"), ""),
        ("next", ("fav", "o_count", "viewed", "loops", "resolution"), ""),
        ("sharing", ("sharing", "enrichment", "left_out", "released", "network"), ""),
        ("username", ("media", "tags", "people", "in", "rating"), f"&username={lib.username}"),
    ):
        asked = "&".join(f"facet={facet}" for facet in facets)
        reads[f"GET /api/assets/facets/columns {page}"] = (
            f"/api/assets/facets/columns?{asked}{wall}&limit=200"
        )
    return reads


def _walls(lib: FixtureLibrary) -> dict[str, str]:
    return {
        "GET /api/assets newest": "/api/assets?sort=newest&limit=100&offset=0",
        "GET /api/assets by name": "/api/assets?sort=name_az&limit=100&offset=0",
        "GET /api/assets shuffled": "/api/assets?sort=random&seed=3&limit=60&offset=0",
        "GET /api/assets videos": "/api/assets?sort=newest&media=video&limit=60&offset=0",
        "GET /api/assets favorites": "/api/assets?fav=yes&sort=newest&limit=100&offset=0",
        "GET /api/assets recent": "/api/assets?viewed=yes&sort=viewed&limit=100&offset=0",
        "GET /api/assets hidden": "/api/assets?hidden=true&sort=newest&limit=100&offset=0",
        "GET /api/assets shared": "/api/assets?sharing=shared&sort=newest&limit=100&offset=0",
        "GET /api/assets restricted": (
            "/api/assets?sharing=restricted&sort=newest&limit=100&offset=0"
        ),
        "GET /api/assets not shared": "/api/assets?sharing=none&sort=newest&limit=100&offset=0",
        "GET /api/assets not rated": "/api/assets?rating=none&sort=newest&limit=100&offset=0",
        "GET /api/assets person": f"/api/assets?people={lib.person}&sort=newest&limit=100&offset=0",
        "GET /api/assets small person": (
            f"/api/assets?people={lib.small_person}&sort=newest&limit=100&offset=0"
        ),
        "GET /api/assets tag": f"/api/assets?tags={lib.tag}&sort=newest&limit=100&offset=0",
        "GET /api/assets username": (
            f"/api/assets?username={lib.username}&sort=newest&limit=100&offset=0"
        ),
        "GET /api/assets folder": (
            f"/api/assets?in={lib.folder}&depth=direct&sort=newest&limit=100&offset=0"
        ),
        "GET /api/assets photo set": (
            f"/api/assets?photo_sets={lib.photo_set}&sort=newest&limit=100&offset=0"
        ),
        "GET /api/assets collection": (
            f"/api/assets?collections={lib.collection}&sort=newest&limit=100&offset=0"
        ),
    }


def _admins_reads(lib: FixtureLibrary, names: Named) -> dict[str, str]:
    return {
        "GET /api/library/folders/facts": "/api/library/folders/facts",
        "GET /api/library/folders/facts?parent=": f"/api/library/folders/facts?parent={lib.folder}",
        "GET /api/library/folders/{id}": f"/api/library/folders/{lib.folder}",
        "GET /api/library/folders/{id}/properties": f"/api/library/folders/{lib.folder}/properties",
        "GET /api/assets/{id}/faces unscanned": f"/api/assets/{names.unscanned}/faces",
        "GET /api/workbench": "/api/workbench",
        "GET /api/faces/to-check": "/api/faces/to-check?limit=24&offset=0&show=waiting",
        "GET /api/faces/identified/people": "/api/faces/identified/people?limit=24&offset=0",
        "GET /api/dedup/groups": "/api/dedup/groups",
        "GET /api/dedup/carry": "/api/dedup/carry",
        "GET /api/suggestions": "/api/suggestions?limit=40&offset=0",
        "GET /api/suggestions/filenames": "/api/suggestions/filenames?limit=24&offset=0",
        "GET /api/suggestions/{id}/odd": f"/api/suggestions/{names.claim}/odd?limit=24&offset=0",
        "GET /api/library/quarantine": "/api/library/quarantine",
        "GET /api/tasks": "/api/tasks",
        "GET /api/ledger": "/api/ledger?limit=50&offset=0",
        "GET /api/auth/users": "/api/auth/users",
        "GET /api/insights/path": "/api/insights/path",
        "GET /api/music/lookup": "/api/music/lookup",
        "GET /api/tidy": "/api/tidy",
        "GET /api/semantic/status": "/api/semantic/status",
        "GET /api/stash-boxes": "/api/stash-boxes",
    }


def screens(lib: FixtureLibrary, names: Named) -> list[Ask]:
    asks = [
        Ask(who, label, "GET", path)
        for who in ("admin", "guest")
        for label, path in _everyones_reads(lib, who, names).items()
    ]
    asks += [Ask("admin", label, "GET", path) for label, path in _admins_reads(lib, names).items()]
    asks += _reads(statement_asks.reads(lib, _typed(names)))
    asks += presses(lib)
    return asks


def _reads(reads: list[statement_asks.Read]) -> list[Ask]:
    return [Ask(who, label, "GET", path) for who, label, path in reads]


def _typed(names: Named) -> dict[str, str]:
    return {**asdict(names), "pile": _GROUPS[0]}


def presses(lib: FixtureLibrary) -> list[Ask]:
    files = list(lib.press_files)
    one = files[0]
    gone = files[-2:]
    return [
        Ask("admin", "POST /api/assets/favorite", "POST", "/api/assets/favorite",
            {"asset_ids": files, "favorite": True}),
        Ask("admin", "POST /api/assets/favorite", "POST", "/api/assets/favorite",
            {"asset_ids": files, "favorite": False}),
        Ask("admin", "POST /api/assets/rating", "POST", "/api/assets/rating",
            {"asset_ids": files, "rating": 3}),
        Ask("admin", "PUT /api/assets/{id}/rating", "PUT", f"/api/assets/{one}/rating",
            {"rating": 4}),
        Ask("admin", "POST /api/assets/tags", "POST", "/api/assets/tags",
            {"asset_ids": files, "tag_ids": [lib.tag], "add": True}),
        Ask("admin", "POST /api/assets/tags", "POST", "/api/assets/tags",
            {"asset_ids": files, "tag_ids": [lib.tag], "add": False}),
        Ask("admin", "POST /api/vault/unlock", "POST", "/api/vault/unlock", {"pin": TEST_PIN}),
        Ask("admin", "POST /api/assets/vault", "POST", "/api/assets/vault",
            {"asset_ids": files[:3], "vault": True}),
        Ask("admin", "POST /api/assets/vault", "POST", "/api/assets/vault",
            {"asset_ids": files[:3], "vault": False}),
        Ask("admin", "PUT /api/tags/{id}", "PUT", f"/api/tags/{lib.tag}", {"name": "tag renamed"}),
        Ask("admin", "PUT /api/sharing", "PUT", "/api/sharing",
            {"object_type": "folder", "object_id": lib.folder,
             "subject_user_id": lib.guests[1], "effect": "share"}),
        Ask("admin", "POST /api/assets/move", "POST", "/api/assets/move",
            {"asset_ids": files[:2], "folder_id": lib.folder}),
        Ask("admin", "POST /api/people/merge", "POST", "/api/people/merge",
            {"into": lib.small_person, "people": [lib.merged_person, lib.small_person]}),
        Ask("admin", "POST /api/assets/delete/check", "POST", "/api/assets/delete/check",
            {"asset_ids": gone}),
        Ask("admin", "POST /api/assets/delete", "POST", "/api/assets/delete",
            {"asset_ids": gone, "mode": "sift"}),
        Ask("admin", "PUT /api/sharing/selection", "PUT", "/api/sharing/selection",
            {"things": [{"object_type": "item", "object_id": file} for file in files[:3]],
             "subject_user_id": lib.guests[1], "effect": "share"}),
        Ask("admin", "POST /api/sharing/selection/revoke", "POST",
            "/api/sharing/selection/revoke",
            {"things": [{"object_type": "item", "object_id": file} for file in files[:3]],
             "subject_user_id": lib.guests[1], "effect": "share"}),
        *(Ask("admin", f"PUT /api/{kind}/{{id}}/vault", "PUT", f"/api/{kind}/{one}/vault",
              {"vault": hidden})
          for kind, one in _hidden_whole(lib) for hidden in (True, False)),
        *(Ask("admin", "PATCH /api/library/roots/{id}", "PATCH", f"/api/library/roots/{lib.root}",
              {"vault": hidden})
          for hidden in (True, False)),
    ]  # fmt: skip


def _hidden_whole(lib: FixtureLibrary) -> tuple[tuple[str, str], ...]:
    return (
        ("folders", lib.folder), ("tags", lib.tag),
        ("people", lib.person), ("collections", lib.collection), ("sites", lib.site),
        ("photo-sets", lib.photo_set), ("songs", lib.song),
    )  # fmt: skip


@contextmanager
def _hearing() -> Iterator[_Heard]:
    budget = statement_budget()
    heard = _Heard()
    budget.heard = heard
    try:
        yield heard
    finally:
        budget.heard = None


async def _nothing_left_behind(database: Database) -> None:
    async with asyncio.timeout(BEHIND_SECONDS):
        await database.after_boot_settled()
        await database.left_behind()


async def _settled(db_path: Path) -> None:
    database = Database(db_path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        while await visibility_refill.next_page(database, visibility_refill.Paced.largest()):
            pass
        await _nothing_left_behind(database)
    finally:
        await database.close()


_HELD = PagePacer.held


def as_if_quick(pacer: PagePacer, _held_ms: float, *, carried: int | None = None) -> None:
    _HELD(pacer, 0.0, carried=carried)


def walk(
    files: int, seed: int = SEED, directory: Path | None = None, viewer_rows: float = 1.0
) -> Walk:
    with tempfile.TemporaryDirectory(prefix="sift-ledger-", ignore_cleanup_errors=True) as scratch:
        where = directory or Path(scratch)
        db_path = where / "data" / DATABASE_FILENAME
        db_path.parent.mkdir(parents=True, exist_ok=True)
        lib = asyncio.run(fixture_library(files, seed, db_path, viewer_rows))
        statement_asks.seed(db_path, lib)
        asyncio.run(_settled(db_path))
        names = named(db_path, lib)
        with (
            root_handed_back(),
            _hearing() as heard,
            _conditions(where),
            pytest.MonkeyPatch.context() as patch,
        ):
            patch.setattr(lifespan, "log", _ReadySpy(lifespan.log, heard))
            patch.setattr(visibility_refill, "PACED", visibility_refill.Paced.largest)
            patch.setattr(PagePacer, "held", as_if_quick)
            app = create_app()
            with TestClient(_Labelled(app)) as client:
                assert client.portal is not None
                client.portal.call(_counted_behind_start, app)
                held = time.time()
                patch.setattr(part_of_app(app, QUEUE), "_clock", lambda: held)
                who = _sign_in(db_path, lib)
                client.portal.call(_seen_an_interval_ago, app)
                give_pin(db_path, lib.admin)
                statuses = _answered(client, who, screens(lib, names))
                client.portal.call(statement_steps.a_weighed_run, app, _asked_for)
                client.portal.call(
                    statement_steps.what_no_ask_reaches, app, lib, where / "data", _asked_for
                )
                asyncio.run(_ask_the_probe(where, lib))
                statement_passes.faces_can_run(app, patch)
                faces = _reads(statement_asks.faces(lib, _typed(names)))
                statuses |= _answered(client, who, faces)
                if viewer_rows == 1.0:

                    def ask(*asked: Any) -> Any:
                        return _answer(client, who, Ask(*asked))

                    statement_selection.run(client, app, lib, ask, _in_a_pass)
                    client.portal.call(
                        statement_passes.run, app, lib, where / "library", _in_a_pass
                    )
                client.portal.call(_behind_done)
        seen = _tallied(heard.by_request)
        planned = walked_by(db_path, [(one.sql, one.params) for one in seen.values()])
        for one, tables in zip(seen.values(), planned, strict=True):
            one.scans = tables
        return Walk(seen, statuses, lib)


def _answer(client: TestClient, who: dict[str, tuple[str, str]], ask: Ask) -> Any:
    cookie, csrf = who[ask.who]
    headers = {
        _LABEL_HEADER: f"{ask.who} {ask.label}",
        "cookie": f"{SESSION_COOKIE_NAME}={cookie}",
        CSRF_HEADER_NAME: csrf,
    }
    return client.request(ask.method, ask.path, json=ask.body, headers=headers)


def _answered(
    client: TestClient, who: dict[str, tuple[str, str]], asks: list[Ask]
) -> dict[str, int]:
    assert client.portal is not None
    statuses = {}
    for ask in asks:
        statuses[f"{ask.who} {ask.label}"] = _answer(client, who, ask).status_code
        client.portal.call(_behind_done)
    return statuses


_BEHIND_START = frozenset({"db.statistics_owed", "boot.after_ready"})

_SCHEMA_READ = "SELECT count(*) FROM sqlite_schema"


async def _counted_behind_start(app: Any) -> None:
    behind = [task for task in asyncio.all_tasks() if task.get_name() in _BEHIND_START]
    await asyncio.gather(*behind, return_exceptions=True)
    database = part_of_app(app, DATABASE)
    await _nothing_left_behind(database)
    async with AsyncExitStack() as borrowed:
        for _ in range(database.readers):
            reader = await borrowed.enter_async_context(database.read())
            await reader.execute_fetchall(_SCHEMA_READ)
    async with database.write() as writer:
        await writer.execute_fetchall(_SCHEMA_READ)


_BEHIND_ANSWER = frozenset(
    {visibility_refill.PAGES_TASK, workbench.SURVEY_TASK, ASKING_TASK, BUILD_TASK}
)
BEHIND_SECONDS = 300.0


def _is_behind(task: asyncio.Task[Any]) -> bool:
    if task is asyncio.current_task():
        return False
    label = task.get_context().get(_DURING)
    return label not in (None, BOOT) or task.get_name() in _BEHIND_ANSWER


async def _behind_done() -> None:
    ends = time.monotonic() + BEHIND_SECONDS
    while behind := [task for task in asyncio.all_tasks() if _is_behind(task)]:
        await asyncio.wait(behind, timeout=max(0.0, ends - time.monotonic()))
        if time.monotonic() >= ends:
            running = sorted(f"{t.get_name()} ({t.get_coro()!r})" for t in behind if not t.done())
            raise AssertionError(f"still running behind an answer: {', '.join(running)}")


@contextmanager
def _asked_for(label: str) -> Iterator[None]:
    token = _DURING.set(label)
    try:
        yield
    finally:
        _DURING.reset(token)


IN_A_PASS = "@pass"
_A_PASS = "pass "


def _in_a_pass(kind: str) -> AbstractContextManager[None]:
    return _asked_for(_A_PASS + kind)


async def _ask_the_probe(where: Path, lib: FixtureLibrary) -> None:
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        settings = Settings(data_dir=where / "data", cache_dir=where / "cache")
        access = Repository(database, ContentStore(database, settings))
        for name, question in (await questions(database, access, lib)).items():
            with _asked_for(f"probe {name}"):
                await question()
    finally:
        await database.close()


_LAST_SEEN_BEFORE = "UPDATE sessions SET last_seen_at = last_seen_at - ?"


async def _seen_an_interval_ago(app: Any) -> None:
    database = part_of_app(app, DATABASE)
    await database.execute(_LAST_SEEN_BEFORE, (SESSION_TOUCH_INTERVAL_SECONDS,))


def _sign_in(db_path: Path, lib: FixtureLibrary) -> dict[str, tuple[str, str]]:
    sessions = {}
    for who, role, username in (
        ("admin", "admin", "fixture-admin"),
        ("guest", "guest", "fixture-guest-0"),
    ):
        _user, token, csrf = establish_session(
            db_path, role=role, username=username, password=_PASSWORD
        )
        sessions[who] = (token, csrf)
    return sessions


def _tallied(runs: list[tuple[str, StatementRun]]) -> dict[str, Seen]:
    seen: dict[str, Seen] = {}
    per_request: dict[tuple[str, str], int] = {}
    for during, run in runs:
        name = run.name + IN_A_PASS if during.startswith(_A_PASS) else run.name
        one = seen.setdefault(name, Seen(stage=run.stage))
        one.requests.add(during)
        if run.steps >= one.steps:
            one.steps, one.sql, one.params = run.steps, run.sql, run.params
        key = (during, name)
        per_request[key] = per_request.get(key, 0) + 1
        one.count = max(one.count, per_request[key])
    return seen


def version() -> str:
    return sqlite3.sqlite_version


def read_record(path: Path = RECORD) -> dict[str, Any]:
    if not path.exists():
        return {}
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def priced() -> set[str]:
    return {name.removesuffix(IN_A_PASS) for block in read_record().values() for name in block}


def write_record(record: dict[str, Any], path: Path = RECORD) -> None:
    ordered = {v: dict(sorted(names.items())) for v, names in sorted(record.items())}
    path.write_text(
        json.dumps(ordered, indent=1, sort_keys=False) + "\n", encoding="utf-8", newline="\n"
    )


def entry(small: Seen | None, large: Seen | None) -> dict[str, Any]:
    either = large or small
    assert either is not None
    sizes = {}
    if small is not None:
        sizes[str(SIZES[0])] = small.steps
    if large is not None:
        sizes[str(SIZES[1])] = large.steps
    found: dict[str, Any] = {
        "stage": either.stage,
        "steps": sizes,
    }
    walked = sorted({table for s in (small, large) if s is not None for table in s.scans})
    if walked:
        found["scans"] = walked
    return found


def _boot_only(name: str, walks: dict[int, dict[str, Seen]]) -> bool:
    return _requests(name, walks) == {BOOT}


def unrecorded(recorded: dict[str, Any], walks: dict[int, dict[str, Seen]]) -> list[str]:
    names = {name for seen in walks.values() for name in seen if not _boot_only(name, walks)}
    return [
        f"{name}: a statement the ledger has never seen ({sorted(_requests(name, walks))[0]})."
        f' Record it on purpose: scripts/statement_ledger.py --raise {name} --why "..."'
        for name in sorted(names - set(recorded))
    ]


def rises(recorded: dict[str, Any], walks: dict[int, dict[str, Seen]]) -> list[str]:
    problems = []
    for size, seen in walks.items():
        for name, now in sorted(seen.items()):
            if _boot_only(name, walks):
                continue
            was = recorded.get(name, {}).get("steps", {}).get(str(size))
            if was is not None and now.steps > was * (1 + RISE_SHARE) + RISE_SLACK:
                problems.append(
                    f"{name}: {now.steps:,} steps at {size:,} files against {was:,} recorded"
                    f" ({(now.steps - was) / max(was, 1):+.0%}, {sorted(now.requests)[0]})."
                    f' Make it cheaper, or record the rise: --raise {name} --why "..."'
                )
    return problems


def growth(recorded: dict[str, Any], walks: dict[int, dict[str, Seen]]) -> list[str]:
    problems = []
    small_walk, large_walk = (walks.get(size, {}) for size in SIZES)
    for name in sorted(set(small_walk) & set(large_walk)):
        small, large = small_walk[name], large_walk[name]
        if small.stage == SWEEP or _boot_only(name, walks):
            continue
        kept = recorded.get(name, {})
        allowed = SUBJECTS.get(kept.get("per", "page"), HELD_GROWTH)
        if "per" in kept:
            was = [kept["steps"].get(str(size)) for size in SIZES]
            if None not in was:
                allowed = max(allowed, was[1] / max(was[0], 1) * (1 + RISE_SHARE))
        if large.steps > max(small.steps, 1) * allowed + RISE_SLACK:
            problems.append(
                f"{name}: grows {large.steps / max(small.steps, 1):.1f}x from {SIZES[0]:,} to"
                f" {SIZES[1]:,} files (held: {allowed}x, {sorted(large.requests)[0]}). Bound it"
                " by the page, or name what it is priced by: --raise NAME --per SUBJECT --why"
            )
    return problems


def viewer_priced(
    recorded: dict[str, Any], walks: dict[int, dict[str, Seen]], rowed: dict[str, Seen]
) -> list[str]:
    problems = []
    small_walk, large_walk = (walks.get(size, {}) for size in SIZES)
    for name, kept in sorted(recorded.items()):
        if kept.get("per") != "viewer":
            continue
        small, large, more = small_walk.get(name), large_walk.get(name), rowed.get(name)
        if small is None or large is None or more is None:
            problems.append(f"{name}: priced by the viewer's rows, and not run by all three walks")
            continue
        by_rows = max(more.steps / max(small.steps, 1), 1.0)
        if large.steps > small.steps * by_rows * (1 + RISE_SHARE) + RISE_SLACK:
            problems.append(
                f"{name}: {large.steps:,} steps at {SIZES[1]:,} files, but {more.steps:,} on"
                f" {SIZES[0]:,} files with as many of the viewer's rows: it costs the library."
                " Bound it by the viewer's rows, or price it by what it is"
            )
    return problems


def _requests(name: str, walks: dict[int, dict[str, Seen]]) -> set[str]:
    return set().union(*(seen[name].requests for seen in walks.values() if name in seen))


def scans(recorded: dict[str, Any], walks: dict[int, dict[str, Seen]]) -> list[str]:
    problems = []
    for seen in walks.values():
        for name, one in sorted(seen.items()):
            if one.stage == SWEEP:
                continue
            known = set(recorded.get(name, {}).get("scans", ()))
            new = [table for table in one.scans if table not in known]
            if new and name in recorded:
                problems.append(
                    f"{name}: walks {', '.join(new)} end to end on a request "
                    f"({sorted(one.requests)[0]}). Seek it, or move it to the sweep lane"
                )
    return sorted(set(problems))


@dataclass(frozen=True)
class Raise:
    why: str
    per: str | None = None
    boot: bool = False


def updated(
    block: dict[str, Any], walks: dict[int, dict[str, Seen]], raised: dict[str, Raise]
) -> tuple[dict[str, Any], list[str]]:
    small_walk, large_walk = (walks.get(size, {}) for size in SIZES)
    names = set(small_walk) | set(large_walk)
    found: dict[str, Any] = {}
    refused: list[str] = []
    for name in sorted(names):
        fresh = entry(small_walk.get(name), large_walk.get(name))
        kept = block.get(name)
        allowed = raised.get(name)
        if kept is None:
            if allowed is None and not _boot_only(name, walks):
                refused.append(f"{name}: new; record it with --raise and a reason")
                continue
            found[name] = fresh
        else:
            found[name] = _moved(name, kept, fresh, allowed, refused)
        if allowed is not None:
            found[name]["boot_why" if allowed.boot else "why"] = allowed.why
            if allowed.per is not None:
                found[name]["per"] = allowed.per
    for name in raised:
        if name not in names:
            refused.append(f"{name}: no walk ran it, so there is nothing to record")
    return found, refused


def _moved(
    name: str,
    kept: dict[str, Any],
    fresh: dict[str, Any],
    allowed: Raise | None,
    refused: list[str],
) -> dict[str, Any]:
    moved = dict(kept)
    steps = dict(kept["steps"])
    for size, now in fresh["steps"].items():
        was = steps.get(size)
        if was is None or now < (was - RISE_SLACK) / (1 + RISE_SHARE):
            steps[size] = now
        elif now > was * (1 + RISE_SHARE) + RISE_SLACK:
            if allowed is None:
                refused.append(f"{name}: {now:,} steps at {size} files against {was:,}")
            else:
                steps[size] = now
    moved["steps"] = steps
    walked = set(fresh.get("scans", ()))
    new = walked - set(kept.get("scans", ()))
    if new and allowed is None:
        refused.append(f"{name}: walks {', '.join(sorted(new))} end to end")
        walked -= new
    if walked:
        moved["scans"] = sorted(walked)
    else:
        moved.pop("scans", None)
    return moved


STARTING_WHY = "costs this before the ledger: a debt on the record, not a decision"


def first_block(walks: dict[int, dict[str, Seen]]) -> dict[str, Any]:
    small_walk, large_walk = (walks.get(size, {}) for size in SIZES)
    block: dict[str, Any] = {}
    for name in sorted(set(small_walk) | set(large_walk)):
        small, large = small_walk.get(name), large_walk.get(name)
        found = entry(small, large)
        grows = (
            small is not None
            and large is not None
            and small.stage != SWEEP
            and large.steps > max(small.steps, 1) * HELD_GROWTH + RISE_SLACK
        )
        if grows:
            found["per"] = "library"
        if grows or "scans" in found:
            found["why"] = STARTING_WHY
        block[name] = found
    return block


def boot_scans(recorded: dict[str, Any], walks: dict[int, dict[str, Seen]]) -> list[str]:
    problems = []
    for size, seen in walks.items():
        for name, one in sorted(seen.items()):
            if BOOT in one.requests and one.scans and "boot_why" not in recorded.get(name, {}):
                problems.append(
                    f"{name}: walks {', '.join(one.scans)} before boot.ready at {size:,} files."
                    " Run it after ready, or record why it may not wait (boot_why)"
                )
    return problems
