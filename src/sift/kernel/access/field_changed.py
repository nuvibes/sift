# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.text import non_empty_str

PLAIN = frozenset({"title", "release_date", "production_date", "site_code", "music"})


def field_changed(
    payload: Mapping[str, object], words: Mapping[str, str]
) -> tuple[str, str] | None:
    listed = payload.get("fields")
    if not isinstance(listed, list) or len(listed) != 1 or not isinstance(listed[0], Mapping):
        return None
    one = listed[0]
    field = one.get("field")
    if not isinstance(field, str) or field not in PLAIN or not {"before", "after"} <= one.keys():
        return None
    before, after = one["before"], one["after"]
    if not all(value is None or isinstance(value, str) for value in (before, after)):
        return None
    what = words.get(field, field)
    was, now = non_empty_str(before), non_empty_str(after)
    if now is None:
        return f"cleared {what}", ""
    if was is None:
        return f"set {what}", f" to {now}"
    return f"changed {what}", f" from {was} to {now}"
