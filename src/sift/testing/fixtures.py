# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import importlib
import logging
import math
import os
import re
import struct
import subprocess
import sys
import zlib
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from sift.kernel import attention, media_share, when
from sift.kernel import subprocess as tools
from sift.kernel.access import Grant, Repository, Role, Viewer, visibility_refill
from sift.kernel.access.repository.views import _grant_from_row
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database, probe_sqlite, registered_components, registered_point_reads
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue, queue_core, registry
from sift.kernel.sorting import sort_key
from sift.testing.library import hidden_row
from sift.testing.logs import log_handed_back, no_logger_is_cached
from sift.testing.threads_left import described, threads_holding_the_exit

if TYPE_CHECKING:
    from _collections_abc import dict_items, dict_keys, dict_values

_Named = logging.Logger | logging.PlaceHolder

_LOGGING_LOCK: AbstractContextManager[bool] = logging._lock  # type: ignore[attr-defined]


class _LoggerRegistry(dict[str, _Named]):
    def _copy(self) -> dict[str, _Named]:
        with _LOGGING_LOCK:
            return dict(dict.items(self))

    def __iter__(self) -> Iterator[str]:
        return iter(self._copy())

    def keys(self) -> dict_keys[str, _Named]:
        return self._copy().keys()

    def values(self) -> dict_values[str, _Named]:
        return self._copy().values()

    def items(self) -> dict_items[str, _Named]:
        return self._copy().items()


def pytest_configure() -> None:
    no_logger_is_cached()
    with _LOGGING_LOCK:
        manager = logging.Logger.manager
        if not isinstance(manager.loggerDict, _LoggerRegistry):
            manager.loggerDict = _LoggerRegistry(manager.loggerDict)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    held = threads_holding_the_exit()
    if not held:
        return
    # nosemgrep: sift-no-print-or-raw-logger
    sys.stderr.write(
        f"\n{len(held)} thread(s) outlived the tests and would keep this process from exiting:\n"
    )
    for thread in held:
        sys.stderr.write(described(thread))  # nosemgrep: sift-no-print-or-raw-logger
    sys.stderr.flush()
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture(scope="session", autouse=True)
def sqlite_can_do_what_sift_needs() -> None:
    capabilities = probe_sqlite()
    if not capabilities.fts5:
        pytest.fail(
            f"the tests are running on SQLite {capabilities.version}, which has no FTS5, and "
            "Sift will not start without it. FTS5 is a build option: use a SQLite built with it.",
            pytrace=False,
        )


SUITE_ZONE = "UTC0"


def _hold_zone(zone: str | None) -> None:
    if zone is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = zone
    when.refresh()
    _give_a_daylight_rule_its_hour(zone)


_NAMES_DAYLIGHT = re.compile(r"[A-Za-z]{3,}[-+]?\d[\d:]*[A-Za-z]{3,}")


def _give_a_daylight_rule_its_hour(zone: str | None) -> None:
    # quirk: Windows' C runtime keeps the daylight shift it last read
    if os.name != "nt" or zone is None or not _NAMES_DAYLIGHT.fullmatch(zone):
        return
    import ctypes

    shift = ctypes.CDLL("ucrtbase").__dstbias
    shift.restype = ctypes.POINTER(ctypes.c_long)
    shift()[0] = -3600


@pytest.fixture(scope="session", autouse=True)
def the_machine_keeps_utc() -> Iterator[None]:
    before = os.environ.get("TZ")
    _hold_zone(SUITE_ZONE)
    try:
        yield
    finally:
        _hold_zone(before)


@pytest.fixture(scope="session", autouse=True)
def the_queue_is_read_each_time() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(queue_core, "KEPT_FROM_SECONDS", math.inf)
        yield


@pytest.fixture
def machine_zone() -> Iterator[Callable[[str], None]]:
    yield _hold_zone
    _hold_zone(SUITE_ZONE)


@pytest.fixture
def clean_registry() -> Iterator[None]:
    import sift.kernel.db as db

    saved = registered_components()
    saved_point_reads = registered_point_reads()
    saved_invariants = db.registered_invariants()
    try:
        yield
    finally:
        db._REGISTRY.clear()
        db._REGISTRY.update(saved)
        db._POINT_READS.clear()
        db._POINT_READS.update(saved_point_reads)
        db._INVARIANTS.clear()
        db._INVARIANTS.update(saved_invariants)


@pytest.fixture
def clean_settings_registry() -> Iterator[None]:
    import sift.kernel.jobs.schedules as schedules
    import sift.kernel.settings_registry as registry

    saved = registry.registered_settings()
    registry._REGISTRY.clear()
    saved_tasks = dict(schedules._REGISTRY)
    schedules._REGISTRY.clear()
    saved_retired = registry.retired_settings()
    registry._RETIRED.clear()
    saved_removed = dict(registry._REMOVED)
    registry._REMOVED.clear()
    try:
        yield
    finally:
        registry._REGISTRY.clear()
        registry._REGISTRY.update(saved)
        schedules._REGISTRY.clear()
        schedules._REGISTRY.update(saved_tasks)
        registry._RETIRED.clear()
        registry._RETIRED.update(saved_retired)
        registry._REMOVED.clear()
        registry._REMOVED.update(saved_removed)


def historys_tables_are_whole() -> None:
    if "sift.kernel.access.held_places" in sys.modules:
        for slice_name in ("player", "theater", "insights"):
            import_module(f"sift.slices.{slice_name}.schema")


@pytest.fixture
async def temp_db(tmp_path: Path) -> AsyncIterator[Database]:
    historys_tables_are_whole()
    database = Database(tmp_path / "test.sqlite3")
    await database.connect()
    try:
        yield database
    finally:
        await database.close()
    if database._writer is not None:
        await Database.close(database)
        pytest.fail("the test replaced the close of its database, which stayed open")


def let_closed_databases_go() -> None:
    kept = getattr(sys.modules.get("sift.slices.semantic.kept_files"), "_KEPT", None) or {}
    for database in [one for one in kept if getattr(one, "_writer", None) is None]:
        del kept[database]


@pytest.fixture(autouse=True)
def a_closed_database_is_let_go() -> Iterator[None]:
    yield
    let_closed_databases_go()


JOB_TABLES = tuple(
    name for name, held in vars(registry).items() if name.isupper() and isinstance(held, dict | set)
)


@contextmanager
def job_registries_kept() -> Iterator[None]:
    held = {name: getattr(registry, name).copy() for name in JOB_TABLES}
    try:
        yield
    finally:
        for name, before in held.items():
            table = getattr(registry, name)
            table.clear()
            table.update(before)


def load_what_a_component_leans_on() -> None:
    held = registered_components()
    if any(name not in held for one in held.values() for name in one.depends_on):
        importlib.import_module("sift.main")


@pytest.fixture(scope="module", autouse=True)
def every_component_stands_on_what_it_needs() -> None:
    load_what_a_component_leans_on()


@pytest.fixture(scope="module", autouse=True)
def module_keeps_the_job_registries() -> Iterator[None]:
    with job_registries_kept():
        yield


@pytest.fixture(autouse=True)
def clean_handlers() -> Iterator[None]:
    with job_registries_kept():
        yield


@pytest.fixture(scope="module", autouse=True)
def module_hands_back_the_log() -> Iterator[None]:
    with log_handed_back():
        yield


@pytest.fixture(autouse=True)
def each_test_hands_back_the_log() -> Iterator[None]:
    with log_handed_back():
        yield


@pytest.fixture
def tmp_path(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Path]:
    yield tmp_path
    if "monkeypatch" in request.fixturenames:
        request.getfixturevalue("monkeypatch").undo()


@pytest.fixture(autouse=True)
def nobody_at_the_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attention, "ATTENTION", attention.Attention(lambda: None))
    monkeypatch.setattr(media_share, "_share", None)
    monkeypatch.setattr(tools, "_background_rate", None)


@pytest.fixture
def first_folder_benchmarks() -> None: ...


@pytest.fixture(autouse=True)
def no_benchmark_on_a_first_folder(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    if "first_folder_benchmarks" in request.fixturenames:
        return
    from sift.slices.performance import benchmark

    async def declined(_self: object, _root_id: str, _by: str | None, _scan: bool) -> bool:
        return False

    monkeypatch.setattr(benchmark.FirstFolder, "__call__", declined)


@pytest.fixture(autouse=True)
def quiet_search_refresh(request: pytest.FixtureRequest) -> Iterator[None]:
    if request.node.get_closest_marker("indexes_itself"):
        yield
        return

    from sift.slices.search import jobs as search_jobs

    async def no_refresh(**_: object) -> None:
        return None

    saved = search_jobs.ensure_scheduled
    search_jobs.ensure_scheduled = no_refresh
    try:
        yield
    finally:
        search_jobs.ensure_scheduled = saved


@pytest.fixture
async def job_queue(temp_db: Database) -> JobQueue:
    await temp_db.initialize_schema()
    return JobQueue(temp_db)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


@pytest.fixture
async def content_store(temp_db: Database, settings: Settings) -> ContentStore:
    await temp_db.initialize_schema()
    return ContentStore(temp_db, settings)


@pytest.fixture
async def library_store(temp_db: Database, settings: Settings) -> LibraryStore:
    await temp_db.initialize_schema()
    return LibraryStore(temp_db, settings)


@dataclass(frozen=True, slots=True)
class LibraryRoot:
    id: str
    path: Path


@pytest.fixture
async def library_root(
    temp_db: Database, content_store: ContentStore, tmp_path: Path
) -> LibraryRoot:
    directory = tmp_path / "library"
    await asyncio.to_thread(directory.mkdir, exist_ok=True)

    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "library", str(directory), 1_700_000_000),
    )
    return LibraryRoot(id=root_id, path=directory)


_EPOCH = 1_700_000_000


@dataclass(frozen=True, slots=True)
class Actors:
    admin: Viewer
    guest: Viewer


@dataclass(frozen=True, slots=True)
class World:
    root: str
    root_two: str
    top: str
    mid: str
    leaf: str
    other: str
    solo: str
    twin: str
    loose: str
    tag: str
    person: str
    collection: str
    photo_set: str
    site: str
    username: str
    song: str

    def object_id(self, name: str) -> str | None:
        if name == "global":
            return None
        return str(getattr(self, name))


async def create_user(database: Database, role: Role, *, disabled: bool = False) -> Viewer:
    user_id = new_id()
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at, disabled) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, f"{role.value}-{user_id}", "x", role.value, _EPOCH, int(disabled)),
    )
    return Viewer(id=user_id, role=role)


@pytest.fixture
async def access(temp_db: Database, content_store: ContentStore) -> Repository:
    await temp_db.initialize_schema()
    return Repository(temp_db, content_store)


@pytest.fixture
async def actors(temp_db: Database, access: Repository) -> Actors:
    return Actors(
        admin=await create_user(temp_db, Role.ADMIN),
        guest=await create_user(temp_db, Role.GUEST),
    )


async def build_world(database: Database, world: World) -> None:

    async def folder(folder_id: str, root: str, parent: str | None, path: str) -> None:
        await database.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (folder_id, root, parent, path, path.rsplit("/", 1)[-1]),
        )

    async def asset(asset_id: str, name: str) -> None:
        await database.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'video', ?)",
            (asset_id, f"digest-{name}-{asset_id}", _EPOCH),
        )

    async def location(asset_id: str, root: str, folder_id: str | None, path: str) -> None:
        await database.execute(
            "INSERT INTO asset_locations "
            "(id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (new_id(), asset_id, root, folder_id, path, path.rsplit("/", 1)[-1], _EPOCH, _EPOCH),
        )

    for root_id in (world.root, world.root_two):
        await database.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
            (root_id, root_id, f"/library/{root_id}", _EPOCH),
        )

    await folder(world.top, world.root, None, "top")
    await folder(world.mid, world.root, world.top, "top/mid")
    await folder(world.leaf, world.root, world.mid, "top/mid/leaf")
    await folder(world.other, world.root_two, None, "other")

    await asset(world.solo, "solo")
    await asset(world.twin, "twin")
    await asset(world.loose, "loose")

    await location(world.solo, world.root, world.leaf, "top/mid/leaf/solo.mp4")
    await location(world.twin, world.root, world.leaf, "top/mid/leaf/twin.mp4")
    await location(world.twin, world.root_two, world.other, "other/twin.mp4")
    await location(world.loose, world.root, None, "loose.mp4")
    await _build_groups(database, world)


async def _build_groups(database: Database, world: World) -> None:
    await database.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)",
        (world.tag, "tag", sort_key("tag"), _EPOCH),
    )
    await database.execute(
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (world.solo, world.tag)
    )
    await database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)",
        (world.person, "person", sort_key("person"), _EPOCH),
    )
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
        (world.solo, world.person),
    )
    await database.execute(
        "INSERT INTO collections (id, name, name_sort, cover_asset_id, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (world.collection, "collection", sort_key("collection"), world.solo, _EPOCH),
    )
    await database.execute(
        "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, ?)",
        (world.collection, world.solo, _EPOCH),
    )
    await database.execute(
        "INSERT INTO photo_sets (id, name, name_sort, cover_asset_id, origin, created_at)"
        " VALUES (?, ?, ?, ?, 'manual', ?)",
        (world.photo_set, "photo set", sort_key("photo set"), world.solo, _EPOCH),
    )
    await database.execute(
        "INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at)"
        " VALUES (?, ?, ?, ?)",
        (world.photo_set, world.solo, 0, _EPOCH),
    )
    await database.execute(
        "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)",
        (world.site, "site", sort_key("site"), _EPOCH),
    )
    await database.execute(
        "INSERT INTO usernames (id, site_id, name, name_sort, created_at) VALUES (?, ?, ?, ?, ?)",
        (world.username, world.site, "handle", sort_key("handle"), _EPOCH),
    )
    await database.execute(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
        (world.solo, world.username),
    )


@pytest.fixture
async def world(temp_db: Database, access: Repository) -> World:
    built = World(**{name: new_id() for name in World.__slots__})
    await build_world(temp_db, built)
    return built


async def hide(
    database: Database, kind: str, object_id: str, user_id: str, *, hidden: bool = True
) -> None:
    statement, params = hidden_row(kind, object_id, user_id, hidden=hidden)
    await database.execute(statement, params)


async def grants_of(access: Repository, user_id: str) -> list[Grant]:
    rows = await access._db.fetch_all(
        "SELECT * FROM acl_grants WHERE subject_user_id = ? ORDER BY id", (user_id,)
    )
    return [_grant_from_row(row) for row in rows]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        encoding="utf-8",
        check=True,
        cwd=Path(__file__).parent,
    )
    return Path(out.stdout.strip())


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self._now = start

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> float:
        self._now += seconds
        return self._now


@pytest.fixture
def fake_clock() -> Iterator[FakeClock]:
    yield FakeClock()


@pytest.fixture
def modify_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    from sift.kernel import subprocess_confine as confine

    folder = tmp_path / "ordinary"
    os.mkdir(folder)
    granted = subprocess.run(
        [
            r"C:\Windows\System32\icacls.exe",
            str(folder),
            "/inheritance:r",
            "/grant:r",
            f"{os.environ['USERNAME']}:(OI)(CI)M",
            "*S-1-5-32-545:(OI)(CI)RX",
        ],
        capture_output=True,
        timeout=60,
    )
    assert granted.returncode == 0, granted.stdout
    probe = folder / "probe"
    probe.touch()
    labels_anything = confine.set_label(probe, confine.LOW_LABEL)
    probe.unlink()
    if labels_anything:
        real = confine.set_label

        def as_for_an_ordinary_account(path: Path, sddl: str) -> bool:
            inside = path.is_relative_to(folder)
            staged = any(part.startswith(confine.STAGE_PREFIX) for part in path.parts)
            return False if inside and not staged else real(path, sddl)

        monkeypatch.setattr(confine, "set_label", as_for_an_ordinary_account)
    yield folder


def png_bytes(pixel: bytes = b"\x00\xff\x00\x00") -> bytes:

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return (
            struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    idat = chunk(b"IDAT", zlib.compress(pixel))
    iend = chunk(b"IEND", b"")
    return signature + ihdr + idat + iend


async def counts_caught_up(database: Database) -> None:
    while await visibility_refill.next_page(database, visibility_refill.Paced.largest()):
        pass


async def plain_files(database: Database, folder_id: str, count: int) -> None:
    async with database.write() as c:
        for index in range(count):
            asset_id = new_id()
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, filename_sort,"
                " added_at, size_bytes, duration_ms) VALUES (?, ?, ?, 'f', ?, ?, 9, 600000)",
                (
                    asset_id,
                    f"plain-{asset_id}",
                    ("video", "image")[index % 2],
                    sort_key("f"),
                    index,
                ),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at)"
                " SELECT ?, ?, root_id, id, ?, 'f', 0, 0 FROM folders WHERE id = ?",
                (new_id(), asset_id, f"{asset_id}.mp4", folder_id),
            )
    await counts_caught_up(database)


async def alias_from_hidden(db: Database, person_id: str, alias: str, *, hider: str) -> None:
    gone = new_id()
    await db.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, held) VALUES (?, 'person', ?, 1)",
        (hider, gone),
    )
    await db.execute(
        "INSERT INTO people_aliases (id, person_id, alias, alias_sort, added_at, merged_from)"
        " VALUES (?, ?, ?, ?, 0, json_array(?))",
        (new_id(), person_id, alias, sort_key(alias), gone),
    )
