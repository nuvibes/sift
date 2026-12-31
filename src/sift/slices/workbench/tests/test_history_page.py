# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of a thing's History words the lines it shows and no others, and says them as the whole
thread does. A tag with 698 receipts worded every one of them to show 50."""

from __future__ import annotations

import json

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.access.history_entity import history_of_tag
from sift.kernel.access.history_line import PageOf
from sift.kernel.ids import new_id
from sift.kernel.vocabulary import KEPT_BY_THE_PRESS, RECEIPT_KEPT, Subject
from sift.kernel.workbench import DOER, Recorded, Worded, Workbench
from sift.slices.workbench.store import Store
from sift.slices.workbench.tests.test_worded import WordingQueue
from sift.testing.fixtures import create_user

RECEIPTS = 12
#: Taken back since, so each has a second line said from the first one's words.
TAKEN_BACK = (3, 8)
#: Its area has no words for it, so its stored title is said with the file's name in it.
STORED = 5
#: It settled a stash-box answer, whose own line may fold into it.
KEPT = 1


def _words(recorded: Recorded) -> Worded | None:
    number = recorded.detail
    if number == str(STORED):
        return None
    return Worded(said=(DOER, f" settled number {number}"), more=(f"Under number {number}",))


async def _tag_with_receipts(store: Store, user_id: str) -> str:
    tag_id = new_id()
    kept = {"subject": "tag", "local_id": tag_id, "box_id": "b1", "key": "name"}
    async with store.database.write() as connection:
        await connection.execute(
            "INSERT INTO tags (id, name, created_at) VALUES (?, 'Loop', 0)", (tag_id,)
        )
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at)"
            " VALUES ('a1', 'a1', 'image', 1, 'a.jpg', 0)"
        )
        for number in range(RECEIPTS):
            about = [Subject(kind="tag", id=tag_id)]
            if number == STORED:
                about.append(Subject(kind="asset", id="a1"))
            answers = [{**kept, "how": KEPT_BY_THE_PRESS}] if number == KEPT else []
            receipt = await store.record_on(
                connection,
                queue="things",
                user_id=user_id,
                title="Settled a disagreement here",
                detail=str(number),
                payload=json.dumps({RECEIPT_KEPT: answers}),
                subjects=about,
            )
            await connection.execute(
                "UPDATE workbench_decisions SET decided_at = ?, reversed_at = ? WHERE id = ?",
                (100 + number, 200 + number if number in TAKEN_BACK else None, receipt),
            )
    return tag_id


@pytest.mark.parametrize("role", [Role.ADMIN, Role.GUEST])
async def test_every_page_says_its_lines_as_the_whole_thread_does(
    store: Store, workbench: Workbench, admin: Viewer, role: Role
) -> None:
    tag_id = await _tag_with_receipts(store, admin.id)
    workbench.register(WordingQueue(words=_words))
    viewer = admin if role is Role.ADMIN else await create_user(store.database, role)
    whole = await history_of_tag(store.database, viewer, tag_id, bench=workbench)
    assert role is Role.GUEST or len(whole) == 1 + RECEIPTS + len(TAKEN_BACK)

    for limit in (1, 4, 50):
        for offset in range(len(whole) + 1):
            page = PageOf(offset, limit)
            lines = await history_of_tag(store.database, viewer, tag_id, bench=workbench, page=page)
            shown = page.among(len(whole))
            assert len(lines) == len(whole)
            assert lines[shown] == whole[shown]
            lines[shown] = []
            assert not any(one.pieces or one.more_pieces or one.detail for one in lines)


async def test_only_the_page_s_receipts_are_worded(
    store: Store, workbench: Workbench, admin: Viewer
) -> None:
    tag_id = await _tag_with_receipts(store, admin.id)
    seen: list[Recorded] = []
    workbench.register(WordingQueue(words=_words, seen=seen))

    lines = await history_of_tag(store.database, admin, tag_id, bench=workbench, page=PageOf(0, 4))

    # The newest four: the two acts taken back, each said from its receipt, and the last two.
    assert [one.what for one in lines[-4:]] == [
        "You settled number 10",
        "You settled number 11",
        "Undone: You settled number 3",
        "Undone: You settled number 8",
    ]
    assert {one.detail for one in seen} == {str(KEPT), "3", "8", "10", "11"}
