# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the picks leave out before Start, and why.

The fault this guards: a person picked whole with a mark on them sends nothing of theirs, and the
figure before Start is right (it is the offer's own read) with nothing on screen to say why it is
so much smaller than the picks. The answer names every pick that wears a mark and counts the rest,
through the same filters and the same vault-shut read the offer makes, so nothing in Hidden is ever
counted.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fastapi import HTTPException

from sift.kernel.access import Role, Viewer
from sift.kernel.access.catalog import (
    refused_for_swaps_among,
    refusers_among,
    refusers_of_file,
    refusers_of_folder,
)
from sift.kernel.access.viewer import Concealment
from sift.slices.swap import refusal
from sift.slices.swap.models import Chosen, KeptOutFile, KeptOutFiles, Offer, RefusedBy, WeighSwap
from sift.slices.swap.router import left_out_of_picks, weigh_picks
from sift.slices.swap.router_keep_out import kept_from_swaps
from sift.slices.swap.tests.test_offer import Library, _NoFilters, _SavedFilters, library  # noqa: F401
from sift.slices.swap.weight import LeftOutBy, Weight, left_out, left_out_files, weigh
from sift.testing.fixtures import hide

pytestmark = pytest.mark.unit


async def _left_out(lib: Library, chosen: list[Chosen]) -> tuple[tuple[LeftOutBy, ...], int]:
    return await left_out(lib.access, lib.db, _NoFilters(), lib.admin, chosen)


async def test_a_pick_with_nothing_marked_on_it_counts_what_a_mark_above_keeps_back(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    # The person's files: `p1` and `p2` go; `local` (its own switch) and `local_tag` (a tag kept
    # local) stay; `vaulted` is in Hidden and is counted nowhere.
    named, other = await _left_out(library, [Chosen(kind="person", id=ids["person"])])
    assert named == ()
    assert other == 2


async def test_what_a_mark_above_keeps_back_is_read_past_one_page(
    library: Library,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The files a mark elsewhere keeps back are read a wall's page at a time: with a page of one
    file, both of the person's are still counted, each once."""
    from sift.slices.swap import weight as weight_module

    monkeypatch.setattr(weight_module, "MAX_PAGE_SIZE", 1)
    named, other = await _left_out(library, [Chosen(kind="person", id=library.ids["person"])])
    assert (named, other) == ((), 2)


async def test_a_marked_pick_that_reaches_no_file_is_not_named(
    library: Library,  # noqa: F811
) -> None:
    """A mark on a tag nothing is filed under keeps nothing back, so there is nothing to explain."""
    await library.db.execute(
        "INSERT INTO tags (id, name, name_sort, created_at, keep_from_swaps)"
        " VALUES ('empty-tag', 'unused', 'unused', 0, 1)"
    )
    marked = await _left_out(library, [Chosen(kind="tag", id="empty-tag")])
    assert marked == ((), 0)
    kept = await _left_out(library, [Chosen(kind="tag", id=library.ids["kept_tag"])])
    assert [(one.name, one.files) for one in kept[0]] == [("private", 1)], "the same read names one"


async def test_a_pick_kept_local_is_named_with_every_file_it_keeps_back(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    await library.db.execute("UPDATE people SET keep_local = 1 WHERE id = ?", (ids["person"],))
    person = Chosen(kind="person", id=ids["person"])
    named, other = await _left_out(library, [person])
    # Every file of theirs this viewer sees with the vault shut: four, and never the hidden one.
    assert named == (
        LeftOutBy(kind="person", id=ids["person"], name="Juno Pellerin", mark="local", files=4),
    )
    # The two the tag and the file's own switch keep back are the person's too: explained already.
    assert other == 0
    weight = await weigh(library.access, library.db, _NoFilters(), library.admin, [person])
    assert (weight.files, weight.left_out, weight.left_out_other) == (0, named, 0)


async def test_a_pick_marked_dont_swap_is_named_and_the_others_still_counted(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    await library.db.execute("UPDATE sites SET keep_from_swaps = 1 WHERE id = ?", (ids["site"],))
    chosen = [Chosen(kind="site", id=ids["site"]), Chosen(kind="person", id=ids["person"])]
    named, other = await _left_out(library, chosen)
    # The Site reaches `s1` and `p1`; its mark keeps both back.
    assert named == (
        LeftOutBy(kind="site", id=ids["site"], name="Northlight Media", mark="swap", files=2),
    )
    # The person is not marked: what keeps their `local` and `local_tag` back is on something
    # else, and `p1` is the Site's, explained already.
    assert other == 2


async def test_a_pick_in_hidden_is_named_like_any_other(library: Library) -> None:  # noqa: F811
    # Hidden decides what a screen shows, not what a swap carries: the mark on the file does.
    ids = library.ids
    await library.db.execute(
        "UPDATE assets SET keep_from_swaps = 1 WHERE id = ?", (ids["vaulted"],)
    )
    named, other = await _left_out(library, [Chosen(kind="asset", id=ids["vaulted"])])
    assert [(one.kind, one.mark, one.files) for one in named] == [("asset", "swap", 1)]
    assert other == 0
    # Nobody to read as: nothing named, nothing counted.
    gone = Viewer(id="nobody", role=Role.ADMIN)
    person = Chosen(kind="person", id=ids["person"])
    assert await left_out(library.access, library.db, _NoFilters(), gone, [person]) == ((), 0)


async def test_a_single_file_marked_is_named_by_its_name(library: Library) -> None:  # noqa: F811
    ids = library.ids
    await library.db.execute("UPDATE assets SET keep_from_swaps = 1 WHERE id = ?", (ids["p1"],))
    picks = [Chosen(kind="asset", id=ids["p1"]), Chosen(kind="asset", id=ids["p1"])]
    named, other = await _left_out(library, picks)
    assert [(one.kind, one.mark, one.files) for one in named] == [("asset", "swap", 1)]
    assert other == 0


async def test_the_route_says_the_weight_and_what_is_left_out(library: Library) -> None:  # noqa: F811
    by = LeftOutBy(kind="person", id="p", name="Juno Pellerin", mark="local", files=5679)

    class _Sessions:
        async def weigh(self, viewer: Any, chosen: Any) -> Weight:
            return Weight(files=14, bytes=2_220_000_000, left_out=(by,), left_out_other=3)

    answer = await weigh_picks(
        WeighSwap(chosen=[Chosen(kind="person", id="p")]),
        _Sessions(),  # type: ignore[arg-type]
        library.admin,
    )
    assert (answer.files, answer.bytes, answer.left_out_other) == (14, 2_220_000_000, 3)
    assert [one.model_dump() for one in answer.left_out] == [
        {"kind": "person", "id": "p", "name": "Juno Pellerin", "mark": "local", "files": 5679}
    ]


# --- the marks swap mode draws ---------------------------------------------------------------------


async def test_a_page_of_files_says_which_will_not_go_by_either_mark_from_anywhere_above(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    page = [ids[name] for name in ("p1", "p2", "s1", "t1", "local", "local_tag")]
    # The file's own Kept local and a tag kept local above one: both marks, both ways in.
    assert await refused_for_swaps_among(library.db, page) == {ids["local"], ids["local_tag"]}
    await library.db.execute("UPDATE sites SET keep_from_swaps = 1 WHERE id = ?", (ids["site"],))
    # "Don't swap" on a Site reaches the files filed under its usernames, and nothing else.
    assert await refused_for_swaps_among(library.db, page) == {
        ids["local"],
        ids["local_tag"],
        ids["s1"],
        ids["p1"],
    }
    assert await refused_for_swaps_among(library.db, []) == set()


async def test_a_file_says_what_above_it_keeps_it_out_and_by_which_mark(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    await library.db.execute("UPDATE people SET keep_from_swaps = 1 WHERE id = ?", (ids["person"],))
    await library.db.execute("UPDATE sites SET keep_local = 1 WHERE id = ?", (ids["site"],))
    above = await refusers_of_file(library.db, ids["p1"])
    assert [(one.kind, one.id, one.kept_local) for one in above] == [
        ("person", ids["person"], False),
        ("site", ids["site"], True),
    ]
    assert await refusers_of_file(library.db, ids["t1"]) == []
    assert await refusers_of_file(library.db, "") == []

    # The route names them as the reader may see them, and says the file's own switches apart.
    answer = await kept_from_swaps("asset", ids["p1"], library.access, library.db, library.admin)
    assert (answer.kept_out, answer.kept_out_here, answer.kept_local_here) == (True, False, False)
    assert [(one.kind, one.name, one.mark) for one in answer.by] == [
        ("person", "Juno Pellerin", "swap"),
        ("site", "Northlight Media", "local"),
    ]
    own = await kept_from_swaps("asset", ids["local"], library.access, library.db, library.admin)
    # Its own Kept local, said apart from the person above it, who keeps it out as well.
    assert own.kept_local_here is True
    assert [one.name for one in own.by] == ["Juno Pellerin"]
    # An entity answers for itself alone, so it names nothing above it.
    person = await kept_from_swaps(
        "person", ids["person"], library.access, library.db, library.admin
    )
    assert (person.kept_out_here, person.by) == (True, [])


async def test_what_keeps_a_file_out_is_never_named_to_a_reader_who_cannot_see_it(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    await library.db.execute("UPDATE people SET keep_from_swaps = 1 WHERE id = ?", (ids["person"],))
    await hide(library.db, "person", ids["person"], library.admin.id)
    named = await refusal.refused_by(library.access, library.db, library.admin, "asset", ids["p1"])
    assert named == [RefusedBy(kind="person", id=None, name=None, mark="swap")]
    assert refusal.why_by(named) == "Kept out by a person"
    opened = await library.access.load_viewer(library.admin.id, show_hidden=True)
    assert opened is not None
    (seen,) = await refusal.refused_by(library.access, library.db, opened, "asset", ids["p1"])
    assert (seen.id, seen.name) == (ids["person"], "Juno Pellerin")


async def test_a_page_of_files_says_what_keeps_each_out_as_one_file_asked_alone_does(
    library: Library,  # noqa: F811
) -> None:
    """One rule read two ways: a page's answer is each file's own answer, after its own mark."""
    ids = library.ids
    await library.db.execute("UPDATE people SET keep_from_swaps = 1 WHERE id = ?", (ids["person"],))
    await library.db.execute(
        "INSERT INTO sites (id, name, name_sort, created_at, keep_local)"
        " VALUES ('above', 'Cedar Vale', 'c', 0, 1)"
    )
    await library.db.execute("UPDATE sites SET parent_id = 'above' WHERE id = ?", (ids["site"],))
    await library.db.execute("UPDATE folders SET keep_local = 1 WHERE id = 'f1'")
    page = [ids[name] for name in ("p1", "s1", "t1", "local", "local_tag")]
    among = await refusers_among(library.db, page)
    for one in page:
        above = [found for found in among[one] if found.kind != "asset"]
        assert above == await refusers_of_file(library.db, one), library.name_of(one)
    assert {found.kind for found in among[ids["p1"]]} == {"person", "site", "folder"}
    own = [found for found in among[ids["local"]] if found.kind == "asset"]
    assert [found.kept_local for found in own] == [True]
    assert [found for found in among[ids["p1"]] if found.kind == "asset"] == []
    assert await refusers_among(library.db, []) == {}
    assert await refusers_of_folder(library.db, "") == []


async def test_the_files_left_out_are_named_with_what_keeps_each_out(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    reads = (library.access, library.db, _NoFilters(), library.admin)
    person = [Chosen(kind="person", id=ids["person"])]
    local = KeptOutFile(id=ids["local"], name=f"{ids['local']}.mp4", mark="local", by=[])
    tagged = KeptOutFile(
        id=ids["local_tag"],
        name=f"{ids['local_tag']}.mp4",
        by=[RefusedBy(kind="tag", id=ids["kept_tag"], name="private", mark="local")],
    )
    both = await left_out_files(*reads, person, offset=0, limit=50)
    assert both.total == 2
    assert sorted(both.files, key=lambda one: one.mark or "") == [tagged, local]
    second = await left_out_files(*reads, person, offset=1, limit=1)
    assert (second.files, second.total) == (both.files[1:], 2)
    past = await left_out_files(*reads, person, offset=2, limit=50)
    assert (past.files, past.total) == ([], 2)
    # Two are counted; one is named on the figure itself.
    assert (await weigh(*reads, person)).left_out_file is None
    await library.db.execute("UPDATE assets SET keep_local = 0 WHERE id = ?", (ids["local"],))
    weight = await weigh(*reads, person)
    assert (weight.left_out_other, weight.left_out_file) == (1, tagged)


async def test_a_left_out_file_or_what_keeps_it_out_in_locked_hidden_has_no_name(
    library: Library,  # noqa: F811
) -> None:
    """A swap reads with Hidden open, and its screen may be read with Hidden locked."""
    ids = library.ids
    # Before the hide: the person's own files are what a mark above keeps back.
    await library.db.execute("UPDATE assets SET keep_local = 0 WHERE id = ?", (ids["local"],))
    await hide(library.db, "asset", ids["local_tag"], library.admin.id)
    await hide(library.db, "tag", ids["kept_tag"], library.admin.id)
    person = [Chosen(kind="person", id=ids["person"])]
    nameless = KeptOutFile(
        id=None, name=None, by=[RefusedBy(kind="tag", id=None, name=None, mark="local")]
    )
    # Left out of every wall, or drawn there as a locked tile: no name either way.
    for reader in (library.admin, replace(library.admin, concealment=Concealment.PLACEHOLDER)):
        locked = await weigh(library.access, library.db, _NoFilters(), reader, person)
        assert (locked.left_out_other, locked.left_out_file) == (1, nameless)
    opened = await library.access.load_viewer(library.admin.id, show_hidden=True)
    assert opened is not None
    unlocked = await weigh(library.access, library.db, _NoFilters(), opened, person)
    assert unlocked.left_out_file is not None
    assert unlocked.left_out_file.name == f"{ids['local_tag']}.mp4"
    assert [one.name for one in unlocked.left_out_file.by] == ["private"]


async def test_the_route_reads_a_page_of_the_files_left_out(library: Library) -> None:  # noqa: F811
    asked: list[Any] = []

    class _Sessions:
        async def left_out_files(self, viewer: Any, chosen: Any, **page: int) -> KeptOutFiles:
            asked.append((viewer, [one.id for one in chosen], page))
            return KeptOutFiles(total=7)

    body = WeighSwap(chosen=[Chosen(kind="person", id="p")])
    answer = await left_out_of_picks(body, _Sessions(), library.admin, 5, 20)  # type: ignore[arg-type]
    assert answer.total == 7
    assert asked == [(library.admin, ["p"], {"offset": 5, "limit": 20})]
    two = WeighSwap(chosen=[Chosen(kind="filter", id="a"), Chosen(kind="filter", id="b")])
    with pytest.raises(HTTPException) as refused:
        await left_out_of_picks(two, _Sessions(), library.admin, 0, 20)  # type: ignore[arg-type]
    assert refused.value.status_code == 422


async def test_a_pick_that_is_gone_is_neither_named_nor_counted(library: Library) -> None:  # noqa: F811
    assert await _left_out(library, [Chosen(kind="asset", id="01NOTHING0000000000000000")]) == (
        (),
        0,
    )


async def test_a_name_is_none_for_a_file_the_reader_cannot_open(library: Library) -> None:  # noqa: F811
    assert (
        await refusal.name_for(library.access, library.admin, "asset", "01NOTHING0000000000000000")
        is None
    )


async def test_the_manifest_before_start_names_each_collection_and_photo_set_picked(
    library: Library,  # noqa: F811
) -> None:
    """Before a swap starts: the offer's groups, a group per Collection and Photo Set picked (an offer does
    not carry them), the picks a mark keeps out, and what the other side would learn."""
    from sift.slices.swap.weight import _picked

    ids = library.ids
    picks = [
        Chosen(kind="person", id=ids["person"]),
        Chosen(kind="collection", id=ids["collection"]),
        Chosen(kind="photo_set", id=ids["photo_set"]),
        Chosen(kind="tag", id=ids["kept_tag"]),
    ]
    weight = await weigh(library.access, library.db, _NoFilters(), library.admin, picks)
    groups = {one.key: one for one in weight.groups}
    assert groups[f"collection:{ids['collection']}"].name == "kept"
    assert groups[f"photo_set:{ids['photo_set']}"].kind == "photo_set"
    assert any(one.state == "left_out" and one.left_out == "local" for one in weight.groups)
    assert weight.learns is not None and weight.learns.people == 1
    # Each file is listed once: under its person, its Site, or the Collection or Photo Set picked.
    assert sum(one.files for one in weight.groups if one.state != "left_out") == weight.files
    nobody = Viewer(id="nobody", role=Role.ADMIN)
    assert await _picked(library.access, nobody, picks, Offer()) == ([], set())


async def test_a_picked_collections_files_are_not_listed_again_as_other_files(
    library: Library,  # noqa: F811
) -> None:
    ids = library.ids
    collection = Chosen(kind="collection", id=ids["collection"])
    alone = await weigh(library.access, library.db, _NoFilters(), library.admin, [collection])
    assert [(one.kind, one.files) for one in alone.groups] == [("collection", 1)]
    assert alone.files == 1

    # A file picked beside the Collection is still listed, by itself.
    picks = [collection, Chosen(kind="tag", id=ids["tag"])]
    beside = await weigh(library.access, library.db, _NoFilters(), library.admin, picks)
    listed = {one.kind: one for one in beside.groups}
    assert set(listed) == {"collection", "loose"}
    assert [one.key for one in listed["loose"].sample] == [ids["t1"]]
    assert (listed["loose"].files, listed["loose"].bytes, listed["loose"].more) == (1, 100, 0)


async def test_a_saved_filter_past_what_a_search_holds_is_named(
    library: Library,  # noqa: F811
) -> None:
    """Such a filter finds no file, so its name and the most it is past are the reason."""
    for saved_id, name, query in (
        ("many", "everywhere", "&".join(["tags=beach"] * 33)),
        ("wordy", "harbor", "tags=" + "a" * 201),
        ("short", "beach", "tags=beach"),
    ):
        await library.db.execute(
            "INSERT INTO saved_searches (id, user_id, kind, name, query, created_at)"
            " VALUES (?, ?, 'asset', ?, ?, 0)",
            (saved_id, library.admin.id, name, query),
        )
    search = _SavedFilters(library.db, library.access)
    picks = [Chosen(kind="filter", id=one) for one in ("many", "wordy", "short")]
    weight = await weigh(library.access, library.db, search, library.admin, picks)
    assert [(one.id, one.name, one.past, one.most) for one in weight.too_long] == [
        ("many", "everywhere", "filters", 32),
        ("wordy", "harbor", "value", 200),
    ]
    assert weight.files == 1, "the filter that can be read still finds its file"
