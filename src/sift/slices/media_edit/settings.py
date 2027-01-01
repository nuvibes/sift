# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from sift.kernel.settings_registry import ReadBy, register_setting, retire_setting

BYTES_PER_MEGABYTE = 1_000_000


class Preset(StrEnum):
    """The named targets. `CUSTOM` carries its number in the request instead of in a setting."""

    SMALL = "small"
    STANDARD = "standard"
    LARGE = "large"
    VERY_LARGE = "very_large"
    CUSTOM = "custom"


SMALL_KEY = "compress.target_small_mb"
STANDARD_KEY = "compress.target_standard_mb"
LARGE_KEY = "compress.target_large_mb"
VERY_LARGE_KEY = "compress.target_very_large_mb"

KEY_FOR_PRESET: Mapping[Preset, str] = {
    Preset.SMALL: SMALL_KEY,
    Preset.STANDARD: STANDARD_KEY,
    Preset.LARGE: LARGE_KEY,
    Preset.VERY_LARGE: VERY_LARGE_KEY,
}

DEFAULTS: Mapping[Preset, int] = {
    Preset.SMALL: 10,
    Preset.STANDARD: 50,
    Preset.LARGE: 100,
    Preset.VERY_LARGE: 1000,
}

MINIMUM_TARGET_MB = 1
MAXIMUM_TARGET_MB = 100_000

STARTS_AT: Mapping[Preset, str] = {
    Preset.SMALL: "Discord's upload limit without Nitro.",
    Preset.STANDARD: "Discord's upload limit with Nitro Basic, or at server boost level 2.",
    Preset.LARGE: "Discord's upload limit at server boost level 3.",
    Preset.VERY_LARGE: "Discord's upload limit with Nitro.",
}


MEGABYTES_PER_GIGABYTE = 1000


def said_size(megabytes: int) -> str:
    if megabytes % MEGABYTES_PER_GIGABYTE == 0:
        return f"{megabytes // MEGABYTES_PER_GIGABYTE} GB"
    return f"{megabytes} MB"


def size_help(preset: Preset) -> str:
    return (
        f"Default target file size is {said_size(DEFAULTS[preset])}, which is {STARTS_AT[preset]}"
    )


GIF_FORMAT_KEY = "edit.gif_format"

RETIRED_GIF_FORMAT_KEY = "edit.animation_format"

DEFAULT_GIF_FORMAT = "avif"

GIF_FORMATS: tuple[str, ...] = ("gif", "webp", "avif")


@dataclass(frozen=True, slots=True)
class GifFormatName:
    spoken: str
    article: str
    note: str


GIF_FORMAT_NAMES: Mapping[str, GifFormatName] = {
    "gif": GifFormatName(spoken="GIF", article="a", note="largest"),
    "webp": GifFormatName(spoken="WebP", article="a", note="balanced"),
    "avif": GifFormatName(spoken="AVIF", article="an", note="best"),
}

GIF_FORMAT_LABELS: tuple[str, ...] = tuple(
    f"{GIF_FORMAT_NAMES[key].spoken} ({GIF_FORMAT_NAMES[key].note})" for key in GIF_FORMATS
)


def resolve_gif_format(raw: object) -> str:
    return raw if isinstance(raw, str) and raw in GIF_FORMATS else DEFAULT_GIF_FORMAT


def register() -> None:
    register_setting(
        key=GIF_FORMAT_KEY,
        scope="app",
        default=DEFAULT_GIF_FORMAT,
        section="Editing",
        label="Save GIFs as",
        help="Choose the file format for GIFs you create from a video.",
        disclosure="A .gif file opens anywhere, but WebP and AVIF files are much smaller.",
        choices=list(GIF_FORMATS),
        choice_labels=list(GIF_FORMAT_LABELS),
        read_by=ReadBy.SERVER,
    )
    retire_setting(
        RETIRED_GIF_FORMAT_KEY,
        into=(GIF_FORMAT_KEY,),
        read=lambda values: values[0],
        write=lambda value, _current: (value,),
        why="the stored word for a moving picture is GIF, as it's on screen",
    )
    for preset, label in (
        (Preset.SMALL, "Small"),
        (Preset.STANDARD, "Standard"),
        (Preset.LARGE, "Large"),
        (Preset.VERY_LARGE, "Very large"),
    ):
        register_setting(
            key=KEY_FOR_PRESET[preset],
            scope="app",
            default=DEFAULTS[preset],
            section="Editing",
            label=label,
            help=size_help(preset),
            minimum=MINIMUM_TARGET_MB,
            maximum=MAXIMUM_TARGET_MB,
            unit="MB",
            read_by=ReadBy.SERVER,
        )


def resolve_target_mb(raw: object, preset: Preset) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return DEFAULTS[preset]
    if raw < MINIMUM_TARGET_MB or raw > MAXIMUM_TARGET_MB:
        return DEFAULTS[preset]
    return raw
