# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nothing in `src/sift` works a size out itself: `kernel.sizes.size_said` says every one.

`test_a_size_is_said_one_way` reads the units a slice writes. This reads the arithmetic, everywhere:
a division by 1024 twice or more, which says a size about 5% under every screen, and a division by
a million or more inside an f-string. `DIVIDED` holds what is not a file's size, counted per file,
each with its reason.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

import pytest

from tests.gates.test_a_size_is_said_one_way import sizes_written

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

_BINARY = frozenset(1024**power for power in range(2, 6))
_THOUSANDS = frozenset(1000**power for power in range(2, 6))
_SHIFTS = frozenset(10 * power for power in range(2, 6))

DIVIDED: Mapping[str, tuple[int, str]] = {
    "kernel/access/repository/asset_orders.py": (1, "the bits of a random stream"),
    "kernel/db_repair_run.py": (1, "the room a repair needs, to a tenth"),
    "kernel/log.py": (1, "a tool's memory, a logged field"),
    "kernel/ml/child.py": (1, "a model's memory, a logged field"),
    "slices/diagnosis/router.py": (1, "a machine's memory, sold in whole 1024s"),
    "slices/diagnosis/verdict.py": (1, "a video's rate, in Mbps"),
    "slices/performance/megabytes.py": (2, "progress and its total, held to one unit"),
    "slices/performance/router.py": (
        4,
        "room needed beside room free, to a tenth so the two differ",
    ),
    "slices/semantic/kept.py": (1, "a table's memory, a logged field"),
    "slices/semantic/kept_prints.py": (1, "a table's memory, a logged field"),
}

#: The units written outside the slices, which the other gate does not read.
WRITTEN: Mapping[str, tuple[int, str]] = {
    "kernel/content/hashing.py": (2, "a size that has to match to the byte"),
    "kernel/content/perceptual.py": (1, "a frame's length to the byte"),
    "kernel/db_repair_run.py": (1, "the room a repair needs, to a tenth"),
    "logbundle.py": (1, "a log file's size to the byte"),
}


def _value(node: ast.expr, named: Mapping[str, float]) -> float | None:
    """What a constant expression comes to, or None."""
    match node:
        case ast.Constant(value=int() | float() as value):
            return float(value)
        case ast.Name(id=name):
            return named.get(name)
        case ast.BinOp(left=left, op=op, right=right):
            a, b = _value(left, named), _value(right, named)
            if a is None or b is None:
                return None
            if isinstance(op, ast.Mult):
                return a * b
            if isinstance(op, ast.Pow) and b < 10:
                return float(a**b)
            if isinstance(op, ast.LShift) and b < 64:
                return a * 2**b
    return None


def _constants(tree: ast.Module) -> dict[str, float]:
    """The module's own names for a number, in the order they are given."""
    named: dict[str, float] = {}
    for node in tree.body:
        match node:
            case ast.Assign(targets=[ast.Name(id=name)], value=value):
                pass
            case ast.AnnAssign(target=ast.Name(id=name), value=ast.expr() as value):
                pass
            case _:
                continue
        if (worth := _value(value, named)) is not None:
            named[name] = worth
    return named


def sizes_divided(tree: ast.Module) -> list[int]:
    """The line of every division that turns bytes into a larger unit."""
    named = _constants(tree)
    said = {
        id(inner)
        for node in ast.walk(tree)
        if isinstance(node, ast.FormattedValue)
        for inner in ast.walk(node)
    }
    found: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.BinOp):
            continue
        by = _value(node.right, named)
        # `n / 1024 / 1024` is one division: the second is by the two together.
        if (
            isinstance(node.op, ast.Div | ast.FloorDiv)
            and isinstance(node.left, ast.BinOp)
            and isinstance(node.left.op, ast.Div | ast.FloorDiv)
            and by is not None
            and (first := _value(node.left.right, named)) in (1000, 1024)
        ):
            by *= first or 1
        if isinstance(node.op, ast.Div | ast.FloorDiv):
            hit = by in _BINARY or (by in _THOUSANDS and id(node) in said)
        else:
            hit = isinstance(node.op, ast.RShift) and by in _SHIFTS
        # Two constants make a constant: a limit, never a size being said.
        if (hit and _value(node.left, named) is None) or (hit and id(node) in said):
            found.append(node.lineno)
    return sorted(found)


def _modules() -> dict[str, ast.Module]:
    return {
        path.relative_to(SOURCE).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
        for path in sorted(SOURCE.rglob("*.py"))
        if "tests" not in path.parts and "testing" not in path.parts
    }


def _judged(lines: Mapping[str, list[int]], allowed: Mapping[str, tuple[int, str]]) -> None:
    now = Counter({path: len(found) for path, found in lines.items()})
    more = [f"{path}:{found}" for path, found in lines.items() if len(found) > _most(allowed, path)]
    fewer = [path for path, (count, _reason) in allowed.items() if now[path] < count]
    assert not more, f"say these with `kernel.sizes.size_said`: {more}"
    assert not fewer, f"lower or remove these in this file's tables: {fewer}"


def _most(allowed: Mapping[str, tuple[int, str]], path: str) -> int:
    return allowed[path][0] if path in allowed else 0


def test_nothing_works_a_size_out_by_hand() -> None:
    modules = _modules()
    assert len(modules) > 300, "too few modules read"
    _judged({path: sizes_divided(tree) for path, tree in modules.items()}, DIVIDED)


def test_nothing_outside_the_slices_writes_a_unit_itself() -> None:
    _judged(
        {
            path: sizes_written(tree)
            for path, tree in _modules().items()
            if not path.startswith("slices/") and path != "kernel/sizes.py"
        },
        WRITTEN,
    )


@pytest.mark.parametrize(
    "written",
    [
        'f"{n // (1024 * 1024)} MB"',
        "megabytes = n / (1024 * 1024)",
        "gigabytes = n // 1024**3",
        "megabytes = n / 1024 / 1024",
        "megabytes = n >> 20",
        "_MB = 1 << 20\nmegabytes = n / _MB",
        'f"{n / 1e9:.1f} GB"',
        'MOST = 5 * 1024**3\nsaid = f"{MOST // 1024**3} GB"',
    ],
)
def test_a_size_worked_out_by_hand_is_found(written: str) -> None:
    assert sizes_divided(ast.parse(written))


@pytest.mark.parametrize(
    "written",
    ["most = 20 * 1024 * 1024", "if n > 8 * 1024 * 1024: pass", "rate = n / 1_000_000 / seconds"],
)
def test_a_limit_a_threshold_and_a_rate_are_not(written: str) -> None:
    assert not sizes_divided(ast.parse(written))
