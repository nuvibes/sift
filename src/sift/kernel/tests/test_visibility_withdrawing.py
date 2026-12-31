# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press whose move takes many files from guests takes them a page a write and is recorded in one
short write after; the guests' sort keys and words follow in pages. From the write that takes a
file on, nothing shows it, finds it, counts it or opens it, wherever the pages stand; a move put
back, two moves together, a press that fails and a stop at any point all end exact."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import pytest
import structlog

from sift.kernel import changes
from sift.kernel.access import (
    NO_FILTER,
    AllOf,
    AssetFilter,
    Repository,
    Role,
    Viewer,
    Where,
    shown_to,
    viewer_leftover,
    viewer_orders,
    viewer_words,
    visibility,
    visibility_by_media,
    visibility_deferred,
    visibility_moving,
    visibility_owing,
    visibility_refill,
    visibility_withdrawing,
)
from sift.kernel.access.kept_counts import FILED
from sift.kernel.access.repository.asset_orders import THEIR_ORDERS
from sift.kernel.access.search_index import index_on
from sift.kernel.access.visibility_withdrawing import FOLDER, SITE, withdrawn_first
from sift.kernel.changes import About
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.content.library import LibraryStore
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.tests.test_visibility_moved_recorded import (
    _GRANT,
    _MOVE_FOLDER,
    _MOVE_SITE,
    Library,
    _differences,
    _folder,
    _site,
    _to_the_end,
    _username,
    library,
)
from sift.kernel.tests.test_visibility_refill import _over

__all__ = ["library"]

#: Files a page: a move of 400 takes seven of each kind.
_PAGE = 60
_FIVE = 5
_WORD = "zqxw"
_ADD_GUEST = (
    "INSERT INTO users (id, username, password_hash, role, created_at)"
    " VALUES (?, ?, 'x', 'guest', 0)"
)
_LEFT = "SELECT user_id, asset_id FROM viewer_leftover"


@dataclass
class Moving:
    """A Site of many files under a parent shared with some guests."""

    database: Database
    access: Repository
    site: str
    parent: str
    files: set[str]
    guests: list[Viewer]


@pytest.fixture(autouse=True)
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same pages on any machine, and a move of a few hundred files one that takes several."""
    monkeypatch.setattr(visibility_withdrawing, "TAKEN_IN_PLACE", 100)
    monkeypatch.setattr(
        visibility_withdrawing,
        "PagePacer",
        lambda _first, **_more: PagePacer(_PAGE, most=_PAGE, least=_PAGE),
    )


def _access(database: Database, tmp_path: Path) -> Repository:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    return Repository(database, ContentStore(database, settings))


async def _named(connection: Connection, files: set[str], name: str) -> None:
    for asset_id in files:
        await connection.execute(
            "UPDATE assets SET original_filename = ? WHERE id = ?", (f"{name} {asset_id}", asset_id)
        )
    await index_on(connection, sorted(files))


async def _guests(database: Database, kind: str, thing: str, count: int) -> list[Viewer]:
    guests = [new_id() for _ in range(count)]
    async with database.write() as connection:
        for guest in guests:
            await connection.execute(_ADD_GUEST, (guest, "guest-" + guest))
            await connection.execute(_GRANT, (new_id(), kind, thing, guest))
    await _to_the_end(database)
    return [Viewer(id=guest, role=Role.GUEST) for guest in guests]


@pytest.fixture
async def moving(library: Library, tmp_path: Path) -> Moving:
    _lib, database = library
    _username_id, site, _there, files = await _username(database)
    parent = await _site(database, "shared-above")
    async with database.write() as connection:
        await _named(connection, files, _WORD)
    await database.execute(_MOVE_SITE, (parent, site))
    await _to_the_end(database)
    guests = await _guests(database, "site", parent, _FIVE)
    return Moving(database, _access(database, tmp_path), site, parent, files, guests)


async def _press(one: Moving, parent: str | None, site: str | None = None) -> None:
    moved = site or one.site
    async with withdrawn_first(one.database, SITE, moved, parent), one.database.write() as made:
        await made.execute(_MOVE_SITE, (parent, moved))


async def _rows(database: Database, guest: Viewer) -> set[str]:
    rows = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ?", (guest.id,)
    )
    return {str(row[0]) for row in rows}


def _searched() -> AssetFilter:
    return AssetFilter(where=AllOf((Where("text_match"),)), text=_WORD)


async def _kept(one: Moving, guest: Viewer) -> tuple[int, int]:
    """How many of the moved files the guest's sort keys and own words still hold."""
    asked = json.dumps(sorted(one.files))
    slot = await one.database.fetch_one(viewer_words.SLOT_OF, (guest.id,))
    assert slot is not None
    keys = await one.database.fetch_one(
        "SELECT COUNT(*) AS n FROM viewer_order_keys WHERE user_id = ?"
        " AND asset_id IN (SELECT value FROM json_each(?))",
        (guest.id, asked),
    )
    words = await one.database.fetch_one(
        # One of a fixed set of tables, named by a slot the module checks.
        # nosemgrep: sift-no-string-built-sql
        "SELECT COUNT(*) AS n FROM "  # noqa: S608
        + viewer_words.table(int(slot["slot"]))
        + " WHERE asset_id IN (SELECT value FROM json_each(?))",
        (asked,),
    )
    assert keys is not None and words is not None
    return int(keys["n"]), int(words["n"])


async def _wall(
    access: Repository, guest: Viewer, sort: str, asset_filter: AssetFilter = NO_FILTER
) -> set[str]:
    """Every file a wall shows, page after page, its total the same number."""
    shown: list[str] = []
    while True:
        page = await access.visible_assets(
            guest, limit=MAX_PAGE_SIZE, offset=len(shown), sort=sort, asset_filter=asset_filter
        )
        shown += [item.asset.id for item in page.items]
        if len(page.items) < MAX_PAGE_SIZE:
            assert page.total == len(shown) == len(set(shown)), sort
            return set(shown)


async def _agree(one: Moving, guest: Viewer) -> set[str]:
    """The files the guest has now, everything a screen reads of them saying the same."""
    theirs = await _rows(one.database, guest)
    moved = theirs & one.files
    assert await _wall(one.access, guest, "relevance", _searched()) == moved
    kept = await one.access.word_matches(guest, _searched())
    assert kept is not None and kept.count == len(moved)
    for sort in THEIR_ORDERS:
        assert await _wall(one.access, guest, sort) == theirs, sort
    # A count is never over what they are shown; a file given back is counted by its page.
    assert (await one.access.visible_counts(guest))[0] <= len(theirs)
    columns = await one.access.facet_columns(guest, ("sites",), limit=200)
    offered = {value.value: value.count for value in columns["sites"]}
    assert offered.get("moved-from", 0) <= len(moved)
    for asset_id in (min(one.files), max(one.files)):
        opened = await one.access.get_asset(guest, asset_id)
        assert (opened is not None) == (asset_id in moved)
    assert await _over(one.database, guest.id) == []
    return moved


async def _whole(one: Moving) -> None:
    """Nothing left to page, and every stored answer, sort key and word as one made afresh."""
    await _to_the_end(one.database)
    for guest in one.guests:
        columns = await one.access.facet_columns(guest, ("sites",), limit=200)
        offered = {value.value: value.count for value in columns["sites"]}
        assert offered.get("moved-from", 0) == len(await _rows(one.database, guest) & one.files)
    assert await _differences(one.database) == []
    assert await one.database.fetch_all(_LEFT) == []
    async with one.database.write() as connection:
        assert await viewer_orders.differences(connection) == []
        assert await viewer_words.differences(connection) == []


def _after_each_write(
    database: Database, monkeypatch: pytest.MonkeyPatch, look: Callable[[], Awaitable[None]]
) -> None:
    written = Database.write

    @asynccontextmanager
    async def looked_at(self: Database) -> AsyncIterator[Connection]:
        async with written(self) as connection:
            yield connection
        if self is database:
            await look()

    monkeypatch.setattr(Database, "write", looked_at)


async def test_five_guests_lose_a_moves_files_a_page_a_write_and_are_never_shown_one_again(
    moving: Moving, monkeypatch: pytest.MonkeyPatch
) -> None:
    had = {guest.id: await _agree(moving, guest) for guest in moving.guests}
    assert all(files == moving.files for files in had.values())
    most_taken = 0

    async def look() -> None:
        nonlocal most_taken
        taken = 0
        for guest in moving.guests:
            now = await _rows(moving.database, guest) & moving.files
            assert now <= had[guest.id], "a file taken came back"
            taken += len(had[guest.id]) - len(now)
            had[guest.id] = now
        most_taken = max(most_taken, taken)

    with monkeypatch.context() as patched:
        _after_each_write(moving.database, patched, look)
        await _press(moving, None)
    # Everything is gone once the press ends, and no write took more than its page.
    assert not any(had.values())
    assert most_taken == _PAGE * _FIVE
    pages = 0
    while True:
        for guest in moving.guests:
            assert await _agree(moving, guest) == set()
        if not await visibility_refill.next_page(moving.database):
            break
        pages += 1
    assert pages > 1
    await _whole(moving)


async def test_guests_a_move_leaves_nothing_have_their_counts_dropped_and_no_file_folded_for_them(
    moving: Moving, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _press(moving, None)
    owed = "SELECT COUNT(*) AS n FROM visibility_owed WHERE user_id = ?"
    kept = "SELECT COUNT(*) AS n FROM viewer_entity_counts WHERE user_id = ?"

    async def held(statement: str) -> list[int]:
        # nosemgrep: sift-no-string-built-sql (the two texts above)
        rows = [await moving.database.fetch_one(statement, (one.id,)) for one in moving.guests]
        return [int(row["n"]) for row in rows if row is not None]

    assert await held(owed) == [len(moving.files)] * _FIVE and all(await held(kept))
    while await moving.database.fetch_one(visibility_deferred.NEXT_FILING) is not None:
        await visibility_refill.next_page(moving.database)
    # More counts than one write may drop: left to the pages that fold them.
    with monkeypatch.context() as patched:
        patched.setattr(visibility_owing, "COUNTS_DROPPED", 0)
        assert not await visibility_refill._drop_emptied(
            moving.database, visibility_refill.Paced.largest()
        )
    for dropped in range(1, _FIVE + 1):
        assert await visibility_refill.next_page(moving.database)
        assert (await held(owed)).count(0) == (await held(kept)).count(0) == dropped
        for guest in moving.guests:
            assert await _over(moving.database, guest.id) == []
    # Given back before the pages end, they are counted as anything shared is.
    await _press(moving, moving.parent)
    await _whole(moving)


@pytest.fixture
def bus() -> Iterator[changes.ChangeBus]:
    listening = changes.ChangeBus()
    changes.listens(listening)
    yield listening
    changes.listens(None)


async def test_each_guest_is_told_once_by_the_page_that_takes_the_last_file(
    moving: Moving, bus: changes.ChangeBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    sockets = {guest.id: bus.subscribe(guest.id) for guest in moving.guests}
    marks = {one: bus.mark_for(one, admin=False) for one in sockets}
    left: list[int] = []

    async def look() -> None:
        left.append(len(await _rows(moving.database, moving.guests[0]) & moving.files))
        if left.count(0) > 1:
            return
        for one, socket in sockets.items():
            now = bus.mark_for(one, admin=False)
            assert now != marks[one], "an answer kept before the page outlives it"
            marks[one] = now
            told = socket.take(as_admin=False).about
            assert told == (() if left[-1] else (About.LIBRARY, About.TAKEN)), left

    with monkeypatch.context() as patched:
        _after_each_write(moving.database, patched, look)
        await _press(moving, None)
    # Several pages, then the write that records the move.
    assert left == sorted(left, reverse=True) and left.count(0) == 2 and len(left) > 3


@pytest.mark.parametrize("in_place", [False, True])
async def test_only_who_a_move_takes_files_from_is_told_they_were_taken(
    moving: Moving, bus: changes.ChangeBus, monkeypatch: pytest.MonkeyPatch, in_place: bool
) -> None:
    if in_place:
        monkeypatch.setattr(visibility_withdrawing, "TAKEN_IN_PLACE", 10_000)
    (stranger,) = await _guests(moving.database, "item", new_id(), 1)
    sockets = {one.id: bus.subscribe(one.id) for one in (*moving.guests, stranger)}

    def told() -> set[str]:
        return {
            one
            for one, socket in sockets.items()
            if About.TAKEN in socket.take(as_admin=False).about
        }

    await _press(moving, None)
    assert told() == {guest.id for guest in moving.guests}
    await _to_the_end(moving.database)
    await _press(moving, moving.parent)
    await _to_the_end(moving.database)
    assert told() == set(), "a gain was told as a taking"


async def test_a_take_stopped_between_pages_is_told_by_the_pages_that_give_the_files_back(
    library: Library, moving: Moving, bus: changes.ChangeBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database = library
    sockets = {guest.id: bus.subscribe(guest.id) for guest in moving.guests}
    writes = 0

    async def stop() -> None:
        nonlocal writes
        writes += 1
        if writes == 3:
            raise RuntimeError("stopped")

    with monkeypatch.context() as patched, pytest.raises(RuntimeError, match="stopped"):
        _after_each_write(database, patched, stop)
        await _press(moving, None)
    assert (
        len(await _rows(database, moving.guests[0]) & moving.files) == len(moving.files) - 3 * _PAGE
    )
    assert not any(socket.take(as_admin=False) for socket in sockets.values())

    await database.close()
    again = Database(lib.path, readers=1)
    await again.connect()
    try:
        await again.initialize_schema()
        await _to_the_end(again)
        for guest in moving.guests:
            assert sockets[guest.id].take(as_admin=False).about == (About.LIBRARY,)
            assert moving.files <= await _rows(again, guest)
    finally:
        await again.close()
        await database.connect()


async def test_the_write_that_records_the_move_leaves_the_sort_keys_and_words_to_the_pages(
    moving: Moving,
) -> None:
    """Made without the press's pages, the move still takes every file in its own write."""
    steps = 0

    def counted() -> int:
        nonlocal steps
        steps += 1
        return 0

    async with moving.database.write() as connection:
        await connection.set_progress_handler(counted, 100)
        await connection.execute(_MOVE_SITE, (None, moving.site))
        await connection.set_progress_handler(lambda: 0, 0)
    # About 350 steps a pair taken (50 of them the file noted for a guest's App History), and 90
    # more for its keys alone where they go in the write.
    pairs = len(moving.files) * _FIVE
    assert steps * 100 / pairs < 390, steps * 100 / pairs
    left = {(str(row[0]), str(row[1])) for row in await moving.database.fetch_all(_LEFT)}
    assert left == {(guest.id, one) for guest in moving.guests for one in moving.files}
    for guest in moving.guests:
        assert await _kept(moving, guest) == (len(moving.files), len(moving.files))
    for guest in moving.guests:
        assert await _agree(moving, guest) == set()
    await _whole(moving)


@pytest.mark.parametrize("pages", [0, 3, 9])
async def test_a_move_put_back_before_the_pages_end_gives_every_file_back_with_its_words_now(
    moving: Moving, pages: int
) -> None:
    renamed = set(sorted(moving.files)[::7])
    await _press(moving, None)
    paced = visibility_refill.Paced()
    for name in ("filing", "leftover", "refill", "fold"):
        setattr(paced, name, PagePacer(_PAGE, most=_PAGE, least=_PAGE))
    for _page in range(pages):
        assert await visibility_refill.next_page(moving.database, paced)
    async with moving.database.write() as connection:
        await _named(connection, renamed, "zqya " + _WORD)
    await _press(moving, moving.parent)
    while await visibility_refill.next_page(moving.database, paced):
        await _agree(moving, moving.guests[0])
    for guest in moving.guests:
        assert await _agree(moving, guest) == moving.files
    # Taken again, and nothing of it is left behind.
    await _press(moving, None)
    await _whole(moving)
    assert await _agree(moving, moving.guests[0]) == set()


async def test_a_file_given_back_another_way_keeps_its_keys_and_words_when_the_page_comes(
    moving: Moving,
) -> None:
    lost, kept = moving.guests[:2]
    everything = sorted(moving.files)
    async with moving.database.write() as connection:
        for asset_id in everything[:5]:
            await connection.execute(_GRANT, (new_id(), "item", asset_id, kept.id))
    await _press(moving, None)
    given = everything[3:9]
    async with moving.database.write() as connection:
        await _named(connection, set(given[:3]), "zqya " + _WORD)
        for asset_id in given:
            await connection.execute(_GRANT, (new_id(), "item", asset_id, lost.id))
    assert await _agree(moving, lost) == set(given)
    while await moving.database.fetch_one(viewer_leftover.ANY) is not None:
        async with moving.database.write() as connection:
            await viewer_leftover.clear_page(connection, _PAGE)
        assert await _agree(moving, lost) == set(given)
    await _whole(moving)
    assert await _agree(moving, lost) == set(given)
    assert await _agree(moving, kept) == set(everything[:5])


async def test_a_page_reads_the_verdict_again_before_it_clears_anything(moving: Moving) -> None:
    """A pair listed while the file is theirs is let off the list with its keys and words kept."""
    guest, (one, *_more) = moving.guests[0], sorted(moving.files)
    async with moving.database.write() as connection:
        await connection.execute(
            "INSERT INTO viewer_leftover (user_id, asset_id) VALUES (?, ?)", (guest.id, one)
        )
        assert await viewer_leftover.clear_page(connection) == 1
    assert await _kept(moving, guest) == (len(moving.files), len(moving.files))
    await _whole(moving)


async def test_two_presses_of_one_move_and_two_moves_together_end_exact(moving: Moving) -> None:
    other = await _site(moving.database, "elsewhere")
    async with moving.database.write() as connection:
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES ('second', ?, 'x', 0)",
            (other,),
        )
        await connection.execute(
            "INSERT INTO asset_usernames (username_id, asset_id)"
            " SELECT 'second', id FROM assets ORDER BY id DESC LIMIT 300"
        )
        await connection.execute(_MOVE_SITE, (moving.parent, other))
    await _to_the_end(moving.database)
    await asyncio.gather(_press(moving, None), _press(moving, None), _press(moving, None, other))
    for guest in moving.guests:
        assert await _rows(moving.database, guest) == set()
    await _whole(moving)
    assert await _rows(moving.database, moving.guests[0]) == set()


async def test_a_press_that_fails_after_the_files_were_taken_gives_them_back_in_pages(
    moving: Moving,
) -> None:
    with pytest.raises(RuntimeError, match="refused"):
        async with withdrawn_first(moving.database, SITE, moving.site, None):
            raise RuntimeError("refused")
    assert await _agree(moving, moving.guests[0]) == set()
    await _whole(moving)
    for guest in moving.guests:
        assert await _agree(moving, guest) == moving.files


@pytest.mark.parametrize("recorded", [False, True])
async def test_a_stop_before_the_pages_end_is_finished_by_the_next_start(
    library: Library, moving: Moving, tmp_path: Path, recorded: bool
) -> None:
    lib, database = library
    if recorded:
        await _press(moving, None)
        assert await visibility_refill.next_page(database)
    else:
        async with withdrawn_first(database, SITE, moving.site, None):
            pass
    assert await database.fetch_one(viewer_leftover.ANY) is not None
    await database.close()
    again = Database(lib.path, readers=1)
    await again.connect()
    try:
        with structlog.testing.capture_logs() as said:
            await again.initialize_schema()
        if not recorded:
            # The start files none of it itself: what is left is the pages', as after the press.
            assert await again.fetch_one(visibility_deferred.NEXT_FILING) is not None
            for guest in moving.guests:
                assert not await _rows(again, guest) & moving.files
        # What the pages still owe is no fault: nothing is written again whole.
        assert not [line for line in said if str(line["event"]).endswith(".rebuilt")]
        moving.database, moving.access = again, _access(again, tmp_path)
        for _again in range(2):
            for guest in moving.guests:
                assert await _agree(moving, guest) <= (set() if recorded else moving.files)
            await _whole(moving)
        for guest in moving.guests:
            assert await _agree(moving, guest) == (set() if recorded else moving.files)
    finally:
        await again.close()
        await database.connect()


async def test_a_guest_made_an_admin_and_a_file_removed_leave_nothing_behind(
    moving: Moving,
) -> None:
    await _press(moving, None)
    gone, admin = min(moving.files), moving.guests[0].id
    await moving.database.execute("DELETE FROM assets WHERE id = ?", (gone,))
    await moving.database.execute("UPDATE users SET role = 'admin' WHERE id = ?", (admin,))
    await moving.database.execute("DELETE FROM users WHERE id = ?", (moving.guests[1].id,))
    await _whole(moving)
    await moving.database.execute("UPDATE users SET role = 'guest' WHERE id = ?", (admin,))
    await _whole(moving)
    held = await moving.database.fetch_one(
        "SELECT COUNT(*) AS n FROM viewer_order_keys WHERE asset_id = ?", (gone,)
    )
    assert held is not None and held["n"] == 0


async def test_a_folder_leaving_a_shared_one_is_taken_first_and_a_move_nobody_loses_by_is_not(
    library: Library,
) -> None:
    _lib, database = library
    folder, parent, top, files = await _folder(database)
    (guest,) = await _guests(database, "folder", parent, 1)
    assert files <= await _rows(database, guest)
    for to in (top, parent):
        with structlog.testing.capture_logs() as said:
            async with withdrawn_first(database, FOLDER, folder, to), database.write() as made:
                await made.execute(_MOVE_FOLDER, (to, folder))
        taken = [line for line in said if line["event"] == "visibility.withdrawn"]
        # Back under the shared folder the guest only gains, and has none to take.
        assert [line["files"] for line in taken] == ([len(files)] if to == top else [])
        assert not files & await _rows(database, guest)
        await _to_the_end(database)
        assert await _differences(database) == []
    assert files <= await _rows(database, guest)
    async with withdrawn_first(database, FOLDER, "no-such-folder", top):
        pass


async def _still_waiting(database: Database) -> int:
    row = await database.fetch_one("SELECT COUNT(*) AS n FROM visibility_move_files")
    assert row is not None
    return int(row["n"])


def _read_first(said: Sequence[Mapping[str, object]]) -> list[object]:
    return [line["pages"] for line in said if line["event"] == "visibility.waiting_read"]


async def test_a_move_made_while_another_waits_reads_nothing_first(moving: Moving) -> None:
    database = moving.database
    folder, _parent, top, files = await _folder(database)
    await _press(moving, None)
    with structlog.testing.capture_logs() as said:
        async with withdrawn_first(database, FOLDER, folder, top), database.write() as made:
            await made.execute(_MOVE_FOLDER, (top, folder))
    assert _read_first(said) == [] and await _still_waiting(database) == len(moving.files | files)
    assert not await database.fetch_all("SELECT 1 FROM visibility_members")
    for guest in moving.guests:
        assert await _agree(moving, guest) == set()
    await _whole(moving)


@pytest.mark.parametrize("stopped", [False, True])
async def test_a_move_past_the_most_kept_reads_what_waits_a_page_a_write(
    moving: Moving, monkeypatch: pytest.MonkeyPatch, stopped: bool
) -> None:
    database = moving.database
    folder, _parent, top, files = await _folder(database)
    await _press(moving, None)
    # As many moves kept as may be, all but the first of a thing no file reads.
    await database.execute(
        "WITH RECURSIVE more(seq) AS (SELECT 2 UNION ALL SELECT seq + 1 FROM more WHERE seq < ?)"
        " INSERT INTO visibility_move (kind, object_id, seq, after, was, waits)"
        " SELECT 'person', 'nobody', seq, 0, NULL, 0 FROM more",
        (visibility_moving.MOST_MOVES,),
    )
    waiting = [await _still_waiting(database)]
    assert waiting == [len(moving.files)]

    async def look() -> None:
        waiting.append(await _still_waiting(database))
        for guest in moving.guests:
            assert await _over(database, guest.id) == []
        if stopped and len(waiting) == 3:
            raise RuntimeError("stopped")

    with monkeypatch.context() as patched, structlog.testing.capture_logs() as said:
        _after_each_write(database, patched, look)
        with pytest.raises(RuntimeError) if stopped else nullcontext():
            async with withdrawn_first(database, FOLDER, folder, top), database.write() as made:
                await made.execute(_MOVE_FOLDER, (top, folder))
    if stopped:
        assert waiting[-1] == len(moving.files) - 2 * _PAGE
    else:
        # Nothing of the first move is left to the write that records the second.
        *read, recorded = waiting
        assert all(was - now <= _PAGE for was, now in pairwise(read)) and read[-1] == 0
        assert recorded == len(files) and _read_first(said) == [7]
        # Read and no more: what each was counted by is kept for the pages that move the counts.
        kept = await database.fetch_all("SELECT DISTINCT asset_id FROM visibility_members")
        assert moving.files <= {str(row[0]) for row in kept}
        assert await database.fetch_one("SELECT 1 FROM visibility_move WHERE kind = 'folder'")
    for guest in moving.guests:
        assert await _agree(moving, guest) == set()
    await _whole(moving)


async def test_a_move_put_back_and_a_save_that_moves_nothing_read_nothing_first(
    moving: Moving,
) -> None:
    await _press(moving, None)
    with structlog.testing.capture_logs() as said:
        await _press(moving, None)
        assert await _still_waiting(moving.database) == len(moving.files)
        await _press(moving, moving.parent)
    assert _read_first(said) == [] and await _still_waiting(moving.database) == 0
    await _whole(moving)
    assert await _agree(moving, moving.guests[0]) == moving.files


async def test_a_library_from_before_takes_the_new_triggers_without_writing_a_row_again(
    moving: Moving,
) -> None:
    """The steps to visibility 42, viewer_words 3 and viewer_orders 2."""
    async with moving.database.write() as connection:
        for name in ("viewer_words_shown", "viewer_words_unshown", "viewer_orders_unshown"):
            # nosemgrep: sift-no-string-built-sql (a literal trigger name)
            await connection.execute("DROP TRIGGER " + name)
        await visibility._drop_triggers(connection)
        await connection.execute("DROP TABLE viewer_leftover")
        with structlog.testing.capture_logs() as said:
            await visibility.initialize(connection, 41)
            await viewer_words.initialize(connection, 2)
            await viewer_orders.initialize(connection, 1)
            for kept in (visibility, viewer_words, viewer_orders):
                await kept.keep_true(connection)
    assert "visibility.taken_files_left" in {line["event"] for line in said}
    assert not [line for line in said if "rebuil" in line["event"] or "repair" in line["event"]]
    await _press(moving, None)
    await _whole(moving)


@pytest.mark.parametrize(
    ("version", "step", "said"),
    [
        (35, visibility.fold_on_the_key, "visibility.fold_on_the_key"),
        (38, visibility.refill_who_lost_many, "visibility.lost_files_refilled"),
    ],
)
async def test_a_library_from_a_version_that_kept_other_triggers_counts_as_before(
    moving: Moving, version: int, step: Callable[[Connection], Awaitable[None]], said: str
) -> None:
    """The step alone leaves this build's triggers, a start from its version runs it, and nothing
    stored is rebuilt."""
    async with moving.database.write() as connection:
        with structlog.testing.capture_logs() as logged:
            await visibility._drop_triggers(connection)
            await step(connection)
            await visibility.keep_true(connection)
            alone = len(logged)
            await visibility._drop_triggers(connection)
            await visibility.initialize(connection, version)
            await visibility.keep_true(connection)
    events = [str(line["event"]) for line in logged]
    assert said in events[:alone] and said in events[alone:]
    assert not [one for one in events if "rebuil" in one or "repair" in one]
    await visibility_by_media.fill_in_background(moving.database)
    await _press(moving, None)
    await _whole(moving)


#: Every kind a write asks about: the ones with a page, and a mark on one file.
_ASKED = (*FILED, "loop")


async def _shown_each(one: Moving) -> dict[tuple[str, str], frozenset[str]]:
    """Which of the guests each thing is shown to, as a write asks it, where any is."""
    database, guests = one.database, {guest.id for guest in one.guests}
    rows = await database.fetch_all("SELECT DISTINCT kind, object_id FROM viewer_entity_counts")
    told = {}
    async with database.write() as connection:
        for kind, thing in {(str(row[0]), str(row[1])) for row in rows if row[0] in _ASKED}:
            shown = await shown_to.things_shown_to(connection, kind, [thing])
            assert shown is not None
            told[kind, thing] = shown.users & guests
    return {thing: users for thing, users in told.items() if users}


async def _filed(database: Database) -> None:
    """The pages that give back what a User is still shown another way; the counts stay owed."""
    while await database.fetch_one(visibility_deferred.NEXT_FILING) is not None:
        await visibility_refill.next_page(database)


async def test_who_a_thing_is_shown_to_is_the_same_while_a_loss_is_owed_as_once_it_is_paid(
    moving: Moving,
) -> None:
    lost, kept = min(moving.files), max(moving.files)
    async with moving.database.write() as connection:
        for mark, asset_id in (("of-lost", lost), ("of-kept", kept)):
            await connection.execute(
                "INSERT INTO loops (id, asset_id, start_ms, end_ms, name, created_by, created_at)"
                " SELECT ?, ?, 0, 1, '', id, 0 FROM users WHERE role = 'admin' LIMIT 1",
                (mark, asset_id),
            )
        await connection.execute(_GRANT, (new_id(), "item", kept, moving.guests[0].id))
    before = await _shown_each(moving)
    await _press(moving, None)
    await _filed(moving.database)

    while_owed = await _shown_each(moving)
    async with moving.database.write() as connection:
        several = await shown_to.things_shown_to(connection, "loop", ["of-lost", "of-kept"])

    assert await moving.database.fetch_all("SELECT 1 FROM visibility_owing")
    await _to_the_end(moving.database)
    assert await _shown_each(moving) == while_owed
    everyone, still = {one.id for one in moving.guests}, {moving.guests[0].id}
    assert before["loop", "of-lost"] == everyone and ("loop", "of-lost") not in while_owed
    assert while_owed["loop", "of-kept"] == while_owed["site", moving.site] == still
    assert several is not None and several.users & everyone == still


async def test_a_folder_moved_out_of_a_shared_one_is_told_to_who_saw_it_and_nobody_else(
    library: Library, tmp_path: Path
) -> None:
    _lib, database = library
    folder, parent, _top, files = await _folder(database)
    lost = await _guests(database, "folder", parent, 2)
    (shown,) = await _guests(database, "folder", folder, 1)
    (stranger,) = await _guests(database, "item", new_id(), 1)
    await database.execute(
        "INSERT INTO folders (id, root_id, rel_path, name)"
        " SELECT ?, root_id, '', '' FROM folders WHERE id = ?",
        (new_id(), folder),
    )
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    store = LibraryStore(database, settings)
    moved = await store.get_folder(folder)
    assert moved is not None
    bus = changes.ChangeBus()
    changes.listens(bus)
    try:
        sockets = {one.id: bus.subscribe(one.id) for one in (*lost, shown, stranger)}
        assert await store.move_folder(moved, "aside", actor=Actor.sift("folder")) is not None
        told = {one: socket.take(as_admin=False).about for one, socket in sockets.items()}
    finally:
        changes.listens(None)
    assert await database.fetch_all("SELECT 1 FROM visibility_owing")
    assert not await _rows(database, lost[0]) & files and files <= await _rows(database, shown)
    # The pages tell each who lost it; the move itself, whoever is still shown it.
    assert told == {
        **{one.id: (About.LIBRARY, About.TAKEN) for one in lost},
        shown.id: (About.ARRIVALS,),
        stranger.id: (),
    }
