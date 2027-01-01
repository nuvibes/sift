# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.gates import client_source

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
CLIENT = REPO / "frontend" / "src"

PROPERTY = "--sheet-inline"

_SHEET_CLASS = re.compile(r'sheetClass=(?:"([^"]+)"|\{[\'"]([^\'"]+)[\'"]\})')

_A_SIZE = re.compile(
    r"^\s*(?:width|inline-size|min-width|max-width|min-inline-size|max-inline-size)\s*:",
    re.MULTILINE,
)

_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}", re.MULTILINE)

_COMBINATOR = re.compile(r"[\s>+~]+")


def _rule_bodies(source: str, klass: str) -> list[str]:
    found: list[str] = []
    for selectors, body in _RULE.findall(source):
        for one in selectors.split(","):
            cleaned = one.replace(":global(", " ").replace(")", " ").strip()
            if not cleaned:
                continue
            last = _COMBINATOR.split(cleaned)[-1]
            if re.search(r"\." + re.escape(klass) + r"(?![\w-])", last):
                found.append(body)
                break
    return found


def _sheet_classes(source: str) -> set[str]:
    return {
        name
        for match in _SHEET_CLASS.finditer(source)
        for name in match.groups()
        if name
        for name in name.split()
    }


@pytest.mark.regression
def test_no_component_writes_a_size_onto_a_sheet() -> None:
    complaints: list[str] = []
    for path in client_source(CLIENT, ".svelte"):
        source = path.read_text(encoding="utf-8")
        for klass in _sheet_classes(source):
            for body in _rule_bodies(source, klass):
                if _A_SIZE.search(body):
                    complaints.append(
                        f"{path.relative_to(REPO)}: .{klass} is a sheet and sets its own size."
                        f" Set {PROPERTY} instead: app.css reads it, and a size written here"
                        " ties with `.sheet` and is decided by load order."
                    )

    assert not complaints, (
        "\nA sheet decides its own width with a property `.sheet` also writes.\n\n"
        "The two selectors have the same specificity, so which one wins is whichever stylesheet\n"
        "the browser loaded last, and with a route-split build that is not knowable: a sheet\n"
        "declaring 46rem can draw at 420 with the rule present and correct.\n\n  "
        + "\n  ".join(complaints)
    )


@pytest.mark.regression
def test_every_widened_sheet_widens_through_the_property() -> None:
    widened = {
        path.relative_to(REPO).as_posix()
        for path in client_source(CLIENT, ".svelte")
        if PROPERTY in path.read_text(encoding="utf-8")
    }

    assert widened, (
        f"nothing sets {PROPERTY} anywhere. Either every sheet is the default width now, or the"
        " property was renamed and this gate has stopped reading anything."
    )


@pytest.mark.regression
def test_the_gate_can_actually_see_one() -> None:
    lost = """<Modal sheetClass="wide-thing" />\n<style>\n\t:global(.wide-thing) {\n\t\tinline-size: 46rem;\n\t}\n</style>"""
    assert _sheet_classes(lost) == {"wide-thing"}
    assert _A_SIZE.search(_rule_bodies(lost, "wide-thing")[0])

    kept = """<Modal sheetClass="wide-thing" />\n<style>\n\t:global(.wide-thing) {\n\t\t--sheet-inline: 46rem;\n\t}\n</style>"""
    assert not _A_SIZE.search(_rule_bodies(kept, "wide-thing")[0])

    inside = """<style>\n\t:global(.wide-thing input) {\n\t\tinline-size: 100%;\n\t}\n</style>"""
    assert _rule_bodies(inside, "wide-thing") == []

    other = """<style>\n\t:global(.wide-thing-foot) {\n\t\tinline-size: 100%;\n\t}\n</style>"""
    assert _rule_bodies(other, "wide-thing") == []

    hovered = """<style>\n\t:global(.wide-thing:hover) {\n\t\tinline-size: 46rem;\n\t}\n</style>"""
    assert _A_SIZE.search(_rule_bodies(hovered, "wide-thing")[0])

    assert _sheet_classes("""<Modal sheetClass={'picked'} />""") == {"picked"}
