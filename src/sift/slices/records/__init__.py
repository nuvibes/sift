# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.settings_registry import ReadBy, register_setting
from sift.slices.records.models import FieldDescription, FieldRegistry
from sift.slices.records.router import router

UNITS_KEY = "appearance.units"

UNITS = ("metric", "imperial")

register_setting(
    key=UNITS_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="imperial",
    choices=UNITS,
    choice_labels=("Centimeters", "Feet and inches"),
    section="Appearance",
    label="Units",
    help="Choose the units for height.",
    disclosure="This only changes how Sift shows heights.",
)

__all__ = ["UNITS", "UNITS_KEY", "FieldDescription", "FieldRegistry", "router"]
