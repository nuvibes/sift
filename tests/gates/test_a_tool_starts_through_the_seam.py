# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every program Sift starts is started by `kernel.subprocess`, where its arguments are guarded.

A decoder reads files anybody can supply. The launch point tells ffmpeg and ffprobe which protocols
they may open, strips the variables a tool inherits, and on Windows starts a decoder confined; a
program started anywhere else gets none of that. This gate finds the standard library's process
starts outside the few files allowed one, and checks that each launch in the runner plans first.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SRC = Path(__file__).resolve().parents[2] / "src" / "sift"

#: Files allowed to start a process themselves, with the reason.
ALLOWED = {
    "kernel/subprocess.py": "the tool runner: every launch here goes through `prepare`",
    "kernel/subprocess_confine.py": "asks a tool to list its own decoders: no file is opened",
    "kernel/long_lived.py": "a child that lives as long as Sift (the tunnel), never a decoder",
    "kernel/ml/child.py": "Sift's own interpreter for the models, never a decoder",
    "kernel/ml/steps.py": "Sift's own interpreter for one model step, never a decoder",
}

_STD_STARTS = {"Popen", "run", "call", "check_call", "check_output", "getoutput"}
_OS_STARTS = re.compile(r"^(system|popen|startfile|spawn\w*|exec\w*|posix_spawn\w*)$")
_LOOP_STARTS = {"create_subprocess_exec", "create_subprocess_shell"}


def _starts(path: Path) -> list[int]:
    """The lines in `path` that start a process through the standard library."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    std_names: set[str] = set()
    direct: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            std_names |= {a.asname or a.name for a in node.names if a.name == "subprocess"}
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            direct |= {a.asname or a.name for a in node.names if a.name in _STD_STARTS}
    found: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in direct:
            found.append(node.lineno)
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            owner, name = func.value.id, func.attr
            if (
                (owner in std_names and name in _STD_STARTS)
                or (owner == "os" and _OS_STARTS.match(name))
                or name in _LOOP_STARTS
            ):
                found.append(node.lineno)
    return found


def _all_starts() -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC).as_posix()
        if "tests" in path.parts or rel.startswith("testing/"):
            continue
        lines = _starts(path)
        if lines:
            found[rel] = lines
    return found


def test_no_program_is_started_outside_the_runner() -> None:
    strays = {rel: lines for rel, lines in _all_starts().items() if rel not in ALLOWED}
    assert not strays, (
        "these start a program without `kernel.subprocess`, so a decoder started there is not "
        f"told its protocols, keeps every variable and runs unconfined: {strays}"
    )


def test_every_launch_in_the_runner_plans_first() -> None:
    """The two launches in the runner each take their command from `prepare`."""
    text = (SRC / "kernel" / "subprocess.py").read_text(encoding="utf-8")
    tree = ast.parse(text)
    launches = 0
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = ast.unparse(node)
        starts = "subprocess.Popen(" in body or "create_subprocess_exec(" in body
        if starts and not any(
            isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef)) and inner is not node
            for inner in ast.walk(node)
        ):
            launches += 1
            assert "prepare" in body, f"{node.name} starts a tool without `prepare`"
            assert "chosen.argv" in body, f"{node.name} starts the unguarded command"
    assert launches == 2


def test_the_allowed_files_still_start_something() -> None:
    """An allowance for a file that no longer starts anything is a gate watching nothing."""
    found = _all_starts()
    gone = sorted(rel for rel in ALLOWED if rel not in found)
    assert not gone, f"allowed but starting nothing, so take them off the list: {gone}"
