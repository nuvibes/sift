# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared test fixtures."""

from __future__ import annotations

import asyncio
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
from sift.kernel.jobs import JobQueue, queue_core, worker_pool
from sift.kernel.sorting import sort_key
from sift.testing.library import hidden_row
from sift.testing.logs import log_handed_back, no_logger_is_cached
from sift.testing.threads_left import described, threads_holding_the_exit

if TYPE_CHECKING:
    from _collections_abc import dict_items, dict_keys, dict_values

_Named = logging.Logger | logging.PlaceHolder

#: The lock every writer of the logger registry holds (`logging.getLogger` takes it).
_LOGGING_LOCK: AbstractContextManager[bool] = logging._lock  # type: ignore[attr-defined]


class _LoggerRegistry(dict[str, _Named]):
    """The logging module's registry of named loggers, walked as a copy made under its lock."""

    def _copy(self) -> dict[str, _Named]:
        # The base view reads the storage; `dict(self)` would come back through `keys()` below.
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
    """Give the test process a logger registry that can be walked while it grows, and loggers a
    capture always hears."""
    no_logger_is_cached()
    with _LOGGING_LOCK:
        manager = logging.Logger.manager
        if not isinstance(manager.loggerDict, _LoggerRegistry):
            manager.loggerDict = _LoggerRegistry(manager.loggerDict)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    """Fail a run that leaves a thread its exit would wait on for ever, naming each one."""
    held = threads_holding_the_exit()
    if not held:
        return
    # nosemgrep: sift-no-print-or-raw-logger (the run's own answer, after its log is closed)
    sys.stderr.write(
        f"\n{len(held)} thread(s) outlived the tests and would keep this process from exiting:\n"
    )
    for thread in held:
        sys.stderr.write(described(thread))  # nosemgrep: sift-no-print-or-raw-logger
    sys.stderr.flush()
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture(scope="session", autouse=True)
def sqlite_can_do_what_sift_needs() -> None:
    """Fail the whole run, loudly, on a SQLite that Sift refuses to start on."""
    capabilities = probe_sqlite()
    if not capabilities.fts5:
        pytest.fail(
            f"the tests are running on SQLite {capabilities.version}, which has no FTS5, and "
            "Sift will not start without it. FTS5 is a build option: use a SQLite built with it.",
            pytrace=False,
        )


#: The zone the suite's machine clock is held to: UTC, in the spelling both the Universal C Runtime
#: and the C library read. See `the_machine_keeps_utc`.
SUITE_ZONE = "UTC0"


def _hold_zone(zone: str | None) -> None:
    """Set the process's zone (None clears it back to the machine's) and have the clock read it."""
    if zone is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = zone
    when.refresh()
    _give_a_daylight_rule_its_hour(zone)


_NAMES_DAYLIGHT = re.compile(r"[A-Za-z]{3,}[-+]?\d[\d:]*[A-Za-z]{3,}")


def _give_a_daylight_rule_its_hour(zone: str | None) -> None:
    """Give a daylight rule its hour on Windows, whose runtime keeps the shift it last read."""
    if os.name != "nt" or zone is None or not _NAMES_DAYLIGHT.fullmatch(zone):
        return
    import ctypes

    shift = ctypes.CDLL("ucrtbase").__dstbias
    shift.restype = ctypes.POINTER(ctypes.c_long)
    shift()[0] = -3600


@pytest.fixture(scope="session", autouse=True)
def the_machine_keeps_utc() -> Iterator[None]:
    """Hold the machine's clock to UTC for the whole run, so every run reads the days CI reads."""
    before = os.environ.get("TZ")
    _hold_zone(SUITE_ZONE)
    try:
        yield
    finally:
        _hold_zone(before)


@pytest.fixture(scope="session", autouse=True)
def the_queue_is_read_each_time() -> Iterator[None]:
    """The queue keeps a count whose read is slow, which on a busy computer any read is."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(queue_core, "KEPT_FROM_SECONDS", math.inf)
        yield


@pytest.fixture
def machine_zone() -> Iterator[Callable[[str], None]]:
    """Put the machine's clock in a POSIX-rule zone for one test: `machine_zone("EST5EDT")`."""
    yield _hold_zone
    _hold_zone(SUITE_ZONE)


@pytest.fixture
def clean_registry() -> Iterator[None]:
    """Restore the database kernel's registries around a test."""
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
    """Restore the preference registry around a test."""
    import sift.kernel.jobs.schedules as schedules
    import sift.kernel.settings_registry as registry

    saved = registry.registered_settings()
    registry._REGISTRY.clear()
    # `register()` declares a setting and its task together, so both are restored.
    saved_tasks = dict(schedules._REGISTRY)
    schedules._REGISTRY.clear()
    # And the retirements, for the same reason: a `register()` that retires an old key beside the
    # setting that answers it now would be refused as "retired twice" on a test's second call.
    saved_retired = registry.retired_settings()
    registry._RETIRED.clear()
    # And the removals, for the same reason.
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
    """Beside the tables History is kept in, those its filter reads: which files left, and from
    whose Hidden. A task's lines read the second too, with no History loaded."""
    if "sift.kernel.access.held_places" in sys.modules:
        for slice_name in ("player", "theater", "insights"):
            import_module(f"sift.slices.{slice_name}.schema")


@pytest.fixture
async def temp_db(tmp_path: Path) -> AsyncIterator[Database]:
    """A real SQLite database in WAL mode, on disk."""
    historys_tables_are_whole()
    database = Database(tmp_path / "test.sqlite3")
    await database.connect()
    try:
        yield database
    finally:
        await database.close()


def let_closed_databases_go() -> None:
    """Drop what Smart Search keeps in memory of every closed database."""
    # Read from what is loaded: a kernel test has no reason to import a slice.
    kept = getattr(sys.modules.get("sift.slices.semantic.kept_files"), "_KEPT", None) or {}
    # A test's stand-in has no writer at all: it is let go like a closed one.
    for database in [one for one in kept if getattr(one, "_writer", None) is None]:
        del kept[database]


@pytest.fixture(autouse=True)
def a_closed_database_is_let_go() -> Iterator[None]:
    """Free each test's application: a copy whose read was stopped before it began still leads
    back to all of it."""
    yield
    let_closed_databases_go()


#: One left behind changes a later test's enqueue, claim or page, in another file.
JOB_REGISTRIES = (
    "_HANDLERS",
    "_NAMES",
    "_FAMILIES",
    "_ALONE",
    "_EXCLUSIVE",
    "_FOLLOWS",
    "_URGENCY",
    "_KEEPS_URGENCY",
    "_NOT_GATED",
    "_CARRIERS",
    "_TRAILS",
    "_COUNTS",
    "_UNLISTED",
    "_BY_ITSELF",
    "_WATCHED",
    "_KEPT_FOR",
    "_HANDS_OUT_WALKS",
    "_OUTLIVES_ITS_FILE",
)


@contextmanager
def job_registries_kept() -> Iterator[None]:
    """The job registries handed back on the way out exactly as they were on the way in."""
    held = {name: getattr(worker_pool, name).copy() for name in JOB_REGISTRIES}
    try:
        yield
    finally:
        for name, before in held.items():
            registry = getattr(worker_pool, name)
            registry.clear()
            registry.update(before)


@pytest.fixture(scope="module", autouse=True)
def module_keeps_the_job_registries() -> Iterator[None]:
    """Hand the job registries back after every module, for a wider fixture that booted the app."""
    with job_registries_kept():
        yield


@pytest.fixture(autouse=True)
def clean_handlers() -> Iterator[None]:
    """Restore the job-handler registry around a test."""
    with job_registries_kept():
        yield


@pytest.fixture(scope="module", autouse=True)
def module_hands_back_the_log() -> Iterator[None]:
    """Hand the log back after every module, for a wider fixture that booted the app."""
    with log_handed_back():
        yield


@pytest.fixture(autouse=True)
def each_test_hands_back_the_log() -> Iterator[None]:
    """Hand the log back after a test that configured it."""
    with log_handed_back():
        yield


@pytest.fixture
def tmp_path(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Path]:
    """The test's own folder, removed only after the test's stubs are undone."""
    yield tmp_path
    # A passed test's folder is removed with `os` calls, which a test may have stubbed.
    if "monkeypatch" in request.fixturenames:
        request.getfixturevalue("monkeypatch").undo()


@pytest.fixture(autouse=True)
def nobody_at_the_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read the computer as left alone, so a booted pool runs its full count in every test."""
    monkeypatch.setattr(attention, "ATTENTION", attention.Attention(lambda: None))
    monkeypatch.setattr(media_share, "_share", None)
    monkeypatch.setattr(tools, "_background_rate", None)


@pytest.fixture
def first_folder_benchmarks() -> None:
    """Asked for by a test about the benchmark a first library folder queues: keeps it real."""


@pytest.fixture(autouse=True)
def no_benchmark_on_a_first_folder(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first library folder is read immediately, unless the test asks for the benchmark."""
    if "first_folder_benchmarks" in request.fixturenames:
        return
    from sift.slices.performance import benchmark

    async def declined(_self: object, _root_id: str, _by: str | None, _scan: bool) -> bool:
        return False

    monkeypatch.setattr(benchmark.FirstFolder, "__call__", declined)


@pytest.fixture(autouse=True)
def quiet_search_refresh(request: pytest.FixtureRequest) -> Iterator[None]:
    """Stop the search index refreshing itself, unless a test is about that."""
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
    """A queue on a real database, with the `jobs` table created."""
    await temp_db.initialize_schema()
    return JobQueue(temp_db)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings whose directories are all under `tmp_path`, so nothing escapes the test."""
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
    """A root row, and the real directory it points at."""

    id: str
    path: Path


@pytest.fixture
async def library_root(
    temp_db: Database, content_store: ContentStore, tmp_path: Path
) -> LibraryRoot:
    """A library root: a directory on disk, and the row that says Sift is watching it."""
    directory = tmp_path / "library"
    await asyncio.to_thread(directory.mkdir, exist_ok=True)

    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "library", str(directory), 1_700_000_000),
    )
    return LibraryRoot(id=root_id, path=directory)


# Raw inserts: the kernel's own tests must not depend on the features built on it.

_EPOCH = 1_700_000_000


@dataclass(frozen=True, slots=True)
class Actors:
    admin: Viewer
    guest: Viewer


@dataclass(frozen=True, slots=True)
class World:
    """A library with enough shape to ask every question the resolver can be asked."""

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
        """Resolve a name from the truth table to the id it was given."""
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
    """Write the library described by `World` into an already-migrated database."""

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
    """The tag, person, collection, photo set, Site and Username that hold `solo`."""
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
    # `solo` is the cover too: a cover leaks its item as surely as a count does.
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
    """Hide one thing from one user, straight into the table the resolver reads."""
    statement, params = hidden_row(kind, object_id, user_id, hidden=hidden)
    await database.execute(statement, params)


async def grants_of(access: Repository, user_id: str) -> list[Grant]:
    """Every grant made to one user, as stored: what a test reads after a share or a delete."""
    rows = await access._db.fetch_all(
        "SELECT * FROM acl_grants WHERE subject_user_id = ? ORDER BY id", (user_id,)
    )
    return [_grant_from_row(row) for row in rows]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Repository root, resolved via git rather than by counting parent directories."""
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).parent,
    )
    return Path(out.stdout.strip())


class FakeClock:
    """Controllable time source."""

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
    """A folder made the ordinary way (not `mkdtemp`, which grants Full control) whose rights
    are Modify alone, as a new folder on another drive gives, and which every user may read.

    An account that may relabel anything (an elevated administrator, as on a hosted test machine)
    labels such a folder all the same, and no right of the folder's can take that away. There,
    labels are refused in it as they are for an ordinary account, except in a staging folder,
    whose rights are its own."""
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
    """A minimal but genuine 1x1 PNG: the signature the gate reads, and the IEND it checks for."""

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
    """The counts a large write left owed added up, as the app does behind it, in pages."""
    while await visibility_refill.next_page(database, visibility_refill.Paced.largest()):
        pass


async def plain_files(database: Database, folder_id: str, count: int) -> None:
    """`count` more videos and images in a folder that is there, with nothing on them: a library
    grown by its files alone."""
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
    """An alias a merge left on this person, of somebody `hider` had in Hidden."""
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
