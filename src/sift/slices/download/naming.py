# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from sift.kernel.naming import TOKEN, TOKENS, Facts, fill, free_name

_TOKEN = TOKEN
_free_name = free_name

DEFAULT_TEMPLATE = ""


_TOOL_ID = re.compile(r"(?P<name>[^ \[\]]+) \[(?P<id>[^ \[\]]+)\]")


def without_tool_id(stem: str) -> str:
    found = _TOOL_ID.fullmatch(stem)
    return stem if found is None else found.group("name")


def tool_id(stem: str) -> str | None:
    found = _TOOL_ID.fullmatch(stem)
    if found is None or found.group("id") == found.group("name"):
        return None
    return found.group("id")


async def rename(path: Path, template: str, facts: Facts) -> Path:
    stem = fill(template, facts) or without_tool_id(path.stem)
    if not stem or stem == path.stem:
        return path
    target = await asyncio.to_thread(_free_name, path, stem)
    if target is None:
        return path
    try:
        return await asyncio.to_thread(
            path.rename, target
        )  # nosemgrep: sift-no-file-removal-outside-delete-trash
    except OSError:
        return path


__all__ = [
    "DEFAULT_TEMPLATE",
    "TOKENS",
    "Facts",
    "fill",
    "rename",
    "tool_id",
    "without_tool_id",
]
