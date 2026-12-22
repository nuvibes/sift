# SPDX-License-Identifier: AGPL-3.0-or-later
"""No slice writes a size its own way: `kernel.sizes.size_said` does, as the client's `size` does.

Two shapes are read: a figure with a unit after it in an f-string, and a table of units. A speed
(`MB/s`) is not a size. `SAID_ITSELF` holds the figures that are not a file's size, counted per
file, each with its reason.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SLICES = Path(__file__).resolve().parents[2] / "src" / "sift" / "slices"

_AFTER_A_FIGURE = re.compile(r"\s?(?:bytes?|[kKMGT]i?B|B)\b(?!/)")
_UNIT = re.compile(r"B|[kKMGT]i?B")

SAID_ITSELF: Mapping[str, tuple[int, str]] = {
    "backup/libraries.py": (1, "room a copy needs on a drive, to a tenth, in 1024s"),
    "backup/unpacking.py": (1, "room a backup needs on a drive, to a tenth, in 1024s"),
    "diagnosis/verdict.py": (1, "a machine's memory, sold in whole 1024s"),
    "download/sources/fetcher.py": (2, "a size against a limit set in 1024s, in the limit's unit"),
    "faces/folder_import.py": (1, "a fixed limit in 1024s"),
    "faces/service_starters.py": (1, "what a log names a picture by"),
    "faces/settings.py": (1, "a published download, in whole megabytes"),
    "faces/subscription_fetch.py": (1, "a fixed limit in 1024s"),
    "media_edit/jobs.py": (1, "a size against a target set in 1024s, in the target's unit"),
    "media_edit/plan.py": (2, "a size against a target set in 1024s, in the target's unit"),
    "media_edit/service.py": (2, "part of a file's name"),
    "media_edit/settings.py": (2, "an upload limit, in the unit it is published in"),
    "media_jobs/activity_families.py": (1, "a fixed floor in 1024s"),
    "performance/megabytes.py": (2, "progress and its total, held to one unit"),
    "performance/router.py": (4, "room needed beside room free, to a tenth so the two differ"),
    "watermarks/settings.py": (1, "a published download, in whole megabytes"),
}


def sizes_written(tree: ast.AST) -> list[int]:
    """The line of every size a module writes itself."""
    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            found += [
                node.lineno
                for figure, after in zip(node.values, node.values[1:], strict=False)
                if isinstance(figure, ast.FormattedValue)
                and isinstance(after, ast.Constant)
                and _AFTER_A_FIGURE.match(str(after.value))
            ]
        elif isinstance(node, ast.Tuple | ast.List | ast.Dict | ast.Set):
            units = {
                one.value
                for one in ast.walk(node)
                if isinstance(one, ast.Constant)
                and isinstance(one.value, str)
                and _UNIT.fullmatch(one.value)
            }
            if len(units) > 1:
                found.append(node.lineno)
    return found


def test_no_slice_writes_a_size_itself() -> None:
    lines = {
        path.relative_to(SLICES).as_posix(): sizes_written(
            ast.parse(path.read_text(encoding="utf-8"))
        )
        for path in sorted(SLICES.rglob("*.py"))
        if "tests" not in path.parts
    }
    now = Counter({path: len(found) for path, found in lines.items() if found})
    allowed = {path: count for path, (count, _reason) in SAID_ITSELF.items()}
    more = [f"{path}:{lines[path]}" for path in now if now[path] > allowed.get(path, 0)]
    fewer = [path for path, count in allowed.items() if now[path] < count]
    assert not more, f"say these with `kernel.sizes.size_said`: {more}"
    assert not fewer, f"lower or remove these in SAID_ITSELF: {fewer}"


@pytest.mark.parametrize(
    "written",
    [
        'f"That freed {n} bytes."',
        'f"{n / 1e6:.1f} MB"',
        'f"{n}kB of it"',
        '("B", "kB", "MB")',
        'for unit, scale in (("GB", 10**9), ("MB", 10**6)): pass',
    ],
)
def test_a_size_written_by_hand_is_found(written: str) -> None:
    assert sizes_written(ast.parse(written))


@pytest.mark.parametrize(
    "written",
    ['f"{rate:.1f} MB/s"', 'f"{size_said(n)} to import"', '{"GB": "United Kingdom"}', '"1.3 GB"'],
)
def test_a_speed_a_country_and_a_size_already_said_are_not(written: str) -> None:
    assert not sizes_written(ast.parse(written))
