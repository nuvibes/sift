# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.settings_registry import SettingError
from sift.slices.settings_hub.service import SettingsService
from sift.slices.theming import (
    ACCENT_HEX_KEY,
    ACCENT_KEY,
    ACCENT_SWATCHES_KEY,
    BASE_KEY,
    FACE_DISPLAY_KEY,
)
from sift.testing.fixtures import create_user

pytestmark = [pytest.mark.regression]


@pytest.fixture
async def service(temp_db: Database) -> SettingsService:
    import sift.main  # noqa: F401

    await temp_db.initialize_schema()
    return SettingsService(temp_db)


@pytest.fixture
async def two_people(temp_db: Database, service: SettingsService) -> tuple[Viewer, Viewer]:
    return (
        await create_user(temp_db, Role.ADMIN),
        await create_user(temp_db, Role.GUEST),
    )


async def test_one_persons_look_leaves_everybody_elses_alone(
    service: SettingsService, two_people: tuple[Viewer, Viewer]
) -> None:
    admin, guest = two_people

    await service.apply(
        admin, {BASE_KEY: "chrome", ACCENT_KEY: "magenta", FACE_DISPLAY_KEY: "geist-mono"}
    )

    assert await service.get_user(admin.id, BASE_KEY) == "chrome"
    assert await service.get_user(admin.id, ACCENT_KEY) == "magenta"
    assert await service.get_user(admin.id, FACE_DISPLAY_KEY) == "geist-mono"

    assert await service.get_user(guest.id, BASE_KEY) == "midnight"
    assert await service.get_user(guest.id, ACCENT_KEY) == "blue"
    assert await service.get_user(guest.id, FACE_DISPLAY_KEY) == "archivo"


async def test_a_guest_may_change_their_own(
    service: SettingsService, two_people: tuple[Viewer, Viewer]
) -> None:
    admin, guest = two_people

    await service.apply(guest, {ACCENT_KEY: "cyan"})

    assert await service.get_user(guest.id, ACCENT_KEY) == "cyan"
    assert await service.get_user(admin.id, ACCENT_KEY) == "blue"


async def test_a_theme_that_does_not_exist_is_refused(
    service: SettingsService, two_people: tuple[Viewer, Viewer]
) -> None:
    admin, _ = two_people

    with pytest.raises(SettingError):
        await service.apply(admin, {ACCENT_KEY: "chartreuse"})

    assert await service.get_user(admin.id, ACCENT_KEY) == "blue"


async def test_a_colour_that_is_not_one_is_refused_and_a_colour_is_kept(
    service: SettingsService, two_people: tuple[Viewer, Viewer]
) -> None:
    admin, _ = two_people

    with pytest.raises(SettingError):
        await service.apply(admin, {ACCENT_HEX_KEY: "burnt umber"})

    await service.apply(admin, {ACCENT_HEX_KEY: "#A831B7"})

    assert await service.get_user(admin.id, ACCENT_HEX_KEY) == "#a831b7"


async def test_kept_colours_are_each_persons_own_and_an_eleventh_is_refused(
    service: SettingsService, two_people: tuple[Viewer, Viewer]
) -> None:
    admin, guest = two_people
    ten = [f"#{index:06x}" for index in range(10)]

    await service.apply(guest, {ACCENT_SWATCHES_KEY: ["#A831B7"]})
    await service.apply(admin, {ACCENT_SWATCHES_KEY: ten})

    assert await service.get_user(guest.id, ACCENT_SWATCHES_KEY) == ["#a831b7"]
    assert await service.get_user(admin.id, ACCENT_SWATCHES_KEY) == ten

    with pytest.raises(SettingError):
        await service.apply(admin, {ACCENT_SWATCHES_KEY: [*ten, "#ffffff"]})
    assert await service.get_user(admin.id, ACCENT_SWATCHES_KEY) == ten
