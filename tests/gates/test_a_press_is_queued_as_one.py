# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task a person pressed runs ahead of what Sift started, and no call site can forget it.

The queue gives a request that names its presser and no urgency a press's own
(`Enqueuing._admit`). What is left to get wrong at a call: leaving out who asked, naming an urgency
beside the presser that puts the press back in the line, and handing out files at a pressed task's
own urgency, which would let one press hold every other.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

#: A request of its own. A settle and a child say whose they are by where they are asked from.
_REQUESTS = frozenset({"enqueue", "enqueue_many", "_enqueue"})


def _faults(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and ast.unparse(node).endswith("context.job.priority"):
            found.append((node.lineno, "hands out at its own urgency: say `context.hands_out_at`"))
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr not in _REQUESTS:
            continue
        said = {word.arg: word.value for word in node.keywords}
        presser, urgency = said.get("requested_by"), said.get("priority")
        nobody = isinstance(presser, ast.Constant) and presser.value is None
        from_a_job = ast.unparse(node.func.value).endswith("context.queue")
        if presser is None and urgency is None and not from_a_job:
            found.append((node.lineno, "says neither who asked (`requested_by`) nor how urgent"))
        levels = {
            one.id
            for one in ast.walk(urgency or ast.Constant(0))
            if isinstance(one, ast.Name) and one.id.endswith("_PRIORITY")
        }
        if presser is not None and not nobody and levels:
            found.append((node.lineno, "a press with an urgency beside it: leave `priority` out"))
    return found


def test_every_request_says_who_asked_and_a_press_takes_the_queues_own_urgency() -> None:
    wrong = [
        f"{path.relative_to(SOURCE).as_posix()}:{line}: {why}"
        for path in sorted(SOURCE.rglob("*.py"))
        if not {"tests", "testing"} & set(path.relative_to(SOURCE).parts)
        and path.relative_to(SOURCE).parts[:2] != ("kernel", "jobs")
        for line, why in _faults(path.read_text(encoding="utf-8"))
    ]
    assert wrong == []


@pytest.mark.parametrize(
    ("line", "reds"),
    [
        ("queue.enqueue(KIND, {})", 1),
        ("queue.enqueue_many(KIND, rows, dedupe=True)", 1),
        ("queue.enqueue(KIND, {}, requested_by=by, priority=WAITED_ON_PRIORITY)", 1),
        ("queue.enqueue(KIND, {}, requested_by=by, priority=A_PRIORITY if now else 100)", 1),
        ("context.enqueue_child(KIND, {}, priority=context.job.priority)", 1),
        ("queue.enqueue(KIND, {}, requested_by=viewer.id)", 0),
        ("queue.enqueue(KIND, {}, requested_by=None)", 0),
        ("queue.enqueue(KIND, {}, priority=PRESSED_FILE_PRIORITY)", 0),
        ("context.queue.enqueue(KIND, {})", 0),
        ("context.enqueue_child(KIND, {}, priority=context.hands_out_at)", 0),
    ],
)
def test_the_reader_knows_a_forgotten_press(line: str, reds: int) -> None:
    assert len(_faults(line)) == reds
