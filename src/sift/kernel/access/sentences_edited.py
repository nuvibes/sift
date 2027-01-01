# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from sift.kernel.access.field_changed import field_changed
from sift.kernel.access.sentences_ledger import (
    COVER_OBJECTS,
    FIELD_WORDS,
    Said,
    _edited_words,
    cover_changed,
    edited_folded,
)
from sift.kernel.access.sentences_pieces import (
    SIFT,
    Line,
    Piece,
    and_then,
    files,
    many,
    said,
)
from sift.kernel.access.sentences_retired import retired_words
from sift.kernel.access.sentences_things import KIND_BEFORE
from sift.kernel.text import non_empty_str
from sift.kernel.vocabulary import UPDATE_TO

if TYPE_CHECKING:
    from sift.kernel.settings_registry import Setting

_NOT_A_FIELD = frozenset(
    {
        "before",
        "after",
        "key",
        "more",
        "fields",
        "field",
        "code",
        "cover",
        "box",
        "box_id",
        "from",
        "under_floor",
        "before_kept",
    }
)


def passes_of(payload: Mapping[str, object]) -> list[str]:
    passes = payload.get("passes")
    return [one for one in passes if isinstance(one, str)] if isinstance(passes, list) else []


def fields_of(payload: Mapping[str, object]) -> list[str]:
    listed_now = payload.get("fields")
    fields = (
        [str(one.get("field")) for one in listed_now if isinstance(one, Mapping)]
        if isinstance(listed_now, list)
        else []
    )
    if not fields and isinstance(payload.get("field"), str):
        fields = [str(payload["field"])]
    if not fields:
        fields = [str(key) for key in payload if key not in _NOT_A_FIELD]
    return fields


_COVER_OF_KINDS = frozenset({"photo_set", "collection", "tag", "site", "song"})


def _cover_of(by: str, picture: Line, whose: Line, kind: str | None) -> Line:
    if kind in _COVER_OF_KINDS:
        return said(by, " chose ", picture, " as the cover of ", KIND_BEFORE[kind], whose)
    return said(by, " chose ", picture, " as ", whose, "'s cover")


def number_changed(payload: Mapping[str, object]) -> tuple[str, str] | None:
    after = non_empty_str(payload.get("number_after"))
    if after is None:
        return None
    site = non_empty_str(payload.get("number_site"))
    what = f"the {site} ID" if site else "the ID"
    before = non_empty_str(payload.get("number_before"))
    if before is None:
        return f"set {what}", f" to {after}"
    return f"changed {what}", f" from {before} to {after}"


def _edited_line(
    by: str,
    *,
    subjects: Line,
    object_line: Line,
    object_kind: str | None,
    fields: Sequence[str],
    fields_kind: str | None,
    payload: Mapping[str, object],
    task: str | None = None,
) -> Said:
    if object_kind in COVER_OBJECTS and object_line:
        if by == SIFT and task == "faces" and object_kind == "asset":
            return Said(said(by, " chose ", subjects, "'s face in ", object_line, " as the cover"))
        return Said(_cover_of(by, object_line, subjects, fields_kind))
    cover = non_empty_str(payload.get("cover"))
    if cover is not None:
        box = non_empty_str(payload.get("box"))
        return Said(said(by, " ", cover_changed(cover, box), " of ", subjects))
    number = number_changed(payload) or field_changed(payload, FIELD_WORDS)
    if number is not None:
        return Said(said(by, f" {number[0]} of ", subjects, number[1]))
    folded = edited_folded(fields, fields_kind)
    what = _what_was_edited(fields, fields_kind, folded)
    if not what:
        return Said(said(by, " edited ", subjects), folded=folded)
    return Said(said(by, f" edited {what} of ", subjects), folded=folded)


def _what_was_edited(
    fields: Sequence[str],
    fields_kind: str | None,
    folded: tuple[str, tuple[str, ...]] | None,
) -> str:
    named = _edited_words(fields, fields_kind)
    if not fields:
        return ""
    if folded is not None:
        return folded[0]
    if named is not None:
        return and_then(named)
    return "1 detail" if len(fields) == 1 else f"{many(len(fields))} details"


def _value_said(stored: object, key: object = None) -> str | None:
    import json

    from sift.kernel.settings_registry import get_registered, get_removed

    if not isinstance(stored, str):
        return None
    if isinstance(key, str) and get_removed(key) is not None:
        return None
    try:
        value = json.loads(stored)
    except ValueError:
        return None
    declared = get_registered(key) if isinstance(key, str) else None
    if declared is not None and declared.names_a_tunnel:
        return None
    return _plain_value_said(value, declared)


def _plain_value_said(value: object, declared: Setting | None) -> str | None:
    if isinstance(value, bool):
        return "on" if value else "off"
    if declared is not None and declared.choices and declared.choice_labels:
        for choice, label in zip(declared.choices, declared.choice_labels, strict=False):
            if choice == value:
                return label
    if isinstance(value, int):
        return _number_said(value, declared)
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, str):
        return value or None
    return None


def _number_said(value: int, declared: Setting | None) -> str:
    if value == 0 and declared is not None and declared.automatic_label:
        return declared.automatic_label
    unit = declared.unit if declared is not None else None
    if unit:
        return f"{value:,}{unit}" if unit == "%" else f"{value:,} {unit}"
    return f"{value:,}"


def setting_changed(by: str, setting: Piece, payload: Mapping[str, object]) -> Line:
    key = payload.get("key")
    before = _value_said(payload.get("before"), key) or non_empty_str(payload.get("before_said"))
    after = _value_said(payload.get("after"), key) or non_empty_str(payload.get("after_said"))
    release = non_empty_str(payload.get(UPDATE_TO))
    if release is not None:
        by = f"The update to {release}"
    if before is not None and after is not None:
        return said(by, " changed ", setting, f" from {before} to {after}")
    if after is not None:
        return said(by, " changed ", setting, f" to {after}")
    return said(by, " changed ", setting)


def _took(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} s"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, left = divmod(minutes, 60)
    return f"{hours} h {left} min" if left else f"{hours} h"


def _count_in(payload: Mapping[str, object], key: str) -> int | None:
    value = payload.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _ran_line(
    by: str,
    run: Line,
    payload: Mapping[str, object],
    failed: Line = (),
    only: Piece | None = None,
) -> Line:
    seconds = _count_in(payload, "seconds")
    reported = _dry_run_said(payload)
    if reported is not None:
        took = f" in {_took(seconds)}" if seconds is not None else ""
        return said(by, " did a dry run", took, ": ", reported)
    extent: list[Line] = []
    if file_count := _count_in(payload, "files"):
        extent.append(said(only or files(file_count)))
    arrived = _count_in(payload, "new")
    if arrived is not None and file_count:
        count = f"{many(arrived)} new" if arrived else "none new"
        extent.append(said(count if only is None else "new" if arrived else "not new"))
    if failed:
        extent.append(failed)
    listed_now: Line = ()
    for one in extent:
        listed_now = said(listed_now or ":", " " if not listed_now else ", ", one)
    outcome = payload.get("outcome")
    if payload.get("stopped") is True or outcome == "canceled":
        took = f" for {_took(seconds)}" if seconds is not None else ""
        return said(by, " ran ", run, took, ", which ended early", listed_now)
    if payload.get("interrupted") is True:
        took = f" for {_took(seconds)}" if seconds is not None else ""
        return said(by, " ran ", run, took, ", until Sift was closed", listed_now)
    if outcome == "failed":
        took = f" for {_took(seconds)}" if seconds is not None else ""
        return said(by, " ran ", run, took, ", which failed")
    took = f" in {_took(seconds)}" if seconds is not None else ""
    did = _run_said(payload)
    if did is not None and not extent:
        return said(by, " ran ", run, took, ": ", did)
    return said(by, " ran ", run, took, listed_now)


def _run_said(payload: Mapping[str, object]) -> str | None:
    note = payload.get("said")
    done = payload.get("outcome") == "done"
    if done and isinstance(note, str) and note.strip() and not note.startswith("{"):
        return retired_words(note.strip())
    return None


def _dry_run_said(payload: Mapping[str, object]) -> str | None:
    note = payload.get("said")
    if not isinstance(note, str) or not note.startswith("{"):
        return None
    try:
        held = json.loads(note)
    except ValueError:
        return None
    if isinstance(held, dict) and held.get("dry") == 1 and isinstance(held.get("said"), str):
        head = held.get("head")
        return head if isinstance(head, str) and head else str(held["said"])
    return None
