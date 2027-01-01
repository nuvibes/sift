# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.settings_registry import ReadBy, Scope, SettingError, get_registered
from sift.slices.theming import (
    ACCENT_HEX_KEY,
    ACCENT_KEY,
    ACCENT_SWATCHES_KEY,
    ACCENTS,
    BASE_KEY,
    BASES,
    BODY_FACE_LABELS,
    BODY_FACES,
    CLOCK_KEY,
    CLOCKS,
    DISPLAY_FACE_LABELS,
    DISPLAY_FACES,
    FACE_BODY_KEY,
    FACE_DISPLAY_KEY,
    MAX_SWATCHES,
)

pytestmark = [pytest.mark.regression]

EXPECTED = (
    (BASE_KEY, BASES, "midnight"),
    (ACCENT_KEY, ACCENTS, "blue"),
    (FACE_DISPLAY_KEY, DISPLAY_FACES, "archivo"),
    (FACE_BODY_KEY, BODY_FACES, "instrument-sans"),
    (CLOCK_KEY, CLOCKS, "12"),
)

APP_CSS = Path(__file__).resolve().parents[5] / "frontend" / "src" / "app.css"


@pytest.mark.parametrize(("key", "choices", "default"), EXPECTED)
def test_each_choice_is_per_account_and_drawn_from_a_fixed_set(
    key: str, choices: tuple[str, ...], default: str
) -> None:
    setting = get_registered(key)
    assert setting is not None, f"{key} is not registered: the browser would be refused on save"
    assert setting.scope is Scope.USER, f"{key} must be per-account, not instance-wide"
    assert setting.read_by is ReadBy.CLIENT, f"{key} is acted on by the browser, not the server"
    assert setting.choices == choices
    assert setting.default == default
    assert default in choices


@pytest.mark.parametrize(("key", "choices", "_default"), EXPECTED)
def test_a_value_outside_the_set_is_refused(
    key: str, choices: tuple[str, ...], _default: str
) -> None:
    setting = get_registered(key)
    assert setting is not None
    with pytest.raises(SettingError):
        setting.validate("no-such-theme")


def test_the_clock_is_twelve_hour_until_somebody_chooses_twenty_four() -> None:
    setting = get_registered(CLOCK_KEY)
    assert setting is not None
    assert setting.section == "Appearance"
    assert dict(zip(CLOCKS, setting.choice_labels or (), strict=True)) == {
        "12": "12-hour",
        "24": "24-hour",
    }


def test_the_four_sets_have_no_name_in_common() -> None:
    sets = (BASES, ACCENTS, DISPLAY_FACES, BODY_FACES)
    for index, one in enumerate(sets):
        for other in sets[index + 1 :]:
            assert set(one).isdisjoint(other), (one, other)


def test_each_face_is_named_on_screen() -> None:
    for key, labels in ((FACE_DISPLAY_KEY, DISPLAY_FACE_LABELS), (FACE_BODY_KEY, BODY_FACE_LABELS)):
        setting = get_registered(key)
        assert setting is not None
        assert setting.choice_labels == labels
        assert setting.choices is not None
        assert len(labels) == len(setting.choices)


@pytest.mark.skipif(not APP_CSS.exists(), reason="the client is not checked out here")
def test_every_face_and_base_offered_is_a_rule_in_the_stylesheet() -> None:
    css = re.sub(r"/\*.*?\*/", " ", APP_CSS.read_text(encoding="utf-8"), flags=re.S)
    for attribute, names in (
        ("data-face-display", DISPLAY_FACES),
        ("data-face-body", BODY_FACES),
        ("data-base", BASES),
    ):
        ruled = set(re.findall(rf"\[{attribute}='([^']+)'\]", css))
        assert ruled == set(names), attribute


def test_the_colour_is_free_text_checked_for_shape() -> None:
    setting = get_registered(ACCENT_HEX_KEY)
    assert setting is not None
    assert setting.scope is Scope.USER
    assert setting.read_by is ReadBy.CLIENT
    assert setting.choices is None, "a colour is not a menu"

    for refused in ("burnt umber", "2563eb", "#2563e", "#2563ebb", "#2563eg", "", 16):
        with pytest.raises(SettingError):
            setting.validate(refused)

    assert setting.validate("#A831B7") == "#a831b7"


@pytest.mark.skipif(not APP_CSS.exists(), reason="the client is not checked out here")
def test_the_starting_colour_is_the_accent_the_stylesheet_already_draws() -> None:
    setting = get_registered(ACCENT_HEX_KEY)
    assert setting is not None

    css = re.sub(r"/\*.*?\*/", " ", APP_CSS.read_text(encoding="utf-8"), flags=re.S)
    block = re.search(r":root,\s*\[data-accent='blue'\]\s*\{([^}]*)\}", css)
    assert block is not None, "the default accent is not in app.css under that selector"
    shipped = re.search(r"--p-accent\s*:\s*([^;]+);", block.group(1))
    assert shipped is not None

    assert setting.default == shipped.group(1).strip().lower()


def test_the_names_are_the_shape_the_boot_script_will_accept() -> None:
    shape = re.compile(r"^[a-z][a-z0-9-]{0,23}$")
    for names in (BASES, ACCENTS, DISPLAY_FACES, BODY_FACES):
        for name in names:
            assert shape.match(name), f"{name} would be refused by the boot script"


def _colours(count: int) -> list[str]:
    return [f"#{index:06x}" for index in range(count)]


def test_the_kept_colours_are_a_per_account_list_starting_empty() -> None:
    setting = get_registered(ACCENT_SWATCHES_KEY)
    assert setting is not None
    assert setting.scope is Scope.USER
    assert setting.read_by is ReadBy.CLIENT
    assert setting.section == "Appearance"
    assert setting.default == []
    assert setting.choices is None, "a list of colours is not a menu"


def test_each_kept_colour_is_checked_for_shape_and_stored_in_one_spelling() -> None:
    setting = get_registered(ACCENT_SWATCHES_KEY)
    assert setting is not None
    assert setting.validate(["#A831B7", " #00ff7f "]) == ["#a831b7", "#00ff7f"]
    for refused in ("#a831b7", ["burnt umber"], ["#a831b"], [16], None, {"one": "#a831b7"}):
        with pytest.raises(SettingError):
            setting.validate(refused)


def test_at_most_ten_are_kept() -> None:
    setting = get_registered(ACCENT_SWATCHES_KEY)
    assert setting is not None
    assert MAX_SWATCHES == 10
    assert setting.validate(_colours(MAX_SWATCHES)) == _colours(MAX_SWATCHES)
    with pytest.raises(SettingError, match="at most 10"):
        setting.validate(_colours(MAX_SWATCHES + 1))


def test_a_colour_is_kept_once_whatever_its_spelling() -> None:
    setting = get_registered(ACCENT_SWATCHES_KEY)
    assert setting is not None
    with pytest.raises(SettingError, match="once"):
        setting.validate(["#a831b7", "#A831B7"])
