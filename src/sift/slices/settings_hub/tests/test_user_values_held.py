# SPDX-License-Identifier: AGPL-3.0-or-later
"""A per-user value is read from the database once and held until a save moves it: every request
asks for the vault's settings, and a save must still be seen by the very next read."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from sift.kernel import db as db_module
from sift.kernel.db import Database
from sift.slices.settings_hub.service import SettingsService
from sift.slices.settings_hub.tests.conftest import LOOP_KEY, Users

pytestmark = [pytest.mark.integration]


@contextmanager
def _statements(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    heard: list[str] = []
    judged = db_module._judged

    @contextmanager
    def counted(stage: str, statement: Any, *rest: Any, **options: Any) -> Iterator[Any]:
        heard.append(db_module.statement_name(statement))
        with judged(stage, statement, *rest, **options) as timing:
            yield timing

    monkeypatch.setattr(db_module, "_judged", counted)
    yield heard


async def test_a_user_value_read_again_asks_the_database_once(
    service: SettingsService, users: Users, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.after_boot_settled()
    with _statements(monkeypatch) as heard:
        read = [await service.get_user(users.guest_a.id, LOOP_KEY) for _ in range(5)]
    assert (read, heard) == (["loop_one"] * 5, ["settings.user_value"])


async def test_a_save_is_read_at_once_and_moves_no_other_user(
    service: SettingsService, users: Users
) -> None:
    assert await service.get_user(users.guest_a.id, LOOP_KEY) == "loop_one"
    assert await service.get_user(users.guest_b.id, LOOP_KEY) == "loop_one"

    await service.apply(users.guest_a, {LOOP_KEY: "once"})

    assert await service.get_user(users.guest_a.id, LOOP_KEY) == "once"
    assert await service.get_user(users.guest_b.id, LOOP_KEY) == "loop_one"


async def test_a_read_a_save_overtook_keeps_nothing(
    service: SettingsService, users: Users, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read that fetched the old value while a save committed answers it once, then lets go."""
    fetch_one = temp_db.fetch_one
    saved: list[bool] = []

    async def overtaken(statement: Any, params: Any = ()) -> Any:
        row = await fetch_one(statement, params)
        if not saved:
            saved.append(True)
            await service.apply(users.guest_a, {LOOP_KEY: "once"})
        return row

    monkeypatch.setattr(temp_db, "fetch_one", overtaken)
    assert await service.get_user(users.guest_a.id, LOOP_KEY) == "loop_one"

    assert await service.get_user(users.guest_a.id, LOOP_KEY) == "once"
