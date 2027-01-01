# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.settings_registry import SECTIONS, Scope, registered_settings

pytestmark = [pytest.mark.regression]


@pytest.fixture(autouse=True)
def _load_every_slice() -> None:
    import sift.main  # noqa: F401


def test_at_least_one_setting_is_registered() -> None:
    assert registered_settings()


def test_every_registered_setting_is_fit_for_a_screen() -> None:
    for setting in registered_settings().values():
        assert setting.label.strip(), f"{setting.key} has no label"
        assert setting.help.strip(), f"{setting.key} has no help text"
        assert setting.section in SECTIONS, f"{setting.key} names an unknown section"
        assert isinstance(setting.scope, Scope), f"{setting.key} has an invalid scope"


def test_no_setting_uses_a_raw_key_as_its_label() -> None:
    for setting in registered_settings().values():
        assert setting.label != setting.key, f"{setting.key} uses its key as its label"
