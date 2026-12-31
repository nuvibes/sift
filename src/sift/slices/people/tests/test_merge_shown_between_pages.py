# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a guest is shown while a large merge runs, asked after every write of it: the files on
their wall are the files they can open, none is one that nothing they are shared gives them, and
their total is never above them."""

from __future__ import annotations

import contextlib
import itertools
from collections.abc import AsyncIterator, Iterable
from typing import Any

import pytest

from sift.kernel.access import Repository, Viewer, visibility, visibility_refill
from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Where
from sift.kernel.access.granted import granted_to
from sift.kernel.access.viewer import Role
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.people import merge_paged
from sift.slices.people.merge_paged import PERSON, SITE
from sift.testing.fixtures import create_user
from sift.testing.writes import count_of, some_files

pytestmark = [pytest.mark.integration]

#: Files of one Username: with the Users here, enough that its move is settled in pages.
MANY = 260
FEW = 6
#: Files of a move one page settles.
SETTLED = 60

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, 'share', 0)"
)
_LOCATED = (
    "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, first_seen_at,"
    " last_seen_at) SELECT 'at-' || id, id, ?, id, id, 0, 0 FROM assets"
)
#: The files that what a User is shared gives them, by the facts as they stand.
_GIVEN = {
    PERSON: (
        "SELECT ap.asset_id AS id FROM asset_people ap JOIN acl_grants g"
        " ON g.object_type = 'person' AND g.object_id = ap.person_id WHERE g.subject_user_id = ?"
    ),
    SITE: (
        "SELECT au.asset_id AS id FROM asset_usernames au JOIN usernames u ON u.id = au.username_id"
        " JOIN acl_grants g ON g.object_type = 'site' AND g.object_id = u.site_id"
        " WHERE g.subject_user_id = ?"
    ),
}
#: Files of this User whose counts a page has still to move.
_OWED_TO = "SELECT COUNT(*) AS n FROM visibility_owed WHERE owed = 1 AND user_id = ?"
#: Files of a moved Username whose counts a page has still to settle.
_WAITING = "SELECT COUNT(*) AS n FROM visibility_move_files"
_NATIONALITY = "UPDATE people SET country = ? WHERE id = ?"
_FILTERED = {PERSON: "people", SITE: "sites"}


async def on_a_disk(connection: Connection) -> None:
    """Every file given a location, which one has to have to be shown to anybody."""
    root = new_id()
    await connection.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Harbor', ?, 0)",
        (root, f"/{root}"),
    )
    await connection.execute(_LOCATED, (root,))


class _Merge:
    """Two of a kind with files of their own and one file of both, and four guests: shared the one
    going, the one kept, both and neither."""

    def __init__(self, db: Database, access: Repository, kind: str) -> None:
        self.db, self.access, self.kind = db, access, kind
        self.going, self.kept = new_id(), new_id()
        self.files: list[str] = []
        self.of_going: set[str] = set()
        self.of_kept: set[str] = set()
        self.guests: dict[str, Viewer] = {}
        self.sampled = 0
        self.moves_waited = 0
        #: Whether a move's waiting files count as owed: its totals lag for everybody they are in.
        self.a_move_is_owed = False
        self.totals: dict[str, list[int]] = {}

    async def build(self) -> _Merge:
        self.admin = await create_user(self.db, Role.ADMIN)
        many = MANY if self.kind == SITE else 40
        self.files = await some_files(self.db, many + 4 * FEW)
        moving, twinned = self.files[:many], self.files[many : many + FEW]
        own, both = self.files[many + FEW : many + 2 * FEW], self.files[many + 2 * FEW]
        self.of_going = {*moving, *twinned, both}
        self.of_kept = {*own, both}
        for name, things in (
            ("the one going", (self.going,)),
            ("the one kept", (self.kept,)),
            ("both", (self.going, self.kept)),
            ("neither", ()),
        ):
            guest = self.guests[name] = await create_user(self.db, Role.GUEST)
            async with self.db.write() as connection:
                for thing in things:
                    await connection.execute(_GRANT, (new_id(), self.kind, thing, guest.id))
        async with self.db.write() as connection:
            await on_a_disk(connection)
            await self._filed(connection, moving, twinned, own, both)
        while await visibility_refill.next_page(self.db):
            pass
        return self

    async def _filed(
        self,
        connection: Connection,
        moving: list[str],
        twinned: list[str],
        own: list[str],
        both: str,
    ) -> None:
        if self.kind == PERSON:
            for one, name in ((self.going, "Bryn C"), (self.kept, "Bryn Calloway")):
                await connection.execute(
                    "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (one, name)
                )
            rows = [(file, self.going) for file in (*moving, *twinned, both)]
            rows += [(file, self.kept) for file in (*own, both)]
            await connection.executemany(
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", rows
            )
            return
        alone, twin, its_twin = new_id(), new_id(), new_id()
        for one, name in ((self.going, "alphasite"), (self.kept, "betasite")):
            await connection.execute("INSERT INTO sites (id, name) VALUES (?, ?)", (one, name))
        for username, site, name in (
            (alone, self.going, "calloway"),
            (twin, self.going, "bryn"),
            (its_twin, self.kept, "bryn"),
        ):
            await connection.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (username, site, name),
            )
        rows = [(file, alone) for file in moving]
        rows += [(file, twin) for file in (*twinned, both)]
        rows += [(file, its_twin) for file in (*own, both)]
        await connection.executemany(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", rows
        )

    async def shown(self, guest: Viewer, asset_filter: AssetFilter = NO_FILTER) -> tuple[Any, int]:
        """Every file of the wall, read to its end, and the total its first page says."""
        first = await self.access.visible_assets(guest, limit=100, asset_filter=asset_filter)
        found = [one.asset.id for one in first.items]
        while len(found) % 100 == 0 and found:
            page = await self.access.visible_assets(
                guest, limit=100, offset=len(found), asset_filter=asset_filter
            )
            if not page.items:
                break
            found += [one.asset.id for one in page.items]
        return found, first.total

    async def given(self, guest: Viewer) -> set[str]:
        rows = await self.db.fetch_all(_GIVEN[self.kind], (guest.id,))
        return {str(row["id"]) for row in rows}

    async def look(self) -> None:
        """One moment of the merge, by each guest's wall, files, totals and the facts."""
        self.sampled += 1
        self.moves_waited += await count_of(self.db, "SELECT COUNT(*) AS n FROM visibility_move")
        for name, guest in self.guests.items():
            found, total = await self.shown(guest)
            wall = set(found)
            assert len(found) == len(wall), name
            owed = await count_of(self.db, _OWED_TO, (guest.id,))
            if self.a_move_is_owed:
                owed += await count_of(self.db, _WAITING)
            for said in (total, await self.access.count_visible(guest, NO_FILTER)):
                # A total is never above the files, and is them once their counts have caught up.
                assert said == len(wall) or (owed and said < len(wall)), (
                    f"{name}: the total says {said} of {len(wall)}"
                )
            opened = {one for one in self.files if await self.access.can_view(guest, one)}
            assert opened == wall, name
            for one in (*sorted(wall)[:1], *sorted(set(self.files) - wall)[:1]):
                assert (await self.access.get_asset(guest, one) is not None) == (one in wall), name
            assert wall <= await self.given(guest), name
            under = AssetFilter(where=Where(_FILTERED[self.kind], (self.kept,)))
            found, total = await self.shown(guest, under)
            assert set(found) <= wall, name
            assert total == len(found) or (owed and total < len(found)), name
            self.totals.setdefault(name, []).append(len(wall))

    def looking(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real = self.db.write

        @contextlib.asynccontextmanager
        async def looked(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
            async with real(*args, **kwargs) as connection:
                yield connection
            await self.look()

        monkeypatch.setattr(self.db, "write", looked)

    async def walls(self) -> dict[str, set[str]]:
        return {name: set((await self.shown(one))[0]) for name, one in self.guests.items()}


async def _nothing(_rows: int) -> None:
    return None


def _falls(totals: Iterable[int]) -> bool:
    said = list(totals)
    return all(after <= before for before, after in itertools.pairwise(said))


def _pages_by_hand(monkeypatch: pytest.MonkeyPatch) -> visibility_refill.Paced:
    """Every page run by the merge or the test, none behind them, and each of one size."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    paced = visibility_refill.Paced()
    for name in ("filing", "refill", "fold"):
        setattr(paced, name, PagePacer(SETTLED, most=SETTLED, least=SETTLED))
    monkeypatch.setattr(visibility_refill, "PACED", lambda: paced)
    monkeypatch.setattr(merge_paged, "PAGE_FIRST", 10)
    monkeypatch.setattr(merge_paged, "PAGE_MOST", 10)
    monkeypatch.setattr(merge_paged, "ACTS_LEAST", 1)
    return paced


@pytest.mark.parametrize("kind", [PERSON, SITE])
async def test_a_guest_is_shown_what_they_can_open_at_every_moment_of_a_merge(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    paced = _pages_by_hand(monkeypatch)
    merge = await _Merge(temp_db, access, kind).build()
    assert await merge.walls() == {
        "the one going": merge.of_going,
        "the one kept": merge.of_kept,
        "both": merge.of_going | merge.of_kept,
        "neither": set(),
    }

    merge.looking(monkeypatch)
    begin = merge_paged.begin_people if kind == PERSON else merge_paged.begin_sites
    await begin(temp_db, losing=[merge.going], keeping=merge.kept, actor=Actor.user(merge.admin.id))
    assert await merge_paged.carry_out(temp_db, access, kind, merge.kept, moved=_nothing) == 1
    while await visibility_refill.next_page(temp_db, paced):
        pass

    assert merge.sampled > 10
    # A Username's files are settled in pages of their own, so moments of that are among these.
    assert (merge.moves_waited > 0) == (kind == SITE)
    every = merge.of_going | merge.of_kept
    assert await merge.walls() == {
        "the one going": set(),
        "the one kept": every,
        "both": every,
        "neither": set(),
    }
    assert _falls(merge.totals["the one going"])
    assert _falls([-one for one in merge.totals["the one kept"]])
    if kind == PERSON:
        # A person's file is on one of the two at every moment, so nothing is out of sight.
        assert set(merge.totals["both"]) == {len(every)}
    # What an admin reads of each guest's shares counts none of the one that went.
    shared = {}
    for name, guest in merge.guests.items():
        granted = await granted_to(temp_db, guest.id)
        assert granted is not None
        shared[name] = sum(one.shared for one in granted.kinds)
    assert shared == {"the one going": 0, "the one kept": 1, "both": 1, "neither": 0}
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def _another_moves(merge: _Merge) -> None:
    """Somebody else on many files is given another nationality, and the one going has one the one
    kept takes in the last write: a move of its own, which first settles any that waits."""
    another, files = new_id(), await some_files(merge.db, MANY)
    async with merge.db.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Wren Halloway', 0)", (another,)
        )
        await connection.executemany(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
            [(file, another) for file in files],
        )
        await connection.execute(_NATIONALITY, ("SE", merge.going))
    while await visibility_refill.next_page(merge.db):
        pass
    await merge.db.execute(_NATIONALITY, ("NO", another))


@pytest.mark.parametrize("kind", [PERSON, SITE])
async def test_no_write_of_a_merge_settles_more_files_of_a_move_than_a_page(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Every other save waits for the write that settles them, the last one too."""
    _pages_by_hand(monkeypatch)
    merge = await _Merge(temp_db, access, kind).build()
    if kind == PERSON:
        await _another_moves(merge)
        assert await count_of(temp_db, _WAITING) == MANY
    settled: list[int] = []
    real = temp_db.write

    async def waiting(connection: Connection) -> int:
        (row,) = await connection.execute_fetchall(_WAITING)
        return int(row["n"])

    @contextlib.asynccontextmanager
    async def counted(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
        async with real(*args, **kwargs) as connection:
            before = await waiting(connection)
            yield connection
            settled.append(before - await waiting(connection))

    monkeypatch.setattr(temp_db, "write", counted)
    begin = merge_paged.begin_people if kind == PERSON else merge_paged.begin_sites
    await begin(temp_db, losing=[merge.going], keeping=merge.kept, actor=Actor.user(merge.admin.id))
    assert await merge_paged.carry_out(temp_db, access, kind, merge.kept, moved=_nothing) == 1

    assert sum(one for one in settled if one > 0) == MANY
    assert max(settled) == SETTLED, f"one write settled {max(settled)} files"


async def test_the_bar_moves_with_each_page_that_settles_a_username(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The files of one large Username are most of a Site's bar, and one write moves it."""
    _pages_by_hand(monkeypatch)
    found = await _Merge(temp_db, access, SITE).build()
    told: list[int] = []

    async def moved(rows: int) -> None:
        told.append(rows)

    await merge_paged.begin_sites(
        temp_db, losing=[found.going], keeping=found.kept, actor=Actor.user(found.admin.id)
    )
    await merge_paged.carry_out(temp_db, access, SITE, found.kept, moved=moved)
    settled = [rows for rows in told if rows > FEW]
    assert max(settled) <= SETTLED and sum(settled) > MANY - SETTLED


async def test_a_total_reads_low_only_while_a_username_moved_to_the_site_kept_is_settling(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Username moved to the Site kept, its files still waiting as the merge starts, with a twin of
    its name on the Site going: the total under the Site kept says fewer than the wall until the
    move's pages have run, never more, and is the wall once they have."""
    paced = _pages_by_hand(monkeypatch)
    merge = await _Merge(temp_db, access, SITE).build()
    merge.a_move_is_owed = True
    elsewhere, moved, twin = new_id(), new_id(), new_id()
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO sites (id, name) VALUES (?, 'gammasite')", (elsewhere,)
        )
        add = "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'dax', 0)"
        await connection.execute(add, (moved, elsewhere))
        await connection.execute(add, (twin, merge.going))
        file = "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"
        await connection.executemany(file, [(one, moved) for one in merge.files[:MANY]])
        await connection.executemany(file, [(one, twin) for one in merge.files[:20]])
    while await visibility_refill.next_page(temp_db):
        pass
    await temp_db.execute("UPDATE usernames SET site_id = ? WHERE id = ?", (merge.kept, moved))
    assert await count_of(temp_db, _WAITING) == MANY

    merge.looking(monkeypatch)
    await merge_paged.begin_sites(
        temp_db, losing=[merge.going], keeping=merge.kept, actor=Actor.user(merge.admin.id)
    )
    assert await merge_paged.carry_out(temp_db, access, SITE, merge.kept, moved=_nothing) == 1
    while await visibility_refill.next_page(temp_db, paced):
        pass

    assert merge.sampled > 10
    assert await count_of(temp_db, _WAITING) == 0
    merge.a_move_is_owed = False
    await merge.look()
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []
