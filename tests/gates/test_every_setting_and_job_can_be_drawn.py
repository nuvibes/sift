# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import importlib
import pkgutil
from pathlib import Path
from typing import Any

import pytest

import sift.slices
from sift.kernel.settings_registry import Setting, registered_settings

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[2]
_SOURCE = _ROOT / "src" / "sift"
_CONTROLS = _ROOT / "frontend" / "src" / "lib" / "settings-ui" / "control.ts"


def _load_every_slice() -> None:
    for module in pkgutil.iter_modules(sift.slices.__path__):
        importlib.import_module(f"sift.slices.{module.name}")


MENU = "menu"
TOGGLE = "toggle"
SLIDER = "slider"
NUMBER = "number"
TEXT = "text"

SHAPES = (MENU, TOGGLE, SLIDER, NUMBER, TEXT)


def shape_of(setting: Setting) -> str | None:
    if setting.choices is not None:
        return MENU
    default: Any = setting.default
    if isinstance(default, bool):
        return TOGGLE
    if isinstance(default, int):
        return SLIDER if setting.unit == "%" else NUMBER
    if isinstance(default, str):
        return TEXT
    return None


DRAWN_BY_THEIR_OWN_CONTROL: dict[str, str] = {
    "appearance.theme_accent_swatches": (
        "a list of colours, drawn as dots under the accents by the accent picker on Appearance"
    ),
}


def test_every_registered_setting_has_a_shape_to_draw() -> None:
    _load_every_slice()
    settings = registered_settings()
    assert settings, "no settings were registered, so this gate would pass by finding nothing"

    undrawable = sorted(
        key
        for key, one in settings.items()
        if shape_of(one) is None and key not in DRAWN_BY_THEIR_OWN_CONTROL
    )
    assert not undrawable, (
        "these settings declare nothing the settings screen can pick a control from, so a row for "
        "one would fall through to whatever the client draws last: " + ", ".join(undrawable)
    )


def test_nothing_is_excused_by_accident() -> None:
    _load_every_slice()
    settings = registered_settings()
    for key in DRAWN_BY_THEIR_OWN_CONTROL:
        assert key in settings, f"`{key}` is excused here and is not a registered setting"
        assert shape_of(settings[key]) is None, f"`{key}` has a row shape and needs no excuse"


def test_a_number_never_asks_for_a_toggle() -> None:
    _load_every_slice()
    for key, setting in registered_settings().items():
        if isinstance(setting.default, bool):
            continue
        if isinstance(setting.default, int):
            assert shape_of(setting) != TOGGLE, f"{key} holds a number and asks for a switch"


def test_every_option_has_something_to_call_it() -> None:
    _load_every_slice()
    for key, setting in registered_settings().items():
        if setting.choices is None:
            continue
        assert setting.choice_labels is not None, f"{key} has choices and no names for them"
        assert len(setting.choice_labels) == len(setting.choices), (
            f"{key} has {len(setting.choices)} choices and "
            f"{len(setting.choice_labels)} names for them"
        )


NOTE_WORDS = 14


def note_faults(label: str, note: str) -> list[str]:
    faults = []
    if "\n" in note or len(note.split()) > NOTE_WORDS:
        faults.append(f"more than one short line ({len(note.split())} words, {NOTE_WORDS} at most)")
    if note.rstrip().endswith("."):
        faults.append("ends with a full stop, which no menu note in Sift does")
    if note.strip().casefold() == label.strip().casefold():
        faults.append("says only the option's name again")
    return faults


def test_every_note_belongs_to_a_choice_and_reads_as_one_line() -> None:
    _load_every_slice()
    noted = 0
    for key, setting in registered_settings().items():
        if setting.choice_notes is None:
            continue
        assert setting.choices is not None and setting.choice_labels is not None
        assert len(setting.choice_notes) == len(setting.choices), f"{key} notes are out of step"
        for label, note in zip(setting.choice_labels, setting.choice_notes, strict=True):
            if note is None:
                continue
            noted += 1
            faults = note_faults(label, note)
            assert not faults, f"{key}, option {label!r}: " + "; ".join(faults)
    assert noted >= 10, f"only {noted} notes, so this gate would pass by finding none"


def test_the_note_checks_can_actually_fail() -> None:
    assert note_faults("Fast", "Fast")
    assert note_faults("Fast", "Looks half as often.")
    assert note_faults("Fast", " ".join(["word"] * (NOTE_WORDS + 1)))
    assert note_faults("Fast", "Looks half as often\nand sooner")
    assert note_faults("Fast", "Looks half as often and finishes sooner") == []


@pytest.mark.skipif(not _CONTROLS.exists(), reason="the client is not checked out here")
def test_the_client_has_a_branch_for_every_shape() -> None:
    source = _CONTROLS.read_text(encoding="utf-8")
    missing = [shape for shape in SHAPES if f"'{shape}'" not in source]
    assert not missing, (
        "the settings screen has no branch for: "
        + ", ".join(missing)
        + ": a setting of that shape would be drawn by whatever comes last instead"
    )


def _registrations() -> list[tuple[Path, int, ast.Call]]:
    found: list[tuple[Path, int, ast.Call]] = []
    for path in _SOURCE.rglob("*.py"):
        if "tests" in path.parts or "testing" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "register_handler":
                found.append((path, node.lineno, node))
    return found


def _named(call: ast.Call) -> str | None:
    for keyword in call.keywords:
        if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
            value = keyword.value.value
            return value if isinstance(value, str) else None
    return None


def test_every_job_says_what_it_is_called() -> None:
    calls = _registrations()
    assert calls, "no job registrations were found, so this gate would pass by finding nothing"

    for path, line, call in calls:
        where = f"{path.relative_to(_ROOT)}:{line}"
        name = _named(call)
        if name is None:
            continue
        assert name.strip(), f"{where} registers a job with a blank name"
        assert name[0].isupper(), f"{where} names a job {name!r}, which does not start a sentence"
        assert "_" not in name, (
            f"{where} names a job {name!r}, which still reads as an internal name"
        )
