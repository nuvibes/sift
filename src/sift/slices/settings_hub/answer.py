# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

from typing import Any, NotRequired, TypedDict


class AutomaticNumber(TypedDict):
    number: int
    highest: int | None
    measured: bool


class SettingEntry(TypedDict):
    key: str
    scope: str
    default: Any
    section: str
    label: str
    help: str
    value: Any
    disclosure: NotRequired[str]
    choices: NotRequired[list[Any]]
    choice_labels: NotRequired[list[str]]
    choice_notes: NotRequired[list[str | None]]
    minimum: NotRequired[int | float]
    maximum: NotRequired[int | float]
    unit: NotRequired[str]
    automatic_label: NotRequired[str]
    automatic: NotRequired[AutomaticNumber]


class SettingSection(TypedDict):
    name: str
    settings: list[SettingEntry]


class SettingsAnswer(TypedDict):
    sections: list[SettingSection]
    retired: dict[str, list[str]]
