# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

from sift.kernel.vocabulary import KEPT_BY_TAKING_ANOTHER, KEPT_BY_THE_PRESS


def kept_answers(recorded: dict[str, Any]) -> list[dict[str, str]]:
    said = str(recorded.get("subject") or "")
    subject = "site" if said == "platform" else said
    local_id, key = str(recorded.get("local_id") or ""), str(recorded.get("key") or "")
    if not subject or not local_id or not key:
        return []

    def entry(box_id: str, how: str) -> dict[str, str]:
        return {"subject": subject, "local_id": local_id, "box_id": box_id, "key": key, "how": how}

    box_id = recorded.get("box_id")
    if isinstance(box_id, str) and box_id:
        return [entry(box_id, KEPT_BY_THE_PRESS)]
    listed = recorded.get("set_aside")
    return [
        entry(one["box_id"], KEPT_BY_TAKING_ANOTHER)
        for one in (listed if isinstance(listed, list) else [])
        if isinstance(one, dict) and isinstance(one.get("box_id"), str) and one["box_id"]
    ]
