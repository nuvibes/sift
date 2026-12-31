# SPDX-License-Identifier: AGPL-3.0-or-later
"""A shuffled wall is ordered, for anybody but an admin, by the ids of the files they are shown:
no other file moves its order, its work or what it says, however many there are or were added
between two of theirs."""

from __future__ import annotations

import json
from collections.abc import Callable
from itertools import pairwise
from typing import Any, cast

import numpy as np
import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    viewer_leftover,
)
from sift.kernel.access.repository import read_their_shuffles
from sift.kernel.access.repository.asset_orders import (
    _drawn,
    _each_drawn,
    id_keys,
    rows_at,
    shuffle_binds,
    shuffle_keys,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.read_their_shuffles import (
    _ids_in,
    _spread,
    their_keys,
    walks_their_index,
)
from sift.kernel.access.viewer_orders import SPREAD
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

_SHOWN, _KEPT, _PAGE, _SEED = 60, 6, 7, 4242

_FILTERS: dict[str, AssetFilter] = {
    "nothing": AssetFilter(),
    "a kind": AssetFilter(where=AllOf((Where("media_type", ("video",)),))),
    "a file's own row": AssetFilter(where=AllOf((Where("container", ("mp4",)),))),
}


async def _file(db: Database, root: str, n: int) -> str:
    asset_id = new_id()
    kind = "image" if n % 3 == 0 else "video"
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, container, size_bytes, added_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (asset_id, f"digest-{asset_id}", kind, "mp4" if n % 2 else "mkv", 100 + n, _EPOCH + n),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, 'f.mp4', ?, ?)",
        (new_id(), asset_id, root, asset_id, _EPOCH, _EPOCH),
    )
    return asset_id


@pytest.fixture
async def shown(access: Repository, actors: Actors, temp_db: Database) -> list[str]:
    """Sixty files shared with the guest, three of them pinned by the guest and five in a Photo
    Set, beside six kept ones: the highest row number is then 66."""
    root = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'root', '/l', ?)",
        (root, _EPOCH),
    )
    files = [await _file(temp_db, root, n) for n in range(_SHOWN)]
    for n in range(_KEPT):
        await _file(temp_db, root, n)
    for n, asset_id in enumerate(files):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
        if n % 20 == 5:
            await temp_db.execute(
                "INSERT INTO asset_user_state (asset_id, user_id, pinned, updated_at)"
                " VALUES (?, ?, 1, 0)",
                (asset_id, actors.guest.id),
            )
    await temp_db.execute(
        "INSERT INTO photo_sets (id, name, name_sort, origin, created_at)"
        " VALUES ('the-set', 'set', 'set', 'manual', 0)"
    )
    for place, asset_id in enumerate(files[9:4:-1]):
        await temp_db.execute(
            "INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at)"
            " VALUES ('the-set', ?, ?, 0)",
            (asset_id, place),
        )
    return files


def _read_by(patched: pytest.MonkeyPatch, *, walked: bool) -> None:
    """Every page of an un-narrowed wall read off the index, or with every file keyed: a wall this
    small would always be keyed."""
    patched.setattr(read_their_shuffles, "walks_their_index", lambda *_: walked)


@pytest.fixture(params=["keyed", "walked"])
def either_read(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    _read_by(monkeypatch, walked=request.param == "walked")


async def _more_kept(db: Database, how_many: int = 90) -> None:
    """Kept files enough to pass the powers of two at 64 and 128."""
    row = await db.fetch_one("SELECT id FROM library_roots")
    assert row is not None
    for n in range(how_many):
        await _file(db, str(row["id"]), n)


async def _walls(
    db: Database, viewer: Viewer, asked: AssetFilter, places: list[str]
) -> dict[str, tuple[int, object]]:
    """The steps and answer of each shuffled read of a wall."""
    found: dict[str, tuple[int, object]] = {}
    counted = Counted(db.path)
    reads = FileReads(cast(Any, counted), cast(Any, None))

    async def read(name: str, **more: Any) -> list[str]:
        began = counted.steps
        page = await reads.visible_assets(
            viewer, limit=_PAGE, asset_filter=asked, sort="random", seed=_SEED, **more
        )
        ids = [item.asset.id for item in page.items]
        said = (ids, page.total, page.total_bytes, page.shuffle_width)
        found[name] = (counted.steps - began, said)
        return ids

    async def place(name: str, asset_id: str, **more: Any) -> None:
        began = counted.steps
        at = await reads.position_of(
            viewer, asset_id, asset_filter=asked, sort="random", seed=_SEED, **more
        )
        found[name] = (counted.steps - began, at)

    try:
        first = await read("a page")
        await read("far in", offset=2 * _PAGE)
        await read("past the end", offset=500)
        await read("continued", after=first[-1])
        await read("pins first", pinned_first=True)
        await read("a sequence", photo_set_id="the-set")
        await read("hidden", hidden_only=True)
        for n, asset_id in enumerate(places):
            await place(f"place {n}", asset_id)
            await place(f"place {n}, pins first", asset_id, pinned_first=True)
            await place(f"place {n}, in a sequence", asset_id, photo_set_id="the-set")
    finally:
        counted.connection.close()
    return found


@pytest.mark.usefixtures("either_read")
@pytest.mark.parametrize("asked", sorted(_FILTERS))
async def test_a_shuffle_says_and_costs_a_guest_the_same_whatever_is_kept_from_them(
    actors: Actors, shown: list[str], temp_db: Database, asked: str
) -> None:
    places = [shown[5], shown[8]]
    before = await _walls(temp_db, actors.guest, _FILTERS[asked], places)
    admin = await _walls(temp_db, actors.admin, _FILTERS[asked], places)
    await _more_kept(temp_db)

    after = await _walls(temp_db, actors.guest, _FILTERS[asked], places)
    assert {
        name: (before[name], after[name]) for name in before if before[name] != after[name]
    } == {}
    # The admin is shown the kept files, and their shuffle passed a power of two.
    assert await _walls(temp_db, actors.admin, _FILTERS[asked], places) != admin


async def test_a_guests_shuffle_does_not_follow_the_librarys_row_numbers(
    actors: Actors, shown: list[str], temp_db: Database
) -> None:
    """Files added between two of theirs move the row numbers, and those move nothing."""
    before = await _walls(temp_db, actors.guest, AssetFilter(), shown[:2])
    admin = await _walls(temp_db, actors.admin, AssetFilter(), shown[:2])
    await temp_db.execute("UPDATE assets SET rowid = rowid * 7 + 1000 WHERE rowid % 2 = 0")

    after = await _walls(temp_db, actors.guest, AssetFilter(), shown[:2])
    assert {name: said for name, (_, said) in after.items()} == {
        name: said for name, (_, said) in before.items()
    }
    assert await _walls(temp_db, actors.admin, AssetFilter(), shown[:2]) != admin


@pytest.mark.usefixtures("either_read")
@pytest.mark.parametrize("asked", sorted(_FILTERS))
@pytest.mark.parametrize("pinned_first", [False, True])
async def test_a_guests_shuffle_is_every_file_once_and_each_place_is_its_own(
    actors: Actors, shown: list[str], temp_db: Database, asked: str, pinned_first: bool
) -> None:
    reads = FileReads(cast(Any, temp_db), cast(Any, None))
    more: dict[str, Any] = {"asset_filter": _FILTERS[asked], "sort": "random", "seed": _SEED}
    keeps: dict[str, Callable[[int], bool]] = {
        "nothing": lambda n: True,
        "a kind": lambda n: n % 3 != 0,
        "a file's own row": lambda n: n % 2 == 1,
    }
    owed = {asset_id for n, asset_id in enumerate(shown) if keeps[asked](n)}

    got: list[str] = []
    for offset in range(0, _SHOWN, _PAGE):
        page = await reads.visible_assets(
            actors.guest, limit=_PAGE, offset=offset, pinned_first=pinned_first, **more
        )
        assert page.total == len(owed)
        assert page.total_bytes == sum(100 + n for n in range(_SHOWN) if keeps[asked](n))
        got += [item.asset.id for item in page.items]
    assert len(got) == len(owed)
    assert set(got) == owed

    pinned = {shown[n] for n in range(5, _SHOWN, 20)} & owed
    if pinned_first:
        assert set(got[: len(pinned)]) == pinned
    else:
        walked = got[:1]
        while len(walked) < len(owed):
            page = await reads.visible_assets(actors.guest, limit=_PAGE, after=walked[-1], **more)
            walked += [item.asset.id for item in page.items]
        assert walked == got
    for at in (0, 1, len(pinned), len(got) - 1):
        place = await reads.position_of(actors.guest, got[at], pinned_first=pinned_first, **more)
        assert place == at


async def _pages(
    db: Database,
    viewer: Viewer,
    patched: pytest.MonkeyPatch,
    walks: Callable[[int], bool],
    *,
    by_row: bool = False,
    pinned_first: bool = False,
) -> list[str]:
    """A whole shuffle page by page, each read the way `walks` says for its number."""
    reads = FileReads(cast(Any, db), cast(Any, None))
    got: list[str] = []
    width: int | None = None
    for n in range(_SHOWN // _PAGE + 2):
        _read_by(patched, walked=walks(n))
        page = await reads.visible_assets(
            viewer,
            limit=_PAGE,
            sort="random",
            seed=_SEED,
            pinned_first=pinned_first,
            shuffle_width=width,
            **({"after": got[-1]} if by_row and got else {"offset": 0 if by_row else len(got)}),
        )
        width = page.shuffle_width
        got += [item.asset.id for item in page.items]
    return got


@pytest.mark.parametrize(
    "how", [{}, {"by_row": True}, {"pinned_first": True}], ids=["offset", "row", "pins first"]
)
async def test_a_walk_that_changes_how_it_is_read_shows_every_file_once(
    actors: Actors,
    shown: list[str],
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    how: dict[str, bool],
) -> None:
    """Near the front off the index and deep with every file keyed, the other way round, and by
    turns: one order."""
    guest = actors.guest
    keyed = await _pages(temp_db, guest, monkeypatch, lambda _: False, **how)
    assert sorted(keyed) == sorted(shown)
    for walks in (
        lambda _: True,
        lambda n: n < 4,
        lambda n: n >= 4,
        lambda n: n % 2 == 0,
    ):
        assert await _pages(temp_db, guest, monkeypatch, walks, **how) == keyed


async def _leave(db: Database, viewer: Viewer, count: int) -> None:
    """Keys of files taken from a viewer many at a time, which pages have still to clear."""
    kept = await db.fetch_all(
        "SELECT a.id FROM assets a WHERE NOT EXISTS (SELECT 1 FROM viewer_order_keys k"
        " WHERE k.user_id = ? AND k.asset_id = a.id) ORDER BY a.id LIMIT ?",
        (viewer.id, count),
    )
    assert len(kept) == count
    for row in kept:
        for into in (
            "INSERT INTO viewer_order_keys (user_id, asset_id, added_at) VALUES (?, ?, 0)",
            "INSERT INTO viewer_leftover (user_id, asset_id) VALUES (?, ?)",
        ):
            await db.execute(into, (viewer.id, str(row["id"])))


async def _clear(db: Database) -> None:
    async with db.write() as connection:
        while await viewer_leftover.clear_page(connection, 7):
            pass


@pytest.mark.parametrize("by_row", [False, True])
async def test_a_walk_goes_on_while_the_keys_of_files_taken_are_cleared(
    actors: Actors,
    shown: list[str],
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    by_row: bool,
) -> None:
    """Keys are left as a walk begins and gone after its fourth page, and the other way round."""
    guest = actors.guest
    whole = await _pages(temp_db, guest, monkeypatch, lambda _: True, by_row=by_row)
    assert sorted(whole) == sorted(shown)
    _read_by(monkeypatch, walked=True)
    for left_first in (True, False):
        if left_first:
            await _leave(temp_db, guest, _KEPT)
        reads = FileReads(cast(Any, temp_db), cast(Any, None))
        got: list[str] = []
        while len(got) < _SHOWN:
            if len(got) == 4 * _PAGE:
                await (_clear(temp_db) if left_first else _leave(temp_db, guest, _KEPT))
            page = await reads.visible_assets(
                guest,
                limit=_PAGE,
                sort="random",
                seed=_SEED,
                **({"after": got[-1]} if by_row and got else {"offset": len(got)}),
            )
            got += [item.asset.id for item in page.items]
        assert got == whole


async def test_files_taken_from_a_guest_do_not_show_in_a_shuffles_work(
    actors: Actors, shown: list[str], temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While one key is left the wall is read as it would be with a hundred, and off the index
    again once none is."""
    _read_by(monkeypatch, walked=True)
    walked = await _walls(temp_db, actors.guest, AssetFilter(), shown[:1])
    await _more_kept(temp_db, 110)
    found = []
    for count in (1, 99):
        await _leave(temp_db, actors.guest, count)
        found.append(await _walls(temp_db, actors.guest, AssetFilter(), shown[:1]))
    assert found[0] == found[1]
    assert found[0] != walked
    assert {name: said for name, (_, said) in found[0].items()} == {
        name: said for name, (_, said) in walked.items()
    }
    await _clear(temp_db)
    assert await _walls(temp_db, actors.guest, AssetFilter(), shown[:1]) == walked


@pytest.mark.usefixtures("either_read")
async def test_files_shared_between_two_pages_do_not_shuffle_a_walk_anew(
    access: Repository, actors: Actors, shown: list[str], temp_db: Database
) -> None:
    """The guest is shown more files than a power of two between two pages; the width the first
    page said keeps each file it had to one page."""
    more: dict[str, Any] = {"sort": "random", "seed": _SEED, "limit": _PAGE}
    page = await access.visible_assets(actors.guest, **more)
    more["shuffle_width"] = page.shuffle_width
    walked = [item.asset.id for item in page.items]
    kept = await temp_db.fetch_all("SELECT id FROM assets ORDER BY rowid DESC LIMIT ?", (_KEPT,))
    for row in kept:
        await access.grant(ObjectType.ITEM, str(row["id"]), actors.guest.id, Effect.SHARE)
    while page.items:
        page = await access.visible_assets(actors.guest, after=walked[-1], **more)
        walked += [item.asset.id for item in page.items]
    assert sorted(one for one in walked if one in set(shown)) == sorted(shown)
    assert len(set(walked)) == len(walked)
    fresh = await access.visible_assets(actors.guest, **{**more, "shuffle_width": None})
    assert fresh.shuffle_width == more["shuffle_width"] + 1


async def test_the_index_spreads_an_id_as_the_shuffle_does(temp_db: Database) -> None:
    ids = ["01KZABCDEFGHJKMNPQRSTVWXYZ", "01KZ0123456789000000000000", "a-file", "ab", "Z", "0"]
    ids += [new_id() for _ in range(20)]
    asked = SPREAD.replace("asset_id", "value")
    rows = await temp_db.fetch_all(
        # nosemgrep: sift-no-string-built-sql (a module constant)
        f"SELECT ({asked}) AS spread FROM json_each(?)",  # noqa: S608
        (json.dumps(ids),),
    )
    assert [row["spread"] for row in rows] == _spread(np.array([i.encode() for i in ids])).tolist()


@pytest.mark.parametrize("bits", [2, 9, 25])
def test_a_shuffles_place_is_undone_to_the_row_it_was_given(bits: int) -> None:
    rows = np.arange(min(1 << bits, 5_000))
    binds = shuffle_binds(_SEED, (1 << bits) - 1)
    assert np.array_equal(rows_at(shuffle_keys(rows, binds), binds), rows)


def test_a_shuffle_is_walked_near_its_front_and_keyed_deep_in_it() -> None:
    assert walks_their_index(240_000, 240_000, 660, 18)
    assert not walks_their_index(240_000, 240_000, 6_000, 18)
    assert walks_their_index(25_092, 25_092, 60, 15)
    assert not walks_their_index(25_092, 25_092, 660, 15)
    # Nearly every file held is in their own Hidden, and a width no page of theirs ever said.
    assert not walks_their_index(25_000, 100, 60, 7)
    assert not walks_their_index(25_092, 25_092, 60, 31)
    assert not walks_their_index(25_000, 0, 60, 2)


def test_few_neighbours_stay_neighbours_under_another_seed() -> None:
    """Files of one group stay together, about one in twenty; nothing else of the order does."""
    ids = np.array([new_id().encode() for _ in range(20_000)])
    pairs, orders = [], []
    for seed in (1, 2):
        order = np.argsort(their_keys(ids, seed, 15))
        orders.append(np.argsort(order).astype(np.int64))
        pairs.append({frozenset(pair) for pair in pairwise(order.tolist())})
    assert len(pairs[0] & pairs[1]) < 0.08 * ids.size
    assert abs(np.corrcoef(orders[0], orders[1])[0, 1]) < 0.04
    for places in orders:
        assert abs(np.corrcoef(places, np.arange(ids.size))[0, 1]) < 0.04


async def test_a_photo_set_keeps_its_own_order_under_a_guests_shuffle(
    actors: Actors, shown: list[str], temp_db: Database
) -> None:
    reads = FileReads(cast(Any, temp_db), cast(Any, None))
    page = await reads.visible_assets(
        actors.guest, limit=5, sort="random", seed=_SEED, photo_set_id="the-set"
    )
    assert [item.asset.id for item in page.items] == shown[9:4:-1]
    place = await reads.position_of(
        actors.guest, shown[7], sort="random", seed=_SEED, photo_set_id="the-set"
    )
    assert place == 2


async def test_a_file_a_guest_is_not_shown_has_no_place_and_costs_what_none_costs(
    actors: Actors, shown: list[str], temp_db: Database
) -> None:
    kept = await temp_db.fetch_one("SELECT id FROM assets WHERE rowid = ?", (_SHOWN + 1,))
    assert kept is not None
    walls = await _walls(temp_db, actors.guest, AssetFilter(), [str(kept["id"]), new_id()])
    assert walls["place 0"] == walls["place 1"]
    assert walls["place 0"][1] is None


@pytest.mark.usefixtures("either_read")
async def test_a_file_in_a_guests_hidden_leaves_their_shuffle_until_it_is_open(
    access: Repository, actors: Actors, shown: list[str], temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, 1, 0, 0)",
        (shown[0], actors.guest.id),
    )
    page = await access.visible_assets(actors.guest, limit=200, sort="random", seed=_SEED)
    assert page.total == _SHOWN - 1
    assert page.total_bytes == sum(100 + n for n in range(1, _SHOWN))
    assert shown[0] not in {item.asset.id for item in page.items}
    assert (await access.position_of(actors.guest, shown[0], sort="random", seed=_SEED)) is None


async def test_a_walk_goes_on_from_a_row_that_left_the_wall(
    access: Repository, actors: Actors, shown: list[str], temp_db: Database
) -> None:
    """A file whose kind is read anew between two pages leaves the wall, and no other is missed."""
    asked: dict[str, Any] = {
        "asset_filter": AssetFilter(where=Where("media_type", ("video",))),
        "sort": "random",
        "seed": _SEED,
        "limit": 5,
    }
    first = await access.visible_assets(actors.guest, **asked)
    following = await access.visible_assets(actors.guest, offset=5, **asked)
    last = first.items[-1].asset.id
    await temp_db.execute("UPDATE assets SET media_type = 'image' WHERE id = ?", (last,))
    after = await access.visible_assets(actors.guest, after=last, **asked)
    assert [one.asset.id for one in after.items] == [one.asset.id for one in following.items]


def test_the_keys_put_neighbours_apart_and_a_seed_apart_from_the_next() -> None:
    """Ids alike but for their last letters, as files imported together are, stand anywhere: the
    share of neighbours that stay neighbours is what chance leaves."""
    ids = np.array([f"01KZ{n:022d}".encode() for n in range(20_000)])
    places = [np.argsort(np.argsort(id_keys(ids, seed))) for seed in (1, 2, 2147483646)]
    for one in places:
        assert np.count_nonzero(np.abs(np.diff(one.astype(np.int64))) == 1) < 12
        # A quarter of the files, taken as they were imported, falls evenly over the wall.
        quarters = np.bincount(one[:5_000] // 5_000, minlength=4)
        assert np.all(np.abs(quarters - 1_250) < 160), quarters
    for before, after in pairwise(places):
        assert abs(np.corrcoef(before, after)[0, 1]) < 0.04
    assert np.array_equal(id_keys(ids[:3], 7), id_keys(ids, 7)[:3])


def test_the_many_states_draw_what_each_draws_alone() -> None:
    states = [0, 1, 1 << 63, (1 << 64) - 1, 0x0123456789ABCDEF]
    assert _each_drawn(np.array(states, dtype=np.uint64)).tolist() == [
        _drawn(state)[1] for state in states
    ]


@pytest.mark.parametrize(
    "ids",
    [
        [],
        ["01ABC"],
        ["01ABC", "01ABD", "01ABE"],
        ["a", "bcd", "ef"],
        ["a", "bcde", "f"],
        ["abc", "d", "e"],
    ],
)
def test_the_ids_in_one_text_are_read_whatever_their_lengths(ids: list[str]) -> None:
    assert [one.decode() for one in _ids_in(",".join(ids) or None)] == ids
