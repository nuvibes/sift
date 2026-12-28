# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a viewer can reach, and what the app says when they cannot. The one judgement is `after`'s
choice between two reasons: backwards, it would offer an Unlock button no PIN can satisfy."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import HTTPException, status

from sift.kernel.access import Actionable, Concealment, Repository, Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.reach import (
    MOST_LEFT_NAMED,
    OUT_OF_REACH,
    OUT_OF_REACH_MANY,
    VAULT_LOCKED,
    VAULT_LOCKED_MANY,
    BulkWriteDone,
    FileLeft,
    FileNamed,
    files_left,
    naming_the_one,
    require_reachable,
    vault_locked,
)
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.unit


def _missing() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "not found")


def test_nothing_skipped_carries_no_reason_at_all() -> None:
    """Nothing skipped carries no reason: a sentence beside a zero explains nothing."""
    done = BulkWriteDone.after(Actionable(allowed=("a", "b"), concealed=(), refused=()), 2)

    assert done == BulkWriteDone(changed=2, skipped=0, reason=None, vault_locked=False)


def test_the_vault_wins_when_a_selection_was_skipped_for_both_reasons() -> None:
    """When both happened, the vault is the reason said: a PIN is something a person can act on."""
    done = BulkWriteDone.after(
        Actionable(allowed=("a",), concealed=("b",), refused=("c",)), changed=1
    )

    assert done.reason == VAULT_LOCKED
    assert done.vault_locked is True
    assert done.skipped == 2, "both are counted even though only one is named"


def test_a_refusal_that_is_not_the_vault_offers_nothing_to_unlock() -> None:
    """A refusal that is not the vault offers nothing to unlock."""
    done = BulkWriteDone.after(Actionable(allowed=(), concealed=(), refused=("c",)), changed=0)

    assert (done.reason, done.vault_locked) == (OUT_OF_REACH, False)


def test_both_wordings_are_sent_together_or_neither_is() -> None:
    """The plural and singular wordings are sent together or not at all, or the screen prints a
    sentence about one file beside a count of three."""
    vault = BulkWriteDone.after(Actionable(allowed=(), concealed=("a",), refused=()), changed=0)
    gone = BulkWriteDone.after(Actionable(allowed=(), concealed=(), refused=("b",)), changed=0)
    clean = BulkWriteDone.after(Actionable(allowed=("c",), concealed=(), refused=()), changed=1)

    assert (vault.reason, vault.reason_many) == (VAULT_LOCKED, VAULT_LOCKED_MANY)
    assert (gone.reason, gone.reason_many) == (OUT_OF_REACH, OUT_OF_REACH_MANY)
    assert (clean.reason, clean.reason_many) == (None, None)


def test_each_plural_is_a_different_sentence_from_its_singular() -> None:
    """Each plural differs from its singular."""
    assert VAULT_LOCKED_MANY != VAULT_LOCKED
    assert OUT_OF_REACH_MANY != OUT_OF_REACH


def test_the_two_reasons_are_different_sentences() -> None:
    """The two reasons are different sentences: one carries a button."""
    assert VAULT_LOCKED != OUT_OF_REACH


def test_the_single_item_refusal_is_a_423_that_says_hidden() -> None:
    """The single-item refusal is a 423 whose detail says Hidden; a HEAD has no body, so the client
    reads the status too."""
    refusal = vault_locked()

    assert refusal.status_code == status.HTTP_423_LOCKED
    assert refusal.detail == VAULT_LOCKED
    assert "unlock hidden" in str(refusal.detail).lower()


def test_the_count_of_skipped_items_comes_from_both_piles() -> None:
    """`skipped` counts both piles."""
    both = Actionable(allowed=("a",), concealed=("b", "c"), refused=("d",))

    assert both.skipped == 3


# --- the single-item refusal, which needs a repository to ask


class _Answers:
    """Just enough repository for the DECISION under test; the queries are `test_access.py`'s."""

    def __init__(self, *, opens: bool, concealed: bool) -> None:
        self._opens = opens
        self._concealed = concealed
        self.asked_whether_concealed = False

    async def open_asset(self, viewer: object, asset_id: str) -> object | None:
        return SimpleNamespace(id=asset_id) if self._opens else None

    async def is_concealed(self, user_id: str, asset_id: str) -> bool:
        self.asked_whether_concealed = True
        return self._concealed


def _viewer(*, show_hidden: bool = False) -> Viewer:
    return Viewer(id="01HX000000000000000000000A", role=Role.ADMIN, show_hidden=show_hidden)


async def test_something_reachable_comes_straight_back_and_costs_no_second_read() -> None:
    """Something reachable comes straight back: the vault question is on the refusal path only."""
    answers = _Answers(opens=True, concealed=False)

    got = await require_reachable(cast(Repository, answers), _viewer(), "a1", _missing)

    assert got == "a1"
    assert answers.asked_whether_concealed is False


async def test_a_concealed_file_is_a_423_for_the_user_concealing_it() -> None:
    with pytest.raises(HTTPException) as refused:
        await require_reachable(
            cast(Repository, _Answers(opens=False, concealed=True)), _viewer(), "a1", _missing
        )

    assert refused.value.status_code == status.HTTP_423_LOCKED


async def test_anything_else_is_the_CALLER_S_OWN_404_and_not_one_written_here() -> None:
    """Anything else is the CALLER's own 404, never one written here: two spellings would tell an
    unplugged drive from a file that never existed."""
    mine = HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")

    with pytest.raises(HTTPException) as refused:
        await require_reachable(
            cast(Repository, _Answers(opens=False, concealed=False)),
            _viewer(),
            "a1",
            lambda: mine,
        )

    assert refused.value is mine


async def test_a_viewer_with_the_vault_already_open_is_never_asked_about_it() -> None:
    """A viewer whose vault is open is never asked about it."""
    answers = _Answers(opens=False, concealed=True)

    with pytest.raises(HTTPException) as refused:
        await require_reachable(
            cast(Repository, answers), _viewer(show_hidden=True), "a1", _missing
        )

    assert refused.value.status_code == status.HTTP_404_NOT_FOUND
    assert answers.asked_whether_concealed is False


# --- naming files in an answer, only where this viewer may read the name


async def test_the_files_a_write_left_are_named_once_each_in_the_order_given(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    left = await files_left(
        access, temp_db, actors.admin, [world.twin, world.solo, world.twin, new_id()]
    )

    assert left == [
        FileLeft(asset_id=world.twin, name="twin.mp4"),
        FileLeft(asset_id=world.solo, name="solo.mp4"),
    ]
    assert await files_left(access, temp_db, actors.guest, [world.solo]) == []


async def test_a_file_in_hidden_is_named_only_while_hidden_is_unlocked(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """A viewer shown locked placeholders is told a file is there, and still not its name."""
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    unlocked = replace(actors.admin, show_hidden=True)
    placeholders = replace(actors.admin, concealment=Concealment.PLACEHOLDER)

    async def named(viewer: Viewer) -> list[str]:
        left = await files_left(access, temp_db, viewer, [world.solo, world.twin])
        return [one.name for one in left]

    assert await named(actors.admin) == ["twin.mp4"]
    assert await named(placeholders) == ["twin.mp4"]
    assert await named(unlocked) == ["solo.mp4", "twin.mp4"]


async def test_one_answer_asks_about_no_more_files_than_it_names() -> None:
    asked: list[list[str]] = []

    class Nowhere:
        async def standing_of(self, viewer: Viewer, asset_ids: list[str]) -> dict[str, bool]:
            asked.append(asset_ids)
            return {}

    repository, unread = cast(Repository, Nowhere()), cast(Database, object())
    ids = [f"a{at}" for at in range(MOST_LEFT_NAMED + 1)]

    assert await files_left(repository, unread, _viewer(), []) == []
    assert asked == []
    assert await files_left(repository, unread, _viewer(), ids) == []
    assert asked == [ids[:MOST_LEFT_NAMED]]


async def test_a_press_that_added_one_file_names_it_and_any_other_count_names_none(
    world: World, temp_db: Database
) -> None:
    done = BulkWriteDone(changed=1, skipped=2, reason=OUT_OF_REACH, vault_locked=False)

    one = await naming_the_one(temp_db, done, [world.solo, world.solo])
    assert one.only == FileNamed(id=world.solo, name="solo.mp4")
    assert (one.changed, one.skipped, one.reason) == (1, 2, OUT_OF_REACH)

    for landed in ([world.solo, world.twin], [], [new_id()]):
        assert (await naming_the_one(temp_db, done, landed)).only is None
