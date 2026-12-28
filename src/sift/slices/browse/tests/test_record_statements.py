# SPDX-License-Identifier: AGPL-3.0-or-later
"""The file record the viewer asks for on every open stays a handful of statements."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from sift.kernel import db as db_module
from sift.kernel import foreground
from sift.kernel.access import Role, Viewer
from sift.kernel.content import DerivativeKind
from sift.kernel.db_readers import PointRead
from sift.kernel.mp4 import NEEDS_REPAIR_BYTES
from sift.slices.browse.service import BrowseService
from sift.slices.browse.tests.conftest import (
    Library,
    db_path,
    give_derivative,
    share,
    sign_in,
    write,
)

#: The most statements one read of a file's record may run, the session's own included.
MOST_STATEMENTS = 17


@pytest.fixture
def statements(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """Every statement a request ran, by name: a job's or a timer's is not the record's, and
    the statements inside `in_one_trip` are not heard."""
    heard: Counter[str] = Counter()
    judged = db_module._judged

    @contextmanager
    def counted(
        stage: str, statement: str | PointRead, *rest: Any, **options: Any
    ) -> Iterator[Any]:
        if foreground.serving():
            heard[db_module.statement_name(statement)] += 1
        with judged(stage, statement, *rest, **options) as timing:
            yield timing

    monkeypatch.setattr(db_module, "_judged", counted)
    return heard


def test_a_files_record_is_read_in_a_handful_of_statements(
    client: TestClient, library: Library, statements: Counter[str]
) -> None:
    sign_in(client, "admin")
    client.get(f"/api/assets/{library.shared}")
    statements.clear()

    assert client.get(f"/api/assets/{library.shared}").status_code == 200

    assert 0 < sum(statements.values()) <= MOST_STATEMENTS, sorted(statements.items())
    # The History tab counts its own lines when it is asked; the record never walks them.
    assert not [name for name in statements if name.startswith("history.")]
    assert not [name for name in statements if "sqlite_master" in name]


def test_a_file_with_a_scrub_strip_has_its_row_read_once(
    client: TestClient, library: Library, statements: Counter[str]
) -> None:
    """The strip goes by the check the record passed, which was that row. A guest asks, as an
    admin's record reads the row once more for what a stash-box says of it."""
    layout = {"columns": 5, "rows": 6, "tile_width": 320}
    give_derivative(client, library.shared, DerivativeKind.SPRITE, params=layout)
    share(client, library.shared, sign_in(client, "guest"))
    client.get(f"/api/assets/{library.shared}")
    statements.clear()

    record = client.get(f"/api/assets/{library.shared}").json()

    assert record["sprite"]["columns"] == 5
    assert statements["access.one_asset"] == 1, sorted(statements.items())


def test_the_repair_setting_is_read_only_for_a_file_that_needs_repairing(
    client: TestClient, library: Library, statements: Counter[str]
) -> None:
    sign_in(client, "admin")
    gap = "UPDATE assets SET interleave_gap = ? WHERE id = ?"
    read = []
    for wide in (NEEDS_REPAIR_BYTES - 1, NEEDS_REPAIR_BYTES):
        write(db_path(client), [(gap, (wide, library.shared))])
        client.get(f"/api/assets/{library.shared}")
        statements.clear()
        said = client.get(f"/api/assets/{library.shared}").json()["playback_repair"]
        read.append((said, statements["settings.app_value"]))

    assert read == [(None, 0), ("pending", 1)]


async def test_a_locked_tiles_record_has_no_scrub_strip() -> None:
    """The sprite takes the record's check: a shut vault's placeholder is given no strip, and no
    store is asked (there is none here to ask)."""
    service = BrowseService(cast(Any, None), cast(Any, None), cast(Any, None), cast(Any, None))
    locked = cast(Any, SimpleNamespace(view=SimpleNamespace(concealed=True)))
    viewer = Viewer(id="01HX0000000000000000000U01", role=Role.ADMIN)

    assert await service.sprite_of(viewer, locked) is None
