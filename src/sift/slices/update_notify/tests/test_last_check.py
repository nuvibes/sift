# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the last check found reaches the Updates pane, in the same sentence the task's row says."""

from __future__ import annotations

from functools import partial
from typing import Any

import pytest

from sift.kernel.system_proxy import ProxyTrouble
from sift.slices.settings_hub.service import SettingsService
from sift.slices.update_notify.service import (
    NO_LIST,
    UNREAD,
    Release,
    UpdateService,
    fetch_release,
)
from sift.slices.update_notify.tests.test_service import (
    CURRENT,
    NEWER,
    NOTES,
    Feed,
    build,
    fixed_version,
    settings,
)

__all__ = ["fixed_version", "settings"]


class TroubledFeed:
    """A feed the system's proxy stands in front of."""

    async def __call__(self) -> Release | None:
        raise ProxyTrouble("proxy_refused")


async def test_before_any_check_there_is_nothing_to_say(settings: SettingsService) -> None:
    service, _ = build(settings, Feed(Release(version=NEWER, notes=NOTES)))

    assert (await service.report()).last_check is None
    assert (await service.report()).as_dict()["last_check"] is None


async def test_a_current_release_says_up_to_date(settings: SettingsService) -> None:
    service, _ = build(settings, Feed(Release(version=CURRENT, notes=NOTES)))

    said = await service.check()

    assert said == "Sift is up to date."
    assert (await service.report()).last_check == said


async def test_a_newer_release_says_so(settings: SettingsService) -> None:
    service, _ = build(settings, Feed(Release(version=NEWER, notes=NOTES)))

    said = await service.check()

    assert said == f"Sift {NEWER} is available."
    assert (await service.report()).last_check == said


async def test_a_sift_with_no_list_never_says_it_could_not_read_one(
    settings: SettingsService,
) -> None:
    """Started without the desktop app, Sift is given no list of releases and asks for none."""

    def never() -> Any:
        raise AssertionError("a session was opened with no list to read")

    service = UpdateService(settings, partial(fetch_release, never, None))

    said = await service.check()

    assert said == f"{NO_LIST}."
    assert UNREAD not in said
    report = await service.report()
    assert report.last_check == said
    # Nothing was checked, so no moment is said for it.
    assert report.last_checked == 0


async def test_a_feed_not_read_says_so_and_never_reads_as_current(
    settings: SettingsService,
) -> None:
    feed = Feed(Release(version=CURRENT, notes=NOTES))
    service, _ = build(settings, feed)
    await service.check()

    feed.release = None
    said = await service.check()

    assert said == f"{UNREAD}."
    report = await service.report()
    assert report.last_check == said
    # What an earlier check learned is kept, and still does not read as a fresh "up to date".
    assert report.latest_version == CURRENT
    assert report.last_check != "Sift is up to date."


async def test_a_proxy_in_the_way_is_named(settings: SettingsService) -> None:
    service = UpdateService(settings, TroubledFeed(), clock=lambda: 1000.0)

    said = await service.check()

    assert said == ProxyTrouble("proxy_refused").after(UNREAD)
    assert said != f"{UNREAD}."
    assert (await service.report()).last_check == said


@pytest.mark.parametrize("first", [CURRENT, NEWER])
async def test_the_newest_check_is_the_one_said(settings: SettingsService, first: str) -> None:
    feed = Feed(Release(version=first, notes=NOTES))
    service, _ = build(settings, feed)
    await service.check()
    feed.release = Release(version=NEWER if first == CURRENT else CURRENT, notes=NOTES)

    said = await service.check()

    assert (await service.report()).last_check == said
