# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page in Closest match order read from its words: the files, the order and the total of the
walk that sorts every match, for a narrow filter beside broad words at the price of the filter."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, cast

import pytest

import sift.kernel.selections.schema  # noqa: F401 (a selection's pages are read)
from sift.kernel.access import (
    RELEVANCE,
    AllOf,
    AnyOf,
    AssetFilter,
    Effect,
    Node,
    Not,
    ObjectType,
    Repository,
    Viewer,
    Where,
    fts_contains,
)
from sift.kernel.access.repository.read_closest_pages import _LISTS, ClosestPages, _is_a_list
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.search_index import index_assets
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, counts_caught_up
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

#: Files holding the word, and as many as a fifth of them that do not.
_FILES = 60
_PLAIN = 12


async def _more(db: Database, root_id: str, names: list[str], start: int) -> list[str]:
    made = [new_id() for _ in names]
    async with db.write() as c:
        for n, (asset_id, name) in enumerate(zip(made, names, strict=True), start):
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, size_bytes,"
                " added_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    asset_id,
                    f"digest-{asset_id}",
                    "image" if n % 3 else "video",
                    name,
                    100 + n,
                    n % 5,
                ),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
                (new_id(), asset_id, root_id, name, name),
            )
    await counts_caught_up(db)
    return made


def _names(count: int, start: int = 0) -> list[str]:
    """Names holding the word once or twice, so scores tie and differ, a few with a short word."""
    return [
        f"harbour {'harbour ' if n % 2 else ''}{'zq ' if n % 7 == 0 else ''}{n:05d}.mp4"
        for n in range(start, start + count)
    ]


@pytest.fixture
async def root(temp_db: Database) -> str:
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
        (root_id,),
    )
    return root_id


async def _mark(db: Database, viewer: Viewer, files: list[str]) -> None:
    for asset_id in files:
        await db.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, updated_at)"
            " VALUES (?, ?, 1, 4, 0)",
            (asset_id, viewer.id),
        )


async def _hide(db: Database, viewer: Viewer, asset_id: str) -> None:
    await db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, updated_at) VALUES (?, ?, 1, 0)"
        " ON CONFLICT (asset_id, user_id) DO UPDATE SET hidden = 1",
        (asset_id, viewer.id),
    )


@pytest.fixture
async def library(
    access: Repository, actors: Actors, temp_db: Database, root: str
) -> dict[str, Any]:
    made = await _more(temp_db, root, _names(_FILES), 0)
    plain = await _more(temp_db, root, [f"plain {n}.mp4" for n in range(_PLAIN)], _FILES)
    await index_assets(temp_db, rebuild=True)
    tag = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, 'evening', 0)", (tag,)
    )
    for asset_id in (*made[::9], plain[0]):
        await temp_db.execute(
            "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at)"
            " VALUES (?, ?, 'manual', 0)",
            (asset_id, tag),
        )
    for asset_id in (*made[:45], *plain[:5]):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    for viewer in (actors.admin, actors.guest):
        # The guest's marks reach past what is shared with them.
        await _mark(temp_db, viewer, [*made[3:50:6], plain[1]])
    return {"made": made, "plain": plain, "tag": tag}


def _asked(*beside: Node, text: str = "harbour") -> AssetFilter:
    words = [Where("text_match")]
    if fts_contains(text) is not None:
        words.append(Where("text_contains"))
    return AssetFilter(where=AllOf((*beside, *words)), text=text)


async def _page(
    db: Database, viewer: Viewer, asked: AssetFilter, **more: Any
) -> tuple[tuple[int, int, list[str]], Counted]:
    counted = Counted(db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        words = await reads.word_matches(viewer, asked)
        counted.steps, counted.texts = 0, []
        page = await reads.visible_assets(
            viewer, asset_filter=asked, sort=RELEVANCE, words=words, **more
        )
        return (page.total, page.total_bytes, [item.asset.id for item in page.items]), counted
    finally:
        counted.connection.close()


async def _same(
    monkeypatch: pytest.MonkeyPatch, db: Database, viewer: Viewer, asked: AssetFilter, **more: Any
) -> tuple[tuple[int, int, list[str]], Counted]:
    """The page, checked against the walk that sorts every match."""

    async def walked(*_: Any, **__: Any) -> None:
        return None

    read, counted = await _page(db, viewer, asked, **more)
    with monkeypatch.context() as patched:
        patched.setattr(ClosestPages, "_closest", walked)
        assert read == (await _page(db, viewer, asked, **more))[0]
    return read, counted


def _beside(library: dict[str, Any]) -> dict[str, tuple[Node, ...]]:
    tagged = Where("tags", (library["tag"],))
    return {
        "nothing": (),
        "favorite": (Where("favorite"),),
        "rated": (Where("rating_min", (3,)),),
        "tagged": (tagged,),
        "two lists": (tagged, Where("favorite")),
        "a list and more": (Where("favorite"), Where("size_min", (110,))),
        "not a list": (Not(Where("favorite")),),
        "either": (AnyOf((Where("favorite"), tagged)),),
        "a kind": (Where("media_type", ("image",)),),
        "a file": (Where("assets", (library["made"][5], library["plain"][0])),),
        "none": (Where("viewed"),),
    }


@pytest.mark.parametrize("who", ["admin", "guest", "open vault"])
@pytest.mark.parametrize("text", ["harbour", "harbour zq", "harbour walk"])
async def test_every_filter_beside_words_shows_what_the_sorted_walk_shows(
    actors: Actors,
    temp_db: Database,
    library: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    who: str,
    text: str,
) -> None:
    viewer = actors.guest if who == "guest" else actors.admin
    for asset_id in (library["made"][3], library["made"][8], library["plain"][1]):
        await _hide(temp_db, viewer, asset_id)
    if who == "open vault":
        viewer = replace(viewer, show_hidden=True)
    totals = {}
    for name, beside in _beside(library).items():
        for page in ({"limit": 5}, {"limit": 5, "offset": 7}, {"limit": 200}):
            read, _ = await _same(monkeypatch, temp_db, viewer, _asked(*beside, text=text), **page)
            totals[name] = read[0]
        await _same(monkeypatch, temp_db, viewer, _asked(*beside), limit=8, count_total=False)
        await _same(monkeypatch, temp_db, viewer, _asked(*beside), limit=8, hidden_only=True)
        await _same(monkeypatch, temp_db, viewer, _asked(*beside), limit=1, hidden_only=True)
    if text == "harbour":
        assert 0 == totals["none"] < totals["two lists"] < totals["favorite"] < totals["nothing"]


@pytest.mark.parametrize("who", ["admin", "guest"])
async def test_words_most_files_hold_are_read_from_the_nearest(
    actors: Actors,
    temp_db: Database,
    library: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    who: str,
) -> None:
    viewer = actors.admin if who == "admin" else actors.guest

    def by_the_rest(counted: Counted) -> bool:
        return any("rest(files, bytes)" in text for text in counted.texts)

    held = library["made"][1]
    await _hide(temp_db, viewer, held)
    for seen in (viewer, replace(viewer, show_hidden=True)):
        for offset in (0, 9, 40):
            read, counted = await _same(
                monkeypatch, temp_db, seen, _asked(), limit=4, offset=offset
            )
            assert by_the_rest(counted)
            assert not any("COUNT(*) FROM kept_files" in text for text in counted.texts)
            assert (held in read[2]) <= seen.show_hidden
    past, counted = await _same(monkeypatch, temp_db, viewer, _asked(), limit=4, offset=500)
    assert past[2] == [] and not by_the_rest(counted)
    await temp_db.execute(
        "INSERT INTO jobs (id, type, state, payload, created_at, updated_at)"
        " VALUES (?, 'delete_files', 'queued', ?, 0, 0)",
        (new_id(), json.dumps({"asset_ids": library["made"][20:23]})),
    )
    leaving, _ = await _same(monkeypatch, temp_db, viewer, _asked(), limit=4)
    assert leaving[0] == (_FILES if who == "admin" else 45) - 4


@pytest.mark.parametrize("why", ["owed", "refilled", "not_indexed"])
async def test_a_total_the_stored_counts_cannot_answer_is_counted(
    actors: Actors,
    temp_db: Database,
    root: str,
    library: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    why: str,
) -> None:
    if why == "not_indexed":
        await _more(temp_db, root, ["harbour late.mp4"], 900)
    else:
        if why == "owed":
            await temp_db.execute(
                "INSERT INTO visibility_owed (asset_id, user_id, owed) VALUES (?, ?, 1)",
                (library["made"][0], actors.admin.id),
            )
        else:
            await temp_db.execute(
                "INSERT INTO visibility_refill (after, user_id) VALUES ('', ?)", (actors.admin.id,)
            )
        await temp_db.execute("UPDATE viewer_stats SET permitted = permitted - 7")
    await _same(monkeypatch, temp_db, actors.admin, _asked(), limit=4)


async def test_two_lists_with_two_values_keep_each_its_own(
    actors: Actors, temp_db: Database, library: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    beside = (
        Where("tags", (library["tag"],)),
        Where("rating_min", (3,)),
        Where("rating_max", (4,)),
    )
    read, _ = await _same(monkeypatch, temp_db, actors.admin, _asked(*beside), limit=50)
    assert read[0] == 3


async def test_a_viewer_with_no_counts_is_shown_nothing(
    actors: Actors, temp_db: Database, library: dict[str, Any]
) -> None:
    await temp_db.execute("DELETE FROM viewer_assets WHERE user_id = ?", (actors.admin.id,))
    await temp_db.execute("DELETE FROM viewer_stats WHERE user_id = ?", (actors.admin.id,))
    assert (await _page(temp_db, actors.admin, _asked(), limit=4))[0] == (0, 0, [])


@pytest.mark.parametrize("analysed", [True, False], ids=["analysed", "never-analysed"])
async def test_a_narrow_filter_beside_broad_words_does_not_pay_for_the_words(
    actors: Actors, temp_db: Database, root: str, analysed: bool
) -> None:
    """The same few favorites beside words matching four times the files: nothing more where there
    are none, and a glance at each match, never its score or its file, where there are some."""

    async def strip(beside: Node) -> int:
        asked = _asked(beside)
        read, counted = await _page(temp_db, actors.admin, asked, limit=8, count_total=False)
        assert len(read[2]) == (3 if beside.key == "favorite" else 0)  # type: ignore[union-attr]
        return counted.steps

    first = await _more(temp_db, root, _names(300), 0)
    await index_assets(temp_db, rebuild=True)
    await _mark(temp_db, actors.admin, first[:3])
    if analysed:
        await temp_db.execute("ANALYZE")
    few = {key: await strip(Where(key)) for key in ("favorite", "viewed")}
    await _more(temp_db, root, _names(900, 300), 300)
    await index_assets(temp_db, rebuild=True)
    if analysed:
        await temp_db.execute("ANALYZE")
    many = {key: await strip(Where(key)) for key in ("favorite", "viewed")}
    assert many["viewed"] <= few["viewed"] + 20
    assert (many["favorite"] - few["favorite"]) / 900 <= 10


async def test_a_page_of_broad_words_reads_few_of_their_files(
    actors: Actors, temp_db: Database, root: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Names of many lengths, so few files tie with the nearest.
    await _more(temp_db, root, [f"harbour {'x' * (n % 199)} {n}.mp4" for n in range(300)], 0)
    await index_assets(temp_db, rebuild=True)
    _, counted = await _same(monkeypatch, temp_db, actors.admin, _asked(), limit=5)

    async def walked(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(ClosestPages, "_closest", walked)
    _, sorted_whole = await _page(temp_db, actors.admin, _asked(), limit=5)
    assert counted.steps < sorted_whole.steps / 3


async def test_a_guests_files_they_are_not_shown_cost_them_nothing(
    access: Repository, actors: Actors, temp_db: Database, root: str
) -> None:
    """The word in many files kept from them, or in none more, takes a guest the same steps."""
    shared = await _more(temp_db, root, _names(20), 0)
    await index_assets(temp_db, rebuild=True)
    for asset_id in shared:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    await _mark(temp_db, actors.guest, shared[:4])
    asked = [_asked(), _asked(Where("favorite"))]
    alone = [(await _page(temp_db, actors.guest, one, limit=8))[1].steps for one in asked]
    await _more(temp_db, root, _names(400, 20), 20)
    await index_assets(temp_db)
    beside = [(await _page(temp_db, actors.guest, one, limit=8))[1].steps for one in asked]
    assert beside == alone


def test_a_list_is_a_whole_condition_reading_nothing_of_the_file_it_tests() -> None:
    assert _is_a_list("a.id IN (SELECT t.asset_id FROM asset_tags t WHERE (1))")
    assert not _is_a_list("EXISTS (SELECT 1)")
    assert not _is_a_list("a.id IN (SELECT 1) AND EXISTS (SELECT 1)")
    assert not _is_a_list("a.id IN (SELECT t.asset_id FROM asset_tags t WHERE t.x = a.id)")
    assert not _is_a_list("a.id IN (SELECT 1")
    assert {"favorite", "people", "tags", "folder", "rating_min", "collections"} <= _LISTS
    assert not {"media_type", "unnamed_face", "size_min", "title"} & _LISTS
