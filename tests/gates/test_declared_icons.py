# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.regression, pytest.mark.unit]

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "sift"

CODEPOINTS = ROOT / "frontend" / "src" / "lib" / "generated" / "icon-codepoints.json"


def _codepoints() -> dict[str, str]:
    assert CODEPOINTS.is_file(), f"no {CODEPOINTS}: run `npm run fonts` in frontend/"
    found: dict[str, str] = json.loads(CODEPOINTS.read_text(encoding="utf-8"))
    return found


def _declared_icons() -> list[tuple[Path, int, str]]:
    found: list[tuple[Path, int, str]] = []
    for path in sorted(SOURCE.rglob("*.py")):
        if "/tests/" in path.as_posix():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg != "icon":
                    continue
                if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                    found.append((path, node.lineno, keyword.value.value))
    return found


def test_the_codepoint_map_is_where_it_is_expected() -> None:
    assert len(_codepoints()) > 50


def test_the_source_is_read_at_all() -> None:
    assert len(_declared_icons()) >= 5


def test_every_icon_the_server_names_is_one_the_client_ships() -> None:
    known = set(_codepoints())
    wrong = [
        f"{path.relative_to(ROOT)}:{line} — icon={name!r} is not one of the icons Sift ships"
        for path, line, name in _declared_icons()
        if name not in known
    ]
    assert not wrong, "\n" + "\n".join(wrong) + "\n"
