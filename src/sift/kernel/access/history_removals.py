# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from typing import TYPE_CHECKING

from sift.kernel.access import sentences as say
from sift.kernel.access.history_boxes import (
    _BOX_TABLES,
    _FILES_PER_READ,
    _folded,
    stash_box_tables_in,
)
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.vocabulary import VIA_STASH

if TYPE_CHECKING:
    from sift.kernel.access.history_events import LedgerEvent

_TAKE_BACKS_OF = """
SELECT s.subject_id AS asset_id, d.decided_at AS at, d.payload AS payload,
       d.object_name AS box
  FROM workbench_decision_subjects s
  JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = 'asset' AND s.subject_id IN (?*)
   AND d.verb = 'removed' AND d.object_kind = 'box'
"""

_ANSWERS_OF = """
SELECT m.asset_id AS asset_id, b.name AS box, m.state AS state, m.payload AS payload
  FROM asset_stash_box_matches m
  JOIN stash_boxes b ON b.id = m.box_id
 WHERE m.asset_id IN (?*)
"""

_ALIASES_OF: Mapping[str, str] = {
    "person": "SELECT person_id AS id, alias FROM people_aliases WHERE person_id IN (?*)",
    "tag": "SELECT tag_id AS id, alias FROM tag_aliases WHERE tag_id IN (?*)",
    "site": "SELECT site_id AS id, alias FROM site_aliases WHERE site_id IN (?*)",
}

_SAME_ACT_SLACK = 2

_FIELD_OF_KIND: Mapping[str, str] = {"person": "people", "tag": "tags", "site": "site"}


def _answer_names(stored: object, kind: str) -> set[str]:
    with suppress(TypeError, ValueError):
        held = json.loads(str(stored))
        records = held if isinstance(held, list) else [held]
        names: set[str] = set()
        for record in records:
            fields = record.get("fields") if isinstance(record, Mapping) else None
            if not isinstance(fields, Mapping):
                continue
            value = fields.get(_FIELD_OF_KIND.get(kind, ""))
            names |= _folded(value)
            if kind == "site":
                accounts = fields.get("accounts")
                for one in accounts if isinstance(accounts, list) else ():
                    if isinstance(one, Mapping):
                        names |= _folded(one.get("site"))
        return names
    return set()


def _receipt_boxes(row: Row, asset_id: str) -> list[str]:
    payload = say.payload_of(None if row["payload"] is None else str(row["payload"]))
    raw = payload.get("boxes")
    by_file = payload.get("by_file")
    if isinstance(by_file, Mapping) and isinstance(by_file.get(asset_id), list):
        raw = by_file[asset_id]
    if isinstance(raw, list) and raw:
        return [str(one) for one in raw if one]
    return [] if row["box"] is None else [str(row["box"])]


def _is_box_removal(event: LedgerEvent) -> bool:
    return (
        event.verb == "unlinked"
        and event.actor_kind == "sift"
        and event.actor_id == VIA_STASH
        and event.object is not None
    )


async def removals_named(
    database: Database, drawn: Sequence[LedgerEvent], page_file: str | None = None
) -> list[LedgerEvent]:
    owed = [one for one in drawn if _is_box_removal(one) and _answer_of(one) is None]
    files = sorted({file for one in owed if (file := _file_of(one, page_file)) is not None})
    present = {str(row["name"]) for row in await database.fetch_all(_BOX_TABLES)}
    if not files or not stash_box_tables_in(present):
        return list(drawn)
    receipts: dict[str, list[Row]] = {}
    answers: dict[str, list[Row]] = {}
    for begin in range(0, len(files), _FILES_PER_READ):
        chunk = files[begin : begin + _FILES_PER_READ]
        query, params = in_clause(_TAKE_BACKS_OF, chunk)
        for row in await database.fetch_all(query, params):
            receipts.setdefault(str(row["asset_id"]), []).append(row)
        query, params = in_clause(_ANSWERS_OF, chunk)
        for row in await database.fetch_all(query, params):
            answers.setdefault(str(row["asset_id"]), []).append(row)
    aliases = await _aliases_of(database, owed)
    named: dict[str, list[str]] = {}
    for one in owed:
        file = _file_of(one, page_file)
        if file is None or one.object is None:
            continue
        boxes = _boxes_of_removal(
            one.at,
            one.object.kind,
            _folded(one.object.name) | aliases.get((one.object.kind, one.object.id), set()),
            receipts.get(file, []),
            answers.get(file, []),
            file,
        )
        if boxes:
            named[one.id] = boxes
    if not named:
        return list(drawn)
    return [
        replace(one, payload=_with_answer_of(one.payload, named[one.id]))
        if one.id in named
        else one
        for one in drawn
    ]


def _boxes_of_removal(
    at: int,
    kind: str,
    wanted: set[str],
    receipts: Sequence[Row],
    answers: Sequence[Row],
    file: str,
) -> list[str]:
    same_act = [row for row in receipts if abs(int(row["at"]) - at) <= _SAME_ACT_SLACK]
    if same_act:
        boxes = list(dict.fromkeys(b for row in same_act for b in _receipt_boxes(row, file)))
        if len(boxes) == 1:
            return boxes
        said = {
            str(row["box"])
            for row in answers
            if str(row["box"]) in boxes and wanted & _answer_names(row["payload"], kind)
        }
        return [one for one in boxes if one in said]
    applied = sorted({str(row["box"]) for row in answers if row["state"] == "applied"})
    return applied if len(applied) == 1 else []


async def _aliases_of(
    database: Database, owed: Sequence[LedgerEvent]
) -> dict[tuple[str, str], set[str]]:
    present = {str(row["name"]) for row in await database.fetch_all(_ALIAS_TABLES)}
    out: dict[tuple[str, str], set[str]] = {}
    for kind, statement in _ALIASES_OF.items():
        ids = sorted({one.object.id for one in owed if one.object and one.object.kind == kind})
        if not ids or _ALIAS_TABLE[kind] not in present:
            continue
        for begin in range(0, len(ids), _FILES_PER_READ):
            query, params = in_clause(statement, ids[begin : begin + _FILES_PER_READ])
            for row in await database.fetch_all(query, params):
                out.setdefault((kind, str(row["id"])), set()).update(_folded(row["alias"]))
    return out


_ALIAS_TABLE: Mapping[str, str] = {
    "person": "people_aliases",
    "tag": "tag_aliases",
    "site": "site_aliases",
}
_ALIAS_TABLES = (
    "SELECT name FROM sqlite_master WHERE type = 'table'"
    " AND name IN ('people_aliases', 'tag_aliases', 'site_aliases')"
)


def _file_of(event: LedgerEvent, page_file: str | None) -> str | None:
    return next((one.id for one in event.subjects if one.kind == "asset"), page_file)


def _answer_of(event: LedgerEvent) -> object:
    return say.payload_of(event.payload).get(say.ANSWER_OF) or None


def _with_answer_of(stored: str | None, boxes: list[str]) -> str:
    return json.dumps({**say.payload_of(stored), say.ANSWER_OF: boxes})
