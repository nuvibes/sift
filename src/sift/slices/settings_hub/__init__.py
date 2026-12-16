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
    section="Privacy and Security",
    label="Guests can save files",
    help=(
        "Guests can always watch what you share with them. When this is on, they can also save "
        "a copy to their own device."
    ),
    disclosure=(
        "This isn't a lock. A file a guest plays is sent to them whole, so share only what "
        "you're comfortable with a guest keeping."
    ),
)

register_setting(
    key="guests.can_change_sign_in",
    scope="app",
    default=False,
    section="Privacy and Security",
    label="Guests can change their own sign-in",
    help=(
        "When this is on, a guest can change their username, password and PIN, and turn on sign-in "
        "codes. Leave it off if several people use one guest, so none can lock out the rest."
    ),
)


def _public_address(value: Any) -> str:
    """Nothing, or a host name; the scheme a person pasted with it is dropped."""
    if not isinstance(value, str):
        raise SettingError("expected text")
    if not value.strip():
        return ""
    host = host_from(value)
    if host is None:
        raise SettingError("Type a web address, such as sift.example.com.")
    return host


register_setting(
    key=PUBLIC_ADDRESS_KEY,
    scope="app",
    default="",
    section="Privacy and Security",
    label="Public address",
    help=(
        "The web address people outside your network use to reach Sift, such as "
        "sift.example.com. Sift answers nobody outside your network while this is empty."
    ),
    disclosure=(
        "It must be served over HTTPS, by a tunnel or a proxy you set up. From outside, an admin "
        "needs a sign-in code, and nobody can change what reaches the computer Sift runs on."
    ),
    validator=_public_address,
)

# Only an admin sees a full path; the name is removed on the server, never just blurred.
register_setting(
    key=HIDE_ACCOUNT_NAME_KEY,
    scope="user",
    default=False,
    section="Privacy and Security",
    label="Hide my profile folder in paths",
    help=(
        "Where Sift shows a file's full location, the name of your profile folder is blurred. "
        "Your Windows sign-in name is often that folder's name."
    ),
    disclosure=(
        "Only paths inside your profile folder on this device change, since that's the only "
        "place the name appears. A file on another drive or on a network share, such as a NAS, "
        "is shown with its path as it is."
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
