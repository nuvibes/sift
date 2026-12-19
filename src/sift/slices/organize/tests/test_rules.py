# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder's rule: one per folder, never one that would move a file a second time."""

from __future__ import annotations

import pytest

from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.slices.organize.rules import (
    HOLDS_A_TARGET,
    INSIDE_A_RULE,
    INSIDE_ITSELF,
    NO_FOLDER,
    RuleRefused,
    RuleStore,
    Spot,
    Timing,
)

from .conftest import Library

pytestmark = pytest.mark.anyio


async def _at(library_store: LibraryStore, library: Library, rel_path: str) -> str:
    if not rel_path:
        top = await library_store.root_folder(library.root.id)
        assert top is not None
        return top.id
    return (await library_store.upsert_folder(library.root.id, rel_path)).id


async def test_a_folder_has_one_rule_and_setting_it_again_changes_it(
    temp_db: Database, library_store: LibraryStore, managed: Library, second_managed: Library
) -> None:
    rules = RuleStore(temp_db, library_store)
    source = await _at(library_store, managed, "fast")
    first = await rules.put(
        source, await _at(library_store, second_managed, "a"), Timing.FINISHED, now=1
    )
    await rules.say(first.id, "waiting", waits=3, wait_until=99, now=2)

    second = await rules.put(
        source, await _at(library_store, second_managed, "b"), Timing.PRESSED, now=3
    )

    assert second.id == first.id
    assert (second.timing, second.said, second.waits, second.wait_until) == (
        Timing.PRESSED,
        None,
        0,
        0,
    )
    assert len(await rules.all()) == 1


@pytest.mark.parametrize(
    ("source", "target", "refusal"),
    [
        (("managed", "fast"), ("managed", "fast/inside"), INSIDE_ITSELF),
        (("managed", "fast"), ("managed", "fast"), INSIDE_ITSELF),
        (("managed", ""), ("second", "kept"), INSIDE_A_RULE),
        (("managed", ""), ("second", "elsewhere"), HOLDS_A_TARGET),
    ],
)
async def test_a_rule_that_would_move_a_file_twice_is_refused(
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    source: tuple[str, str],
    target: tuple[str, str],
    refusal: str,
) -> None:
    libraries = {"managed": managed, "second": second_managed}
    rules = RuleStore(temp_db, library_store)
    # A rule already there: `second/ruled` moves to `managed/other`.
    await rules.put(
        await _at(library_store, second_managed, "ruled"),
        await _at(library_store, managed, "other"),
        Timing.FINISHED,
        now=1,
    )
    if refusal == INSIDE_A_RULE:
        target = ("second", "ruled/kept")

    with pytest.raises(RuleRefused) as refused:
        await rules.put(
            await _at(library_store, libraries[source[0]], source[1]),
            await _at(library_store, libraries[target[0]], target[1]),
            Timing.FINISHED,
            now=2,
        )
    assert str(refused.value) == refusal


async def test_a_rule_naming_no_folder_is_refused(
    temp_db: Database, library_store: LibraryStore, managed: Library
) -> None:
    rules = RuleStore(temp_db, library_store)
    with pytest.raises(RuleRefused, match=NO_FOLDER):
        await rules.put(
            await _at(library_store, managed, ""), "no-such-folder", Timing.FINISHED, now=1
        )
    assert await rules.remove("no-such-rule") is False


def test_a_folder_holds_itself_and_what_is_inside_it_and_nothing_beside_it() -> None:
    top, fast = Spot("r", ""), Spot("r", "fast")
    assert top.holds("r", "anything/at/all") and not top.holds("other", "fast")
    assert fast.holds("r", "fast") and fast.holds("r", "fast/a.mp4")
    assert not fast.holds("r", "faster/a.mp4")
    assert (top.below("a/b.mp4"), fast.below("fast/a/b.mp4")) == ("a/b.mp4", "a/b.mp4")


async def test_a_target_is_a_folder_inside_a_library_folder_named_by_its_path(
    temp_db: Database, library_store: LibraryStore, managed: Library
) -> None:
    rules = RuleStore(temp_db, library_store)
    (managed.path / "kept" / "deep").mkdir(parents=True)

    deep = await rules.folder_at(str(managed.path / "kept" / "deep"))
    top = await rules.folder_at(str(managed.path))

    assert await rules.spot(deep) == Spot(managed.root.id, "kept/deep")
    assert await rules.spot(top) == Spot(managed.root.id, "")
    for nowhere in (managed.path / "not-there", managed.path.parent):
        with pytest.raises(RuleRefused, match="isn't in your library"):
            await rules.folder_at(str(nowhere))
