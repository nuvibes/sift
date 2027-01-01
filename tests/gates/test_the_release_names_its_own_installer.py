# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

RELEASE = Path(__file__).resolve().parents[2] / "scripts" / "release.py"


def _pack() -> ast.FunctionDef:
    tree = ast.parse(RELEASE.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "pack":
            return node
    raise AssertionError("scripts/release.py has no pack(), so this gate is checking nothing")


def test_the_installer_is_named_from_the_version() -> None:
    source = ast.unparse(_pack())

    assert "Sift-{VERSION}-x64-setup.exe" in source, (
        "pack() no longer names the installer after the version it just built. "
        "Whatever it does instead has to be able to tell 0.1.10 from 0.1.9."
    )


def test_no_installer_is_chosen_out_of_a_sort() -> None:
    source = ast.unparse(_pack())

    assert "sorted" not in source, (
        "pack() sorts something. If it is picking the installer out of a sorted glob again, "
        "0.1.10 sorts before 0.1.9 and the wrong file gets signed."
    )
    assert "glob" not in source, "pack() globs for the installer again; name it instead"


def test_a_missing_installer_is_a_failure_and_not_a_neighbour() -> None:
    source = ast.unparse(_pack())

    assert "ReleaseFailed" in source, "pack() no longer refuses when its installer is not there"
