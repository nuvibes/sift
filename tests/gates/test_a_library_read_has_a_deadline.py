# SPDX-License-Identifier: AGPL-3.0-or-later
"""A read of somebody's library on a thread waits with a deadline, or it does not go.

A share that stops answering blocks a read for as long as the system lets it, and a thread blocked
on it cannot be stopped. `lanes.read`, `read_moving` and `answer` wait with a deadline, keep the
place for a thread still out and refuse the storage meanwhile; a thread started bare inside a
lane's `reading` block waits for ever, and frees its place while it still holds the share.

What this can tell from the source: a thread started inside a `reading` block, and a folder's
own probe (`FOLDER_PROBES`) handed to a bare thread anywhere. What it cannot: a bare
thread reading a library file outside every `reading` block, because nothing in the source says a
path is under a library folder. A tool run inside a `reading` block is not a thread: its kill is
bounded in `kernel.subprocess`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "src" / "sift"

#: The blocks that hold a place in a storage's lane.
PLACES = frozenset({"reading", "reading_if"})

#: The ways a thread is started bare.
BARE_THREADS = frozenset({"to_thread", "on_serving_thread", "run_in_executor"})

#: What asks a library folder anything outside a file's read: whether it answers, whether a file is
#: still there, which folders moved, what a new place lists.
FOLDER_PROBES = frozenset(
    {
        "_answers",
        "_changed",
        "_claimed_inside",
        "_definitely_gone",
        "_differences",
        "_folders_that_moved",
        "_list_place",
        "_nearest_folder",
        "_proved",
        "_quiet_from",
        "_root_answer",
        "_there_now",
        "gone",
    }
)

#: Bare threads inside a place that read nothing of the library, with the reason.
ALLOWED: dict[str, str] = {}


def _called(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    if isinstance(node.func, ast.Name):
        return node.func.id
    return None


def _holds_a_place(node: ast.AsyncWith) -> bool:
    return any(_called(item.context_expr) in PLACES for item in node.items)


def offenders_in(path: Path, tree: ast.AST) -> list[str]:
    where = path.relative_to(SOURCE).as_posix()
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncWith) and _holds_a_place(node):
            for inner in (one for statement in node.body for one in ast.walk(statement)):
                if isinstance(inner, ast.Call) and _called(inner) in BARE_THREADS:
                    found.append(f"{where}:{inner.lineno} starts a bare thread inside a place")
        if _called(node) in BARE_THREADS:
            assert isinstance(node, ast.Call)
            named = {_called(one) or getattr(one, "id", None) for one in node.args}
            if named & FOLDER_PROBES:
                found.append(f"{where}:{node.lineno} asks a library folder on a bare thread")
    return [one for one in found if one.split(" ", 1)[0] not in ALLOWED]


def _sources() -> list[Path]:
    return [
        path
        for path in sorted(SOURCE.rglob("*.py"))
        if "tests" not in path.parts and "testing" not in path.parts
    ]


def test_every_library_read_on_a_thread_has_a_deadline() -> None:
    scanned = _sources()
    assert len(scanned) > 200, f"only {len(scanned)} modules scanned: the walk is wrong"
    offenders = [
        one
        for path in scanned
        for one in offenders_in(path, ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == [], (
        "\nThese read somebody's library on a thread that waits for ever if its storage stops "
        "answering:\n  "
        + "\n  ".join(offenders)
        + "\n\nRead through `lanes.read` (one call to the storage), `lanes.read_moving` (a read "
        "that reports its progress), or `lanes.answer` (a stream's read, outside the lane).\n"
    )


def test_the_rule_can_fail() -> None:
    bare = ast.parse(
        "async def f(p):\n"
        "    async with lanes.reading(p):\n"
        "        return await asyncio.to_thread(read, p)\n"
    )
    probe = ast.parse("async def g(p):\n    return await asyncio.to_thread(_root_answer, p)\n")
    kept = ast.parse(
        "async def h(p):\n"
        "    async with lanes.reading(p):\n"
        "        await lanes.read(p, lambda: read(p))\n"
        "        await subprocess.run(['tool', str(p)], time_limit=5)\n"
    )
    here = SOURCE / "kernel" / "example.py"
    assert offenders_in(here, bare) == ["kernel/example.py:3 starts a bare thread inside a place"]
    assert offenders_in(here, probe) == [
        "kernel/example.py:2 asks a library folder on a bare thread"
    ]
    assert offenders_in(here, kept) == []
