# SPDX-License-Identifier: AGPL-3.0-or-later
"""A kernel statement names no table a slice creates, past the pairs recorded today.

The kernel is installed without any one slice, so a kernel statement over a slice's table fails
on a database that slice never set up. The pairs that exist are in
`data/kernel_slice_tables.json` and may only go: a new pair fails, and a pair that is gone fails
until it is taken off the list:

    python -m tests.gates.test_kernel_statements_name_no_slice_table --record
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "sift"
RECORD = Path(__file__).resolve().parent / "data" / "kernel_slice_tables.json"

_NOTE = (
    "Kernel files whose statements name a table a slice creates "
    "(tests/gates/test_kernel_statements_name_no_slice_table.py). A pair may only be REMOVED. "
    "Record a removal with: python -m tests.gates.test_kernel_statements_name_no_slice_table "
    "--record"
)

_CREATES = re.compile(
    r"CREATE\s+(?:VIRTUAL\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)", re.IGNORECASE
)
_STATEMENT = re.compile(r"\b(?:SELECT|INSERT|UPDATE|DELETE|FROM|JOIN|CREATE|EXISTS)\b")


def _sources(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*.py") if "tests" not in path.parts)


def _texts(path: Path) -> list[str]:
    """Every string a file holds, but for its docstrings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    said = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in said
    ]


def _created(folder: Path) -> set[str]:
    return {
        name.lower()
        for path in _sources(folder)
        for text in _texts(path)
        for name in _CREATES.findall(text)
    }


def slice_tables() -> set[str]:
    """The tables only a slice creates."""
    return _created(SOURCE / "slices") - _created(SOURCE / "kernel")


def pairs(kernel: Path = SOURCE / "kernel", tables: set[str] | None = None) -> dict[str, list[str]]:
    """Per kernel file, the slice tables its statements name."""
    wanted = slice_tables() if tables is None else tables
    named = re.compile(r"\b(" + "|".join(sorted(map(re.escape, wanted))) + r")\b")
    found: dict[str, list[str]] = {}
    for path in _sources(kernel):
        hits = {
            name for text in _texts(path) if _STATEMENT.search(text) for name in named.findall(text)
        }
        if hits:
            found[path.relative_to(kernel.parents[2]).as_posix()] = sorted(hits)
    return found


def _recorded() -> dict[str, list[str]]:
    held: dict[str, list[str]] = json.loads(RECORD.read_text(encoding="utf-8"))["pairs"]
    return held


def _flat(held: dict[str, list[str]]) -> set[tuple[str, str]]:
    return {(file, table) for file, tables in held.items() for table in tables}


def test_no_kernel_statement_names_a_slice_table_it_did_not_name_before() -> None:
    new = sorted(_flat(pairs()) - _flat(_recorded()))
    assert not new, (
        "a kernel statement names a table a slice creates, so it fails where that slice is not "
        "installed. Keep the table in the kernel, or the read in the slice: "
        + ", ".join(f"{file} names {table}" for file, table in new)
    )


def test_a_pair_that_is_gone_is_off_the_record() -> None:
    gone = sorted(_flat(_recorded()) - _flat(pairs()))
    assert not gone, (
        "these pairs are gone: take them off the record with "
        "`python -m tests.gates.test_kernel_statements_name_no_slice_table --record`: "
        + ", ".join(f"{file} names {table}" for file, table in gone)
    )


def test_the_search_finds_a_statement_and_skips_a_docstring(tmp_path: Path) -> None:
    """The known positive: a statement over the table is found, prose about it is not."""
    kernel = tmp_path / "src" / "sift" / "kernel"
    kernel.mkdir(parents=True)
    (kernel / "reads.py").write_text(
        '"""Reads plays_made_up."""\nSQL = "SELECT 1 FROM plays_made_up"\nNAME = "plays_made_up"\n',
        encoding="utf-8",
    )
    (kernel / "quiet.py").write_text('"""Says SELECT of plays_made_up."""\n', encoding="utf-8")
    found = pairs(kernel, {"plays_made_up"})
    assert [Path(file).name for file in found] == ["reads.py"]
    assert list(found.values()) == [["plays_made_up"]]


def test_the_tables_a_slice_creates_are_found() -> None:
    tables = slice_tables()
    assert len(tables) > 20
    assert "assets" not in tables


if __name__ == "__main__":
    if sys.argv[1:] != ["--record"]:
        raise SystemExit(
            "usage: python -m tests.gates.test_kernel_statements_name_no_slice_table --record"
        )
    held, now = _flat(_recorded()) if RECORD.exists() else None, pairs()
    if held is not None and _flat(now) - held:
        raise SystemExit("a new pair is never recorded: " + str(sorted(_flat(now) - held)))
    RECORD.write_text(
        json.dumps({"_note": _NOTE, "pairs": now}, indent="\t") + "\n", encoding="utf-8"
    )
    said = f"{len(_flat(now))} pairs over {len(now)} files"
    print(said)  # nosemgrep: sift-no-print-or-raw-logger (the record tool's own answer)
