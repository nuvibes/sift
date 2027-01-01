# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large share taken back, or a large thing kept from a guest: its files go a page a write before
the press answers. Asked after every write: the guest sees fewer files, never more, none that
another share gives them goes, and no total is above the files."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import changes
from sift.kernel.access import (
    NO_FILTER,
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    visibility,
    visibility_beside,
    visibility_deferred,
    visibility_refill,
    visibility_withdrawing,
)
from sift.kernel.changes import About
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.slices.sharing import SharingService
from sift.testing.built_library import Built

pytestmark = [pytest.mark.integration]

_ROWS = (
    "SELECT DISTINCT v.asset_id FROM viewer_assets v JOIN asset_locations l"
    " ON l.asset_id = v.asset_id WHERE v.user_id = ? AND l.root_id = ?"
)
_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, 'root', ?, ?, 'share', 0)"
)
_UNGRANT = (
    "DELETE FROM acl_grants WHERE object_type = 'root' AND object_id = ? AND subject_user_id = ?"
)


@dataclass
class Taking:
    """A library folder shared with a guest who is shown a few of its files by something else, and
    what they see of it after every write from `watch` on."""

    database: Database
    service: SharingService
    admin: Viewer
    guest: Viewer
    root: str
    kept: set[str]
    #: What is seen after each write, and what is run between two of them, by the write's number.
    seen: list[set[str]] = field(default_factory=list)
    between: dict[int, Callable[[], Awaitable[None]]] = field(default_factory=dict)

    async def rows(self) -> set[str]:
        found = await self.database.fetch_all(_ROWS, (self.guest.id, self.root))
        return {str(row["asset_id"]) for row in found}

    async def total_is_never_above(self) -> None:
        held = await self.database.fetch_all(
            "SELECT COUNT(*) AS n FROM viewer_assets WHERE user_id = ? AND concealed = 0",
            (self.guest.id,),
        )
        assert await self.service._access.count_visible(self.guest, NO_FILTER) <= held[0]["n"]

    async def wrong(self) -> set[str]:
        """The stored rows against the facts: `missing`, `extra` or neither."""
        async with self.database.write() as connection:
            return {what for what, *_ in await visibility.row_differences(connection)}

    async def every_page(self) -> None:
        while await visibility_refill.next_page(self.database):
            pass
        async with self.database.write() as connection:
            assert await visibility.differences(connection) == []

    def watch(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real = self.database.write
        looking = False

        @contextlib.asynccontextmanager
        async def looked(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
            nonlocal looking
            async with real(*args, **kwargs) as connection:
                yield connection
            if looking:
                return
            looking = True
            try:
                self.seen.append(await self.rows())
                await self.total_is_never_above()
                if (act := self.between.pop(len(self.seen), None)) is not None:
                    await act()
            finally:
                looking = False

        monkeypatch.setattr(self.database, "write", looked)

    def most_taken(self) -> int:
        """The most files one write took."""
        return max(len(before) - len(after) for before, after in pairwise(self.seen))


@pytest.fixture
async def taking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> AsyncIterator[Taking]:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    access = Repository(database, ContentStore(database, settings))
    service = SharingService(database, access)

    async def nothing_after() -> None:
        await visibility_withdrawing.finish_taking(database)

    for sharing in (service, service.groups, service._selection):
        monkeypatch.setattr(sharing, "_fold_soon", nothing_after)
    guest = lib.guests[-1]
    row = await database.fetch_one(
        "SELECT l.root_id, COUNT(DISTINCT l.asset_id) AS n FROM asset_locations l"
        " WHERE NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = ?"
        " AND v.asset_id = l.asset_id) GROUP BY l.root_id ORDER BY n DESC LIMIT 1",
        (guest,),
    )
    assert row is not None
    # The last file of the library is one of those taken: a page of every file that ends short of it
    # would leave it shown.
    last = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'image', 0)",
            (last, f"digest-{last}"),
        )
        await connection.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, first_seen_at,"
            " last_seen_at) VALUES (?, ?, ?, ?, 'last.jpg', 0, 0)",
            (new_id(), last, row["root_id"], last),
        )
    made = Taking(
        database,
        service,
        Viewer(id=lib.admin, role=Role.ADMIN),
        Viewer(id=guest, role=Role.GUEST),
        str(row["root_id"]),
        set(),
    )
    made.kept = await made.rows()
    await service.share(made.admin, ObjectType.ROOT, made.root, guest, Effect.SHARE)
    while await visibility_refill.next_page(database):
        pass
    assert made.kept
    assert len(await made.rows()) > len(made.kept) + visibility_deferred.DEFER_FROM
    try:
        yield made
    finally:
        await database.close()


async def _alone(one: Taking) -> None:
    await one.service.revoke(one.admin, ObjectType.ROOT, one.root, one.guest.id, Effect.SHARE)


async def _among_others(one: Taking) -> None:
    things = [(ObjectType.ROOT, one.root)]
    await one.service.revoke_many(one.admin, things, one.guest.id, Effect.SHARE)


@pytest.mark.parametrize("press", [_alone, _among_others])
async def test_a_large_share_taken_back_goes_in_pages_and_leaves_what_another_share_shows(
    taking: Taking, monkeypatch: pytest.MonkeyPatch, press: Callable[[Taking], Awaitable[None]]
) -> None:
    taking.watch(monkeypatch)
    await press(taking)
    # Answered: nothing is left for a page behind it to take or to give back.
    assert await taking.rows() == taking.kept
    assert await taking.wrong() == set()
    assert all(after <= before for before, after in pairwise(taking.seen)), "a file came back"
    assert all(taking.kept <= one for one in taking.seen), "a file another share shows went"
    assert 0 < taking.most_taken() <= visibility_deferred.FILING_PAGE
    assert len({len(one) for one in taking.seen}) > 3
    await taking.every_page()
    assert await taking.rows() == taking.kept


async def test_a_large_thing_kept_from_a_guest_goes_in_pages(
    taking: Taking, monkeypatch: pytest.MonkeyPatch
) -> None:
    taking.watch(monkeypatch)
    await taking.service._access.grant(
        ObjectType.ROOT, taking.root, taking.guest.id, Effect.RESTRICT
    )
    assert await taking.rows() == set() and await taking.wrong() == set()
    assert 0 < taking.most_taken() <= visibility_deferred.FILING_PAGE
    await taking.every_page()


async def test_a_guest_taken_out_of_a_group_loses_what_only_it_gave_before_the_answer(
    taking: Taking, monkeypatch: pytest.MonkeyPatch
) -> None:
    groups = taking.service.groups
    group = await groups.create(taking.admin, "Harbor crew")
    await groups.add(taking.admin, group.id, [taking.guest.id])
    await groups.share(taking.admin, group.id, ObjectType.ROOT, taking.root, Effect.SHARE)
    # Taken back from the guest alone: the group still gives it, and nothing goes.
    await _alone(taking)
    assert len(await taking.rows()) > len(taking.kept)

    taking.watch(monkeypatch)
    await groups.take_out(taking.admin, group.id, taking.guest.id)
    assert await taking.rows() == taking.kept and await taking.wrong() == set()
    assert 0 < taking.most_taken() <= visibility_deferred.FILING_PAGE
    await taking.every_page()


async def test_a_file_decided_between_two_pages_does_not_come_back(
    taking: Taking, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = await taking.rows()

    async def tagged() -> None:
        """Another write has some of the files taken decided for every User again."""
        gone = sorted(whole - await taking.rows())[:20]
        assert gone
        tag = new_id()
        async with taking.database.write() as connection:
            await connection.execute(
                "INSERT INTO tags (id, name, created_at) VALUES (?, 'lantern', 0)", (tag,)
            )
            await connection.executemany(
                "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
                [(file, tag) for file in gone],
            )
        assert not set(gone) & await taking.rows()

    taking.between[3] = tagged
    taking.watch(monkeypatch)
    await _alone(taking)
    assert not taking.between
    assert await taking.rows() == taking.kept and await taking.wrong() == set()
    await taking.every_page()


@pytest.mark.parametrize("deferring", [False, True])
async def test_a_share_given_again_between_two_pages_shows_every_file(
    taking: Taking, monkeypatch: pytest.MonkeyPatch, deferring: bool
) -> None:
    whole = await taking.rows()

    async def again() -> None:
        async with taking.database.write() as connection:
            if deferring:
                await connection.execute(visibility_deferred.MAY_DEFER)
            await connection.execute(_GRANT, (new_id(), taking.root, taking.guest.id))
            await connection.execute(visibility_deferred.NO_DEFER)

    taking.between[3] = again
    taking.watch(monkeypatch)
    await _alone(taking)
    assert not taking.between
    await taking.every_page()
    assert await taking.rows() == whole


async def test_a_share_given_and_taken_again_between_two_pages_leaves_nothing(
    taking: Taking, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def given_and_taken() -> None:
        await taking.database.execute(_GRANT, (new_id(), taking.root, taking.guest.id))
        # By a write that pages nothing: it takes them itself, wherever the pages stand.
        await taking.database.execute(_UNGRANT, (taking.root, taking.guest.id))
        assert await taking.rows() == taking.kept

    taking.between[3] = given_and_taken
    taking.watch(monkeypatch)
    await _alone(taking)
    assert not taking.between
    assert await taking.rows() == taking.kept and await taking.wrong() == set()
    await taking.every_page()


async def test_files_filed_as_the_whole_library_between_two_pages_are_still_taken(
    taking: Taking, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def folded() -> None:
        async with taking.database.write() as connection:
            for statement in visibility_beside.FILE_THE_REST:
                await connection.execute(statement)
        found = await taking.database.fetch_all("SELECT object_type, takes FROM visibility_filing")
        assert [tuple(row) for row in found] == [("global", 1)]

    taking.between[3] = folded
    taking.watch(monkeypatch)
    await _alone(taking)
    assert not taking.between
    assert await taking.rows() == taking.kept and await taking.wrong() == set()
    await taking.every_page()


@pytest.mark.parametrize("by_a_start", [False, True])
async def test_a_take_stopped_between_two_pages_is_ended_before_anything_else(
    taking: Taking, monkeypatch: pytest.MonkeyPatch, by_a_start: bool
) -> None:
    async def stop() -> None:
        raise RuntimeError("the database closed")

    whole = await taking.rows()
    with monkeypatch.context() as patched:
        taking.between[3] = stop
        taking.watch(patched)
        with pytest.raises(RuntimeError, match="closed"):
            await _alone(taking)
    assert taking.kept < await taking.rows() < whole
    assert not await taking.database.fetch_all(
        "SELECT 1 FROM acl_grants WHERE object_id = ? AND subject_user_id = ?",
        (taking.root, taking.guest.id),
    )
    if by_a_start:
        async with taking.database.write() as connection:
            await visibility.keep_true(connection)
    else:
        # Pages owed for something else wait for these.
        await taking.database.execute(
            "INSERT INTO visibility_filing (user_id, object_type, object_id)"
            " VALUES (?, 'global', '')",
            (taking.admin.id,),
        )
        while await taking.database.fetch_one(visibility_deferred.NEXT_TAKING) is not None:
            assert await visibility_refill.next_page(taking.database)
        (other,) = await taking.database.fetch_all(
            "SELECT after FROM visibility_filing WHERE user_id = ?", (taking.admin.id,)
        )
        assert other["after"] == ""
    assert await taking.rows() == taking.kept and await taking.wrong() == set()
    await taking.every_page()


async def test_the_guest_is_told_once_after_the_last_page_and_their_pictures_move_again(
    taking: Taking, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def stamp() -> int:
        row = await taking.database.fetch_one(
            "SELECT cache_stamp FROM users WHERE id = ?", (taking.guest.id,)
        )
        assert row is not None
        return int(row["cache_stamp"])

    bus = changes.ChangeBus()
    changes.listens(bus)
    try:
        socket = bus.subscribe(taking.guest.id)
        heard: list[tuple[About, ...]] = []
        stamps: list[int] = []

        async def ask() -> None:
            heard.append(socket.take(as_admin=False).about)
            stamps.append(await stamp())

        taking.between = dict.fromkeys((1, 2, 3), ask)
        taking.watch(monkeypatch)
        await taking.service._access.revoke(
            ObjectType.ROOT, taking.root, taking.guest.id, Effect.SHARE
        )
        assert heard == [(), (), ()]
        assert set(socket.take(as_admin=False).about) == {About.LIBRARY, About.TAKEN}
        assert await stamp() > max(stamps)
    finally:
        changes.listens(None)


async def test_a_guest_left_with_nothing_owes_their_counts_no_file(
    taking: Taking, monkeypatch: pytest.MonkeyPatch
) -> None:
    others = "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_id IS NOT ?"
    await taking.database.execute(others, (taking.guest.id, taking.root))
    while await visibility_refill.next_page(taking.database):
        pass
    taking.watch(monkeypatch)
    await _alone(taking)
    assert await taking.rows() == set() and await taking.wrong() == set()
    assert 0 < taking.most_taken() <= visibility_deferred.FILING_PAGE
    assert not await taking.database.fetch_all("SELECT 1 FROM visibility_owed LIMIT 1")
    await taking.every_page()
