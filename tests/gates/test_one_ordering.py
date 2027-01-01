# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.access.schema import SORT_KEYS
from sift.kernel.content.schema import CONTENT_SORT_KEYS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "src" / "sift"

KEYED = {table: (source, key) for table, source, key in (*SORT_KEYS, *CONTENT_SORT_KEYS)}

_JOINED = re.compile(r'"\s*\n\s*"')

_INSERT = re.compile(r"INSERT (?:OR IGNORE )?INTO (\w+)\s*\(([^)]*)\)", re.S)

_ORDER_BY = re.compile(r"ORDER BY(.*?)(\bLIMIT\b[^\n)]*|\"|\Z)", re.S)
_UPDATE = re.compile(r"UPDATE (?:OR \w+ )?(\w+) SET ([^\"']*?)(?:WHERE|RETURNING|\"|$)", re.S)


def _every_statement() -> list[tuple[Path, str, str, str]]:
    found = []
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" in path.parts:
            continue
        text = _JOINED.sub("", path.read_text(encoding="utf-8", errors="replace"))
        text = re.sub(r"INSERT INTO \w+ \([^)]*\)\s*SELECT", "", text)
        for match in _INSERT.finditer(text):
            if match.group(1) in KEYED:
                found.append((path, "INSERT", match.group(1), match.group(2)))
        for match in _UPDATE.finditer(text):
            if match.group(1) in KEYED:
                found.append((path, "UPDATE", match.group(1), match.group(2)))
    return found


def test_every_write_of_a_name_writes_its_ordering_key() -> None:
    guilty = []
    for path, kind, table, columns in _every_statement():
        source, key = KEYED[table]
        writes_name = re.search(rf"(?<![\w.]){source}\b", columns) is not None
        writes_key = key in columns
        if writes_name and not writes_key:
            guilty.append(f"{path.relative_to(REPO)}  {kind} {table}  ({columns.strip()[:70]})")

    assert not guilty, (
        "these statements write a name and not the key it is ordered by, so the rows they write\n"
        "sort where they used to and nothing anywhere says so:\n\n  "
        + "\n  ".join(guilty)
        + "\n\nAdd the key column to the statement and `sort_key(<the name>)` to its parameters."
    )


STILL_NOCASE = {
    "src/sift/kernel/content/identity_derivatives.py": 1,
    "src/sift/kernel/tunnels/store.py": 1,
    "src/sift/slices/faces/store_pack_entries.py": 2,
    "src/sift/kernel/access/repository/wall_loops.py": 2,
}


def test_no_new_wall_is_ordered_the_old_way() -> None:
    found: set[tuple[str, int]] = set()

    def note(path: Path, text: str, line: str, at: int) -> None:
        if line.lstrip().startswith(("#", "*", '"""', "--")):
            return
        found.add((path.relative_to(REPO).as_posix(), at))

    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" in path.parts or path.name == "sorting.py":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        for match in _ORDER_BY.finditer(text):
            body, ends = match.group(1), match.group(2)
            if ends.startswith("LIMIT 1"):
                continue
            first = text[: match.start()].count("\n")
            opener = lines[first].lstrip()
            if opener.startswith(("#", "*", '"""', "--")):
                continue
            for offset, one in enumerate(body.splitlines()):
                if "COLLATE NOCASE" not in one:
                    continue
                note(path, text, one, first + offset)

        for at, one in enumerate(lines):
            if "COLLATE NOCASE" not in one:
                continue
            if not re.search(r"COLLATE NOCASE\s+(ASC|DESC)\b", one):
                continue
            note(path, text, one, at)

    counts: dict[str, int] = {}
    for where, _at in found:
        counts[where] = counts.get(where, 0) + 1

    assert counts == STILL_NOCASE, (
        f"orderings still on COLLATE NOCASE: {counts}, recorded as {STILL_NOCASE}.\n\n"
        "Up: order by COALESCE(<table>.<key>, <table>.<name>) instead, and see `kernel.sorting`.\n"
        "Down: lower the entry. A ceiling above the truth makes the next few free."
    )
