# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "scripts" / "release.py"
PACKER = ROOT / "desktop" / "electron-builder.yml"

DECIDED = {
    "RunAsNode": False,
    "EnableNodeOptionsEnvironmentVariable": False,
    "EnableNodeCliInspectArguments": False,
    "EnableEmbeddedAsarIntegrityValidation": True,
    "OnlyLoadAppFromAsar": True,
}


def _declared_in_the_release() -> dict[str, bool]:
    tree = ast.parse(RELEASE.read_text(encoding="utf-8"))
    for node in tree.body:
        target = getattr(node, "target", None)
        named = isinstance(target, ast.Name) and target.id == "INTENDED_FUSES"
        if isinstance(node, ast.AnnAssign) and named and node.value is not None:
            wanted = ast.literal_eval(node.value)
            return {name: state for _, (name, state) in wanted.items()}
    raise AssertionError(
        "scripts/release.py no longer declares INTENDED_FUSES, so nothing checks the fuses on the "
        "executable that ships"
    )


def _declared_in_the_packer() -> dict[str, bool]:
    text = PACKER.read_text(encoding="utf-8")
    block = re.search(r"^electronFuses:\n((?:[ \t]+\S+:.*\n)+)", text, re.MULTILINE)
    if block is None:
        raise AssertionError(
            "desktop/electron-builder.yml has no electronFuses block, so the shipped executable "
            "carries whatever Electron was built with"
        )
    found: dict[str, bool] = {}
    for key, value in re.findall(r"^\s+(\w+):\s*(true|false)\s*$", block.group(1), re.MULTILINE):
        found[key[0].upper() + key[1:]] = value == "true"
    return found


def test_the_release_checks_every_fuse_this_application_has_decided() -> None:
    assert _declared_in_the_release() == DECIDED


def test_the_packer_sets_every_fuse_the_release_checks() -> None:
    assert _declared_in_the_packer() == _declared_in_the_release()


def test_the_two_archive_fuses_are_on_together() -> None:
    declared = _declared_in_the_release()

    assert declared["OnlyLoadAppFromAsar"] is True
    assert declared["EnableEmbeddedAsarIntegrityValidation"] is True
