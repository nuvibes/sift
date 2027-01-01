# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

from sift.kernel.settings_registry import ReadBy, SettingError, register_setting

BASE_KEY = "appearance.theme_base"
ACCENT_KEY = "appearance.theme_accent"

ACCENT_HEX_KEY = "appearance.theme_accent_hex"

ACCENT_SWATCHES_KEY = "appearance.theme_accent_swatches"

MAX_SWATCHES = 10

FACE_DISPLAY_KEY = "appearance.theme_face_display"
FACE_BODY_KEY = "appearance.theme_face_body"

CLOCK_KEY = "appearance.clock"

CLOCKS: tuple[str, ...] = ("12", "24")

BASES: tuple[str, ...] = ("obsidian", "midnight", "graphite", "chrome")

NAMED_ACCENTS: tuple[str, ...] = ("blue", "magenta", "red", "gold", "green", "cyan")

CUSTOM_ACCENT = "custom"

ACCENTS: tuple[str, ...] = (*NAMED_ACCENTS, CUSTOM_ACCENT)

DISPLAY_FACES: tuple[str, ...] = (
    "archivo",
    "space-grotesk",
    "geist-mono",
    "manrope",
    "jetbrains-mono",
)
DISPLAY_FACE_LABELS: tuple[str, ...] = (
    "Archivo",
    "Space Grotesk",
    "Geist Mono",
    "Manrope",
    "JetBrains Mono",
)

BODY_FACES: tuple[str, ...] = (
    "instrument-sans",
    "inter",
    "geist",
    "public-sans",
    "sora",
    "dm-sans",
)
BODY_FACE_LABELS: tuple[str, ...] = (
    "Instrument Sans",
    "Inter",
    "Geist",
    "Public Sans",
    "Sora",
    "DM Sans",
)


def _colour(value: object) -> str:
    if not isinstance(value, str):
        raise SettingError("expected a color, written as a hash and six digits")
    text = value.strip()
    if _HEX.fullmatch(text) is None:
        raise SettingError("expected a color as a hash and six digits, using 0 to 9 and a to f")
    return text.lower()


def _swatches(value: object) -> list[str]:
    if not isinstance(value, list):
        raise SettingError("expected a list of colors")
    if len(value) > MAX_SWATCHES:
        raise SettingError(f"at most {MAX_SWATCHES} colors may be saved")
    kept = [_colour(one) for one in value]
    if len(set(kept)) != len(kept):
        raise SettingError("each color may be saved once")
    return kept


_HEX = re.compile(r"#[0-9a-fA-F]{6}")

register_setting(
    key=BASE_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="midnight",
    choices=BASES,
    choice_labels=("Obsidian", "Midnight", "Graphite", "Chrome"),
    section="Appearance",
    label="Background",
    disclosure=(
        "Obsidian is pure black. Midnight is almost black, and it's the default. Graphite"
        " and Chrome are neutral grays, and Chrome is lighter."
    ),
    help="Choose Sift's background color.",
)

register_setting(
    key=ACCENT_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="blue",
    choices=ACCENTS,
    choice_labels=("Blue", "Magenta", "Red", "Gold", "Green", "Cyan", "Custom"),
    section="Appearance",
    label="Accent color",
    disclosure=(
        "All six colors have the same brightness, so they're equally easy to see. Sift"
        " adjusts custom colors so they're easy to see too."
    ),
    help="Choose the color for anything that's selected, focused or playing.",
)

register_setting(
    key=ACCENT_HEX_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="#2563eb",
    validator=_colour,
    section="Appearance",
    label="Custom accent color",
    help="Enter a custom accent color as a hex code, such as #6366F1.",
    disclosure="This only applies when Accent color is Custom.",
)

register_setting(
    key=ACCENT_SWATCHES_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=[],
    validator=_swatches,
    section="Appearance",
    label="Saved accent colors",
    help="Save up to ten custom colors.",
    disclosure="Click a saved color to use it.",
)

register_setting(
    key=FACE_DISPLAY_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="archivo",
    choices=DISPLAY_FACES,
    choice_labels=DISPLAY_FACE_LABELS,
    section="Appearance",
    label="Main font",
    help="Choose the font for headings and numbers.",
    disclosure="This doesn't change the text size.",
)

register_setting(
    key=FACE_BODY_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="instrument-sans",
    choices=BODY_FACES,
    choice_labels=BODY_FACE_LABELS,
    section="Appearance",
    label="Secondary font",
    help="Choose the font for all other text.",
    disclosure="Font pairings set both fonts, and you can still change each one separately.",
)

register_setting(
    key=CLOCK_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="12",
    choices=CLOCKS,
    choice_labels=("12-hour", "24-hour"),
    section="Appearance",
    label="Clock",
    help="Choose how Sift shows the time.",
)

__all__ = [
    "ACCENTS",
    "ACCENT_HEX_KEY",
    "ACCENT_KEY",
    "ACCENT_SWATCHES_KEY",
    "BASES",
    "BASE_KEY",
    "BODY_FACES",
    "BODY_FACE_LABELS",
    "CLOCKS",
    "CLOCK_KEY",
    "CUSTOM_ACCENT",
    "DISPLAY_FACES",
    "DISPLAY_FACE_LABELS",
    "FACE_BODY_KEY",
    "FACE_DISPLAY_KEY",
    "MAX_SWATCHES",
    "NAMED_ACCENTS",
]
