# SPDX-License-Identifier: AGPL-3.0-or-later
"""A kernel test about one coverage gate's modules is named in that gate.

The kernel's gates name their test files one by one, so a new file is not in any of them: the lines
only it reaches read as untested, and nothing says why until the whole suite has run.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
GATES = REPO / "scripts" / "coverage_gates.sh"
KERNEL_TESTS = "src/sift/kernel/tests"

#: Gates over what nearly every kernel test opens on its way to something else.
IN_PASSING = frozenset({"_cov_db", "_cov_ids", "_cov_log", "_cov_wiring"})

#: Files that import one gate's modules and are about something else, by what they are about.
ABOUT_ANOTHER = {
    "test_silent_disk.py": "the tests' own stand-in for a disk that stops answering",
    "test_tests_keep_their_own_folders.py": "the tests' own folders",
    "test_visibility_restrict_taken_back.py": "who may see what: the access gate's, by its triggers",
}


def gates(text: str) -> dict[str, tuple[set[str], set[str]]]:
    """Each gate's test paths and its measured modules."""
    found = {}
    joined = text.replace("\\\n", " ")
    for name, body in re.findall(r"(?ms)^(_cov_\w+)\(\)\s*\{(.*?)\}\s*$", joined):
        said = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("#"))
        found[name] = (
            set(re.findall(r"(?:src|tests)/[\w/.-]+", said)),
            set(re.findall(r"--cov=([\w.]+)", said)),
        )
    return found


def _imported(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module:
            names |= {node.module, *(f"{node.module}.{one.name}" for one in node.names)}
        elif isinstance(node, ast.Import):
            names |= {one.name for one in node.names}
    return names


def belongs_to(source: str, listed: dict[str, tuple[set[str], set[str]]]) -> str | None:
    """The one gate whose modules a test imports, or None where it is about several or none."""
    # The access gate reads its kernel tests from this same import.
    if "sift.kernel.access" in source:
        return None
    imported = _imported(source)
    reached = {
        gate
        for gate, (_tests, modules) in listed.items()
        if any(
            one == module or one.startswith(f"{module}.") for module in modules for one in imported
        )
    }
    about = reached - IN_PASSING or reached
    return next(iter(about)) if len(about) == 1 else None


def test_a_kernel_test_about_one_gates_modules_is_named_in_it() -> None:
    listed = gates(GATES.read_text(encoding="utf-8"))
    assert len(listed) > 100
    named = set().union(*(tests for tests, _modules in listed.values()))
    missing = {}
    for path in sorted((REPO / KERNEL_TESTS).rglob("test_*.py")):
        name = path.relative_to(REPO).as_posix()
        if name in named or path.name in ABOUT_ANOTHER:
            continue
        gate = belongs_to(path.read_text(encoding="utf-8"), listed)
        if gate is not None:
            missing[name] = gate
    assert not missing, (
        "These tests import one coverage gate's modules and that gate does not run them. Name each"
        " in its gate (scripts/coverage_gates.sh), or say in ABOUT_ANOTHER what it is about:\n  "
        + "\n  ".join(f"{name} -> {gate}" for name, gate in missing.items())
    )


def test_every_file_let_through_still_needs_it() -> None:
    listed = gates(GATES.read_text(encoding="utf-8"))
    for name in ABOUT_ANOTHER:
        source = (REPO / KERNEL_TESTS / name).read_text(encoding="utf-8")
        assert belongs_to(source, listed) is not None, name


@pytest.mark.parametrize(
    ("source", "gate"),
    [
        ("from sift.kernel.jobs import JobQueue", "_cov_jobs"),
        ("from sift.kernel import jobs\nfrom sift.kernel.db import Database", "_cov_jobs"),
        ("import sift.kernel.db", "_cov_db"),
        ("from sift.kernel.jobs import a\nfrom sift.kernel.lanes import b", None),
        ("from sift.kernel.access import x\nfrom sift.kernel.jobs import a", None),
        ("import json", None),
    ],
)
def test_a_test_belongs_to_the_one_gate_it_is_about(source: str, gate: str | None) -> None:
    listed = gates(
        "_cov_jobs() {\n  _cov a/tests/test_a.py \\\n    --cov=sift.kernel.jobs\n}\n"
        "_cov_lanes() { _cov src/b/test_b.py --cov=sift.kernel.lanes; }\n"
        "_cov_db() { _cov src/c/test_c.py --cov=sift.kernel.db; }\n"
    )
    assert set(listed) == {"_cov_jobs", "_cov_lanes", "_cov_db"}
    assert belongs_to(source, listed) == gate
