# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.gates import client_source

pytestmark = [pytest.mark.gate, pytest.mark.unit]


def _root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "src" / "sift").is_dir():
            return parent
    raise AssertionError("could not find the repository root from the test file")


_ALLOWED = ("frontend/src/lib/components/common/NumberInput.svelte",)

_SEARCHED = ("frontend/src",)

_LOOKING_FOR = re.compile(r"""type\s*=\s*["']number["']""")

_COMMENTS = re.compile(r"<!--.*?-->|/\*.*?\*/", re.DOTALL)


def without_comments(text: str) -> str:
    return _COMMENTS.sub(lambda found: re.sub(r"[^\n]", " ", found.group(0)), text)


def offenders_in(text: str) -> list[int]:
    return [
        number
        for number, line in enumerate(without_comments(text).splitlines(), start=1)
        if _LOOKING_FOR.search(line)
    ]


def _offenders() -> list[str]:
    root = _root()
    allowed = {root / name for name in _ALLOWED}
    found: list[str] = []
    for where in _SEARCHED:
        for path in client_source(root / where, ".svelte"):
            if path in allowed:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [f"{path.relative_to(root)}:{number}" for number in offenders_in(text)]
    return found


def test_nothing_asks_the_platform_to_draw_a_number_box() -> None:
    offenders = _offenders()

    assert not offenders, (
        "these draw the operating system's own stepper arrows inside Sift's chrome:\n  "
        + "\n  ".join(offenders)
        + "\n\nUse `NumberInput` from `$lib/components/common`. It keeps the platform's behaviour "
        "(the number pad on a phone, the arrow keys on a desktop) and draws the control itself."
    )


def test_the_check_sees_a_planted_one_and_ignores_one_being_talked_about() -> None:
    assert offenders_in('<input type="number" min="1" />') == [1]
    assert offenders_in("<input type='number' />") == [1]

    assert offenders_in('<!-- never write type="number" here -->') == []
    assert offenders_in('/* type="number" draws the platform arrows */') == []
    assert offenders_in('<!--\n  not type="number", because arrows\n-->') == []
    assert offenders_in('<!--\n  about type="number"\n-->\n<input type="number" />') == [4]


def test_the_component_that_replaces_it_is_still_the_one_that_uses_it() -> None:
    root = _root()
    component = root / _ALLOWED[0]

    assert component.is_file(), "NumberInput has moved; this gate's allow-list is now a lie"
    text = component.read_text(encoding="utf-8")
    assert 'type="text"' in text
    assert 'inputmode="numeric"' in text
