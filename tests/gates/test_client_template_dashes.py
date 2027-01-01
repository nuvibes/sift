# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "check_display_dashes.py"
_SPEC = importlib.util.spec_from_file_location("_display_dashes", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
dashes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(dashes)

DASH = " -- "


def test_a_template_with_the_wrong_dash_is_found() -> None:
    code = "toasts.show(`${n} more were grouped with it" + DASH + "check them on their page.`);"
    assert [line for line, _ in dashes.client_template_dashes(code)] == [1]


def test_the_em_dash_and_a_developer_error_pass() -> None:
    assert dashes.client_template_dashes("show(`grouped with it \\u2014 check them`);") == []
    code = "throw new Error(\n\t`needs one" + DASH + "it has ${n}`\n);"
    assert dashes.client_template_dashes(code) == []
