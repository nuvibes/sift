# SPDX-License-Identifier: AGPL-3.0-or-later
"""An act written under a receipt: what the door refuses, the press it is in, and the step that
gives an older record the column."""

from __future__ import annotations

import pytest

# Imported for its side effect: registering the record's tables, so a kernel database has them.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access.history_events import _FOLD_KEY, FEED_FOLD_GAP, FEED_UNDER_GAP
from sift.kernel.access.history_feed import acts_under, presses_recent
from sift.kernel.access.history_held_presses import HELD_DROPS
from sift.kernel.access.history_press_totals import (
    ROLLUP_TRIGGERS,
    TOTALS_DIFFERENCES,
    TOTALS_DROPS,
    TOTALS_TRIGGERS,
)
from sift.kernel.access.history_presses import _FOLD_GAP, PRESS_DIFFERENCES, PRESS_TRIGGERS
from sift.kernel.access.history_seen_presses import SEEN_DROPS
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import (
    Actor,
    LedgerError,
    Object,
    Reversal,
    place_under,
    record_event,
    record_press,
)
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import VIA_FOLDER, Subject
from sift.slices.workbench.schema import initialize_workbench

pytestmark = pytest.mark.anyio

# An act that folds with the next of its kind within the minute.
_FOLDER = Subject(kind="folder", id="01HX0000000000000000000008", name="below")
_RECEIPT = Reversal(queue="things", title="Decided a thing", detail="")


@pytest.fixture
async def record(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    return temp_db


async def _receipt(record: Database) -> str:
    async with record.write() as connection:
        return await record_event(
            connection, actor=Actor.sift(VIA_FOLDER), verb="decided", subject=[], receipt=_RECEIPT
        )


async def _act(record: Database, under: str | None) -> str:
    async with record.write() as connection:
        return await record_event(
            connection,
            actor=Actor.sift(VIA_FOLDER),
            verb="linked",
            subject=_FOLDER,
            object=Object(kind="folder", id="01HX0000000000000000000009", name="above"),
            under=under,
        )


async def _presses(record: Database) -> dict[str, str]:
    rows = await record.fetch_all("SELECT id, press_id FROM workbench_decisions")
    return {str(row["id"]): str(row["press_id"]) for row in rows}


async def test_an_act_is_written_under_a_receipt_that_is_there(record: Database) -> None:
    receipt = await _receipt(record)
    plain = await _act(record, None)

    with pytest.raises(LedgerError, match="not a receipt in the record"):
        await _act(record, "01HX0000000000000000000000")
    # An act that is no receipt is not one to write under either.
    with pytest.raises(LedgerError, match="not a receipt in the record"):
        await _act(record, plain)
    with pytest.raises(LedgerError, match="not a receipt in the record"):
        async with record.write() as connection:
            await record_press(
                connection,
                actor=Actor.sift(VIA_FOLDER),
                verb="linked",
                files=["01HX0000000000000000000001"],
                object=Object(kind="folder", id="01HX0000000000000000000002", name="a"),
                under=plain,
            )
    with pytest.raises(LedgerError, match="written under no other"):
        async with record.write() as connection:
            await record_event(
                connection,
                actor=Actor.sift(VIA_FOLDER),
                verb="decided",
                subject=[],
                receipt=_RECEIPT,
                under=receipt,
            )

    under = await _act(record, receipt)
    row = await record.fetch_one("SELECT under FROM workbench_decisions WHERE id = ?", (under,))
    assert row is not None and row["under"] == receipt


async def test_the_acts_under_a_receipt_are_one_press_apart_however_far_apart(
    record: Database,
) -> None:
    """Their press is neither the receipt's nor that of the same act written under nothing, and
    no gap parts it: a press filled behind itself over hours is still one."""
    receipt = await _receipt(record)
    other = await _receipt(record)
    first = await _act(record, receipt)
    plain = await _act(record, None)
    later = await _act(record, receipt)
    elsewhere = await _act(record, other)
    await record.execute(
        "UPDATE workbench_decisions SET decided_at = decided_at + ? WHERE id = ?",
        (FEED_FOLD_GAP * 1000, later),
    )

    presses = await _presses(record)

    assert presses[first] == presses[later]
    assert len({presses[first], presses[plain], presses[receipt], presses[elsewhere]}) == 4
    assert not await record.fetch_all(PRESS_DIFFERENCES)
    assert not await record.fetch_all(TOTALS_DIFFERENCES)


#: The rule of version 22: today's without what reads the column, and a rule that keys otherwise.
_KEY_22 = _FOLD_KEY.replace("  WHEN under IS NOT NULL THEN 'under|' || under\n", "")
_GAP_22 = _FOLD_GAP.replace(f"WHEN under IS NOT NULL THEN {FEED_UNDER_GAP} ", "")
_OTHER_RULE = ("verb || queue", "60")


@pytest.mark.parametrize("rule", [(_KEY_22, _GAP_22), _OTHER_RULE], ids=["same keys", "other keys"])
async def test_a_record_from_before_gains_the_column_and_keeps_its_presses(
    record: Database, rule: tuple[str, str]
) -> None:
    """The step from 22: the column and its index appear, the key is generated again from the
    rule that reads it, and the acts already there are in the presses they were in. Where the
    rule moved no act's key nothing is walked: every act keeps the label it had."""
    assert _KEY_22 != _FOLD_KEY and _GAP_22 != _FOLD_GAP
    receipt = await _receipt(record)
    acts = [await _act(record, None) for _ in range(3)]
    labels = await _presses(record)
    async with record.write() as connection:
        for statement in (
            # What a locked Hidden and a guest are told came after this version, and read the column.
            *HELD_DROPS,
            *SEEN_DROPS,
            *TOTALS_DROPS,
            "DROP INDEX ix_workbench_under",
            "DROP TRIGGER workbench_press_arrives",
            "DROP TRIGGER workbench_press_moves",
            "DROP TRIGGER workbench_press_goes",
            "DROP INDEX ix_workbench_fold",
            "DROP INDEX ix_workbench_openings",
            "DROP INDEX ix_workbench_closings",
            "DROP INDEX ix_workbench_closing_keys",
            "ALTER TABLE workbench_decisions DROP COLUMN fold_key",
            "ALTER TABLE workbench_decisions DROP COLUMN fold_gap",
            "ALTER TABLE workbench_decisions DROP COLUMN under",
            # The key as an older version generated it: a rule that does not read the column.
            splice(
                "ALTER TABLE workbench_decisions ADD COLUMN fold_key TEXT"
                " GENERATED ALWAYS AS ({{RULE}}) VIRTUAL",
                RULE=rule[0],
            ),
            splice(
                "ALTER TABLE workbench_decisions ADD COLUMN fold_gap INTEGER"
                " GENERATED ALWAYS AS ({{RULE}}) VIRTUAL",
                RULE=rule[1],
            ),
        ):
            await connection.execute(statement)

    for _ in range(2):
        async with record.write() as connection:
            await initialize_workbench(connection, 23)

    table = await record.fetch_one(
        "SELECT sql FROM sqlite_master WHERE name = 'workbench_decisions'"
    )
    assert table is not None and "'under|' || under" in str(table["sql"])
    assert await record.fetch_all("SELECT 1 FROM sqlite_master WHERE name = 'ix_workbench_under'")
    presses = await _presses(record)
    assert len({presses[one] for one in acts}) == 1 and presses[receipt] != presses[acts[0]]
    # A walk labels a press by its opening; a record whose keys stood is not walked.
    assert (presses == labels) == (rule is not _OTHER_RULE)
    triggers = await record.fetch_all("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    assert {name for name, _ddl in (*PRESS_TRIGGERS, *TOTALS_TRIGGERS, *ROLLUP_TRIGGERS)} <= {
        str(row["name"]) for row in triggers
    }
    assert not await record.fetch_all(PRESS_DIFFERENCES)
    assert not await record.fetch_all(TOTALS_DIFFERENCES)
    # And an act is written under the receipt after it, as on a new record.
    assert await _act(record, receipt)


_FILES = ("01HX0000000000000000000011", "01HX0000000000000000000012")
_ADMIN = Viewer(id="01HX000000000000000000ADMN", role=Role.ADMIN, show_hidden=False)


async def _pressed(record: Database) -> tuple[str, str]:
    """A receipt, one press on two files written under it, and the same press under nothing."""
    receipt = await _receipt(record)
    await record.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'ada', '', 'admin', 0)",
        (_ADMIN.id,),
    )
    async with record.write() as connection:
        for at, one in enumerate(_FILES):
            await connection.execute(
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                " added_at) VALUES (?, ?, 'image', 1, ?, 0)",
                (one, f"digest-{at}", f"{at}.jpg"),
            )
            await connection.execute(
                "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
                (_ADMIN.id, one),
            )
        for under in (receipt, None):
            await record_press(
                connection,
                actor=Actor.sift(VIA_FOLDER),
                verb="linked",
                files=_FILES,
                object=Object(kind="folder", id="01HX0000000000000000000002", name="a"),
                under=under,
            )
    return receipt, _FILES[0]


def _lines(presses: list) -> list[tuple[str | None, int | None]]:  # type: ignore[type-arg]
    return [
        (one.event.verb, None if one.under is None else one.under.subject_counts.get("asset"))
        for one in presses
    ]


async def test_the_feed_lists_the_acts_under_a_receipt_on_its_line_for_any_reader(
    record: Database,
) -> None:
    receipt, _file = await _pressed(record)
    guest = Viewer(id="01HX000000000000000000GVST", role=Role.GUEST, show_hidden=False)
    async with record.write() as connection:
        await connection.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (?, 'bo', '', 'guest', 0)",
            (guest.id,),
        )
        for one in _FILES:
            await connection.execute(
                "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
                (guest.id, one),
            )

    for viewer in (_ADMIN, guest):
        presses, total = await presses_recent(record, viewer)
        # The plain press and the receipt: the press under the receipt is on its line only.
        assert (_lines(presses), total) == ([("linked", None), ("decided", 2)], 2)
    assert len(await acts_under(record, _ADMIN, receipt)) == 1


async def test_what_is_under_a_receipt_is_read_through_the_vault(record: Database) -> None:
    receipt, file = await _pressed(record)

    await record.execute("UPDATE viewer_assets SET concealed = 1 WHERE asset_id = ?", (file,))
    presses, _total = await presses_recent(record, _ADMIN)
    assert _lines(presses) == [("linked", None), ("decided", 1)]

    await record.execute("UPDATE viewer_assets SET concealed = 1")
    presses, total = await presses_recent(record, _ADMIN)
    # Every file in Hidden: the press is told to nobody, and the receipt's line lists nothing.
    assert (_lines(presses), total) == ([("decided", None)], 1)
    assert await acts_under(record, _ADMIN, receipt) == []


async def test_acts_from_before_are_placed_under_a_receipt_and_nothing_else_is(
    record: Database,
) -> None:
    receipt = await _receipt(record)
    other = await _receipt(record)
    plain = await _act(record, None)
    held = await _act(record, other)

    async with record.write() as connection:
        placed = await place_under(
            connection, receipt, [plain, held, other, "01HX00000000000000000000NO"]
        )
        with pytest.raises(LedgerError, match="not a receipt in the record"):
            await place_under(connection, plain, [held])

    rows = await record.fetch_all("SELECT id, under FROM workbench_decisions")
    assert placed == 1
    assert {str(row["id"]): row["under"] for row in rows} == {
        receipt: None,
        other: None,
        plain: receipt,
        held: other,
    }
    assert not await record.fetch_all(PRESS_DIFFERENCES)
    assert not await record.fetch_all(TOTALS_DIFFERENCES)
