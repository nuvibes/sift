# SPDX-License-Identifier: AGPL-3.0-or-later
"""The setting for the public address keeps a host name and nothing else."""

from __future__ import annotations

import pytest

from sift.kernel.front_door import PUBLIC_ADDRESS_KEY
from sift.kernel.settings_registry import SettingError, get_registered

pytestmark = pytest.mark.unit


def _kept(value: object) -> object:
    found = get_registered(PUBLIC_ADDRESS_KEY)
    assert found is not None
    return found.validate(value)


def test_an_address_is_kept_as_its_host_and_an_empty_one_as_nothing() -> None:
    assert _kept("https://Sift.Example.com/library") == "sift.example.com"
    assert _kept("   ") == ""


@pytest.mark.parametrize("value", [3, None, "not a host name", "https:///"])
def test_what_is_not_an_address_is_refused(value: object) -> None:
    with pytest.raises(SettingError):
        _kept(value)
