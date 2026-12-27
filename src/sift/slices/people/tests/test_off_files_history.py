# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking a person off a file is one line in History, on the file's page and on the person's.

The act leaves a receipt and a refusal row. The receipt tells the act; the refusal is drawn only
where no receipt on the page does.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sift.slices.people import off_files, service_files
from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    read,
    share,
    sign_in,
    write,
)
from sift.slices.people.tests.test_off_files import _third

pytestmark = [pytest.mark.integration]

ADA = "Ada Lovelace"
BRYN = "Bryn Calloway"

#: Midday, so a few seconds either way is the same day. Every receipt is recorded later than this,
#: as one is that waited its turn to be written.
NOON = int(time.mktime((2026, 3, 4, 12, 0, 0, 0, 0, -1)))


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The moment a press says it was made, set by hand."""
    hand = SimpleNamespace(now=NOON, monotonic=time.monotonic)
    hand.time = lambda: hand.now
    monkeypatch.setattr(off_files, "time", hand)
    return hand


def _take_off(client: TestClient, files: list[str], *people: str) -> list[str]:
    answer = assign(client, files, list(people), add=False)
    assert answer.status_code == 200, answer.text
    return list(answer.json()["decision_ids"])


def _refused(client: TestClient, asset_id: str, person_id: str, at: int = NOON - 60) -> None:
    """A refusal from before removals had receipts."""
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at)"
                " VALUES (?, ?, ?)",
                (asset_id, person_id, at),
            )
        ],
    )


def _said(items: list[dict[str, object]]) -> list[str]:
    """The lines about somebody being off a file, and any Undo of one."""
    lines = [str(one["what"]) for one in items]
    return sorted(one for one in lines if " removed " in one or "marked as not in" in one)


def _on_file(client: TestClient, asset_id: str) -> list[str]:
    page = client.get(f"/api/assets/{asset_id}/history").json()
    assert page["total"] == len(page["items"])
    return _said(page["items"])


def _on_person(client: TestClient, person_id: str) -> list[str]:
    answer = client.get(f"/api/people/{person_id}/history")
    assert answer.status_code == 200, answer.text
    return _said(answer.json()["items"])


REMOVED = "You removed Ada Lovelace from shared.mp4"
OLDER = "Ada Lovelace was marked as not in private.mp4"


def test_one_act_is_one_line_on_both_pages(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.shared], [ada])
    [receipt] = _take_off(client, [library.shared], ada)

    assert _on_file(client, library.shared) == [REMOVED]
    assert _on_person(client, ada) == [REMOVED]
    # The press's own totals count acts, and the act is the one line drawn.
    totals = read(
        db_path(client),
        "SELECT t.acts, t.standing FROM workbench_press_totals t"
        " JOIN workbench_decisions d ON d.press_id = t.press_id WHERE d.id = ?",
        (receipt,),
    )
    assert totals == [{"acts": 1, "standing": 1}]


def test_a_refusal_with_no_receipt_keeps_its_line(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    _refused(client, library.private, ada)

    assert _on_file(client, library.private) == [OLDER]
    assert _on_person(client, ada) == [OLDER]

    _refused(client, library.shared, ada)
    assert _on_person(client, ada) == ["Ada Lovelace was marked as not in 2 files"]


def test_an_older_refusal_and_a_receipt_are_a_line_each(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    """The day's count drops by the refusals a receipt tells and by no other."""
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, BRYN)
    third = _third(client, library)
    _refused(client, library.private, ada)
    _refused(client, library.shared, bryn)
    assign(client, [library.shared], [ada])
    _take_off(client, [library.shared], ada)

    assert _on_file(client, library.shared) == [
        "Bryn Calloway was marked as not in shared.mp4",
        REMOVED,
    ]
    assert _on_person(client, ada) == [OLDER, REMOVED]

    _refused(client, third, ada)
    assert _on_person(client, ada) == ["Ada Lovelace was marked as not in 2 files", REMOVED]


def test_undo_leaves_the_receipt_s_line_and_no_other(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.shared], [ada])
    [receipt] = _take_off(client, [library.shared], ada)
    assert client.post(f"/api/workbench/decisions/{receipt}/undo", json={}).json()["undone"]

    items = client.get(f"/api/assets/{library.shared}/history").json()["items"]
    [line] = [one for one in items if one["what"] == REMOVED]
    assert line["reversed"] is True
    assert [one["kind"] for one in items if one["kind"] in ("undone", "ruled_out")] == ["undone"]
    items = client.get(f"/api/people/{ada}/history").json()["items"]
    assert [one["kind"] for one in items if one["what"] == REMOVED] == ["decided"]
    assert [one["kind"] for one in items if one["kind"] in ("undone", "ruled_out")] == ["undone"]


def test_a_receipt_taken_back_tells_no_refusal(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    """Whatever refusal stands after an Undo was not that receipt's."""
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.shared], [ada])
    [receipt] = _take_off(client, [library.shared], ada)
    client.post(f"/api/workbench/decisions/{receipt}/undo", json={})
    _refused(client, library.shared, ada, at=NOON)

    marked = "Ada Lovelace was marked as not in shared.mp4"
    assert marked in _on_file(client, library.shared)
    assert marked in _on_person(client, ada)


def test_a_receipt_that_was_forgotten_gives_the_refusal_its_line_back(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.private], [ada])
    [receipt] = _take_off(client, [library.private], ada)
    write(db_path(client), [("DELETE FROM workbench_decisions WHERE id = ?", (receipt,))])

    assert _on_file(client, library.private) == [OLDER]
    assert _on_person(client, ada) == [OLDER]


def test_two_people_taken_off_in_one_second_are_a_line_each(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, BRYN)
    assign(client, [library.shared], [ada, bryn])
    _take_off(client, [library.shared], ada, bryn)

    other = "You removed Bryn Calloway from shared.mp4"
    assert _on_file(client, library.shared) == [REMOVED, other]
    assert _on_person(client, ada) == [REMOVED]
    assert _on_person(client, bryn) == [other]


def test_a_receipt_tells_nobody_else_s_refusal_of_that_second(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, BRYN)
    assign(client, [library.shared], [ada])
    _take_off(client, [library.shared], ada)
    _refused(client, library.shared, bryn, at=NOON)

    marked = "Bryn Calloway was marked as not in shared.mp4"
    assert _on_file(client, library.shared) == [marked, REMOVED]
    assert _on_person(client, bryn) == [marked]


def test_taken_off_named_again_and_taken_off_again_is_two_lines(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.shared], [ada])
    _take_off(client, [library.shared], ada)
    assign(client, [library.shared], [ada])

    # Named again: the removal's receipt takes in neither the naming nor its line.
    for page in (
        client.get(f"/api/assets/{library.shared}/history").json()["items"],
        client.get(f"/api/people/{ada}/history").json()["items"],
    ):
        assert _said(page) == [REMOVED]
        assert [one["kind"] for one in page if one["kind"] == "named"] == ["named"]

    clock.now += 5
    _take_off(client, [library.shared], ada)
    assert _on_file(client, library.shared) == [REMOVED, REMOVED]
    assert _on_person(client, ada) == [REMOVED, REMOVED]


def test_a_refusal_of_another_second_is_not_the_receipt_s(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    """A press on a file already without the person writes a refusal and no receipt."""
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.shared], [ada])
    _take_off(client, [library.shared], ada)
    clock.now += 5
    assert _take_off(client, [library.shared], ada) == []

    marked = "Ada Lovelace was marked as not in shared.mp4"
    assert _on_file(client, library.shared) == [marked, REMOVED]
    assert _on_person(client, ada) == [marked, REMOVED]


def test_a_selection_folds_the_files_its_receipt_names_across_its_pages(
    client: TestClient, library: Library, clock: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file in the selection that never held the person is not on the receipt."""
    monkeypatch.setattr(service_files, "PAGE_FIRST", 1)
    monkeypatch.setattr(service_files, "PAGE_MOST", 1)
    sign_in(client)
    ada = make_person(client, ADA)
    third = _third(client, library)
    assign(client, [library.shared, third], [ada])
    assert len(_take_off(client, [library.shared, library.private, third], ada)) == 1

    several = "You removed Ada Lovelace from 2 files"
    assert _on_person(client, ada) == [OLDER, several]
    assert _on_file(client, library.private) == [OLDER]
    [on_third] = _on_file(client, third)
    assert "marked as not in" not in on_third


def test_a_merged_person_s_removal_is_still_one_line(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada, bryn = make_person(client, ADA), make_person(client, BRYN)
    assign(client, [library.shared], [ada])
    _take_off(client, [library.shared], ada)
    merged = client.post("/api/people/merge", json={"people": [ada], "into": bryn})
    assert merged.status_code == 200, merged.text

    [on_file] = _on_file(client, library.shared)
    [on_person] = _on_person(client, bryn)
    assert on_file == on_person
    assert " removed " in on_file


def test_a_guest_is_told_of_the_shared_file_alone(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    """The receipt names a file the guest may not see, so it isn't drawn and tells nothing."""
    sign_in(client)
    ada = make_person(client, ADA)
    third = _third(client, library)
    # The person stays on a shared file, or the guest has no such page.
    assign(client, [library.shared, library.private, third], [ada])
    _take_off(client, [library.shared, library.private], ada)

    guest = sign_in(client, "guest")
    share(client, library.shared, guest)
    share(client, third, guest)

    marked = "Ada Lovelace was marked as not in shared.mp4"
    assert _on_person(client, ada) == [marked]
    assert _on_file(client, library.shared) == [marked]
    assert client.get(f"/api/assets/{library.private}/history").status_code == 404


def test_a_file_in_a_locked_hidden_is_neither_named_nor_counted(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.shared, library.private], [ada])
    _take_off(client, [library.private], ada)
    _take_off(client, [library.shared], ada)
    hidden = client.put(f"/api/assets/{library.private}/vault", json={"vault": True})
    assert hidden.status_code == 204, hidden.text

    assert _on_person(client, ada) == [REMOVED]
    assert "private.mp4" not in client.get(f"/api/people/{ada}/history").text
    assert client.get(f"/api/assets/{library.private}/history").status_code == 404


def test_a_receipt_whose_record_cannot_be_read_tells_nothing(
    client: TestClient, library: Library, clock: SimpleNamespace
) -> None:
    sign_in(client)
    ada = make_person(client, ADA)
    assign(client, [library.private], [ada])
    [receipt] = _take_off(client, [library.private], ada)
    write(
        db_path(client),
        [("UPDATE workbench_decisions SET payload = 'x' WHERE id = ?", (receipt,))],
    )

    removed = "You removed Ada Lovelace from private.mp4"
    assert _on_file(client, library.private) == [OLDER, removed]
    assert _on_person(client, ada) == [OLDER, removed]
