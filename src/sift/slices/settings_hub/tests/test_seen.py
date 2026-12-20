# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tip seen once stays seen for that user only, and a new occasion of it is a new value."""

from __future__ import annotations

import pytest

from sift.kernel.settings_registry import SettingError
from sift.slices.settings_hub.seen import TIPS
from sift.slices.settings_hub.service import SettingsService, UnknownSetting
from sift.slices.settings_hub.tests.conftest import Users

FIRST_RUN = "seen.tour.first_run"
UPDATED = "seen.notice.updated"


async def test_a_tip_seen_by_one_user_is_unseen_by_another(
    service: SettingsService, users: Users
) -> None:
    await service.arrange(users.admin, {FIRST_RUN: "seen"})

    assert (await service.interface(users.admin)).get(FIRST_RUN) == "seen"
    assert FIRST_RUN not in await service.interface(users.guest_a)


async def test_a_new_occasion_replaces_the_one_seen(service: SettingsService, users: Users) -> None:
    await service.arrange(users.admin, {UPDATED: "0.2.6"})
    await service.arrange(users.admin, {UPDATED: "0.2.7"})

    assert (await service.interface(users.admin))[UPDATED] == "0.2.7"


async def test_starting_a_tour_again_clears_its_mark(
    service: SettingsService, users: Users
) -> None:
    await service.arrange(users.admin, {FIRST_RUN: "seen"})
    await service.arrange(users.admin, {FIRST_RUN: None})

    assert FIRST_RUN not in await service.interface(users.admin)


async def test_every_tip_has_a_key(service: SettingsService, users: Users) -> None:
    await service.arrange(users.guest_a, {f"seen.{tip}": "seen" for tip in TIPS})

    assert len(await service.interface(users.guest_a)) == len(TIPS)


async def test_a_tip_nothing_declares_is_refused(service: SettingsService, users: Users) -> None:
    with pytest.raises(UnknownSetting):
        await service.arrange(users.admin, {"seen.tour.anything": "seen"})


async def test_a_value_that_is_not_an_occasion_is_refused(
    service: SettingsService, users: Users
) -> None:
    with pytest.raises(SettingError):
        await service.arrange(users.admin, {FIRST_RUN: "not one word"})
