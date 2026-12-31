# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings: storing preferences and the screen that edits them; the registry declares them."""

from __future__ import annotations

from typing import Any

from sift.kernel.front_door import PUBLIC_ADDRESS_KEY, host_from
from sift.kernel.settings_registry import SettingError, register_setting
from sift.kernel.where import HIDE_ACCOUNT_NAME_KEY
from sift.slices.settings_hub import schema
from sift.slices.settings_hub.router import router
from sift.slices.settings_hub.service import (
    SERVICE,
    ScopeForbidden,
    SettingsService,
    UnknownSetting,
)

# Friction, not protection: a file a guest plays is streamed whole, so it is off by default.
register_setting(
    key="guests.can_save_to_device",
    scope="app",
    default=False,
    section="User Management",
    label="Guests can save files",
    help="Let guests save copies of the files you share with them.",
    disclosure=(
        "Turning this off doesn't fully prevent it, because Sift sends the whole file to"
        " a guest who plays it. Only share files you're comfortable with a guest keeping."
    ),
)

register_setting(
    key="guests.can_change_sign_in",
    scope="app",
    default=False,
    section="User Management",
    label="Guests can change their own sign-in",
    help="Let guests change their username and password, and turn on sign-in codes.",
    disclosure=(
        "Keep this off if several people share one guest account, so one of them can't"
        " lock out the rest."
    ),
)


def _public_address(value: Any) -> str:
    """Nothing, or a host name; the scheme a person pasted with it is dropped."""
    if not isinstance(value, str):
        raise SettingError("Enter some text.")
    if not value.strip():
        return ""
    host = host_from(value)
    if host is None:
        raise SettingError("Enter a web address, such as sift.example.com.")
    return host


register_setting(
    key=PUBLIC_ADDRESS_KEY,
    scope="app",
    default="",
    section="Privacy and Security",
    label="Public address",
    help=(
        "Set the web address you use to open Sift from outside your network. Leave this"
        " empty to only allow your own network."
    ),
    disclosure=(
        "For example, sift.example.com. It needs to use HTTPS through a tunnel or proxy"
        " you set up. From outside your network, admins need a sign-in code, and nobody"
        " can change settings for the computer running Sift."
    ),
    validator=_public_address,
)

# Only an admin sees a full path; the name is removed on the server, never just blurred.
register_setting(
    key=HIDE_ACCOUNT_NAME_KEY,
    scope="user",
    default=False,
    section="Privacy and Security",
    label="Hide your profile folder in paths",
    admins_only=True,
    help=("Blur the name of your Windows profile folder in file paths."),
    disclosure=(
        "This folder often has the same name you use to sign in to Windows. Sift only blurs it"
        " in paths inside your profile folder on the computer running Sift, not on other"
        " drives or network shares."
    ),
)

__all__ = [
    "SERVICE",
    "ScopeForbidden",
    "SettingsService",
    "UnknownSetting",
    "router",
    "schema",
]
