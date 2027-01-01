# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi import HTTPException, status

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.library_write import LibraryWriteRefused
from sift.slices.media_edit.models import CompressRequest
from sift.slices.media_edit.refusals import NotAllowed, NotFound, Refused
from sift.slices.media_edit.router import _refusal
from sift.slices.media_edit.service import CompressService
from sift.slices.media_edit.settings import Preset
from sift.slices.media_edit.tests.conftest import Library

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("stub_handlers")]


def test_nothing_there_for_you_is_a_404() -> None:
    assert (
        _refusal(NotFound("Sift could not find the file.")).status_code == status.HTTP_404_NOT_FOUND
    )


def test_you_may_not_is_a_403() -> None:
    assert _refusal(NotAllowed("Only an admin.")).status_code == status.HTTP_403_FORBIDDEN


def test_the_state_of_the_disk_says_no_is_a_409() -> None:
    assert _refusal(Refused("No.")).status_code == status.HTTP_409_CONFLICT
    assert (
        _refusal(LibraryWriteRefused("The folder is read-only.")).status_code
        == status.HTTP_409_CONFLICT
    )


def test_a_refusal_keeps_its_own_sentence() -> None:
    error: HTTPException = _refusal(NotFound("Sift could not find the file."))
    assert error.detail == "Sift could not find the file."


async def test_a_file_with_nowhere_to_be_is_reported_rather_than_crashed(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    await temp_db.execute("DELETE FROM asset_locations WHERE asset_id = ?", (ingested.asset.id,))

    answer = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=admin
    )

    assert answer.files[0].skip_reason is not None
    assert answer.eligible_count == 0


class RefusingService:
    async def preflight(self, *_args: Any, **_kwargs: Any) -> Any:
        raise Refused("Sift will not do that.")

    async def start(self, *_args: Any, **_kwargs: Any) -> Any:
        raise LibraryWriteRefused("That folder is read-only.")


def _anyone() -> Viewer:
    from sift.kernel.access import Role

    return Viewer(id="01HX0000000000000000000301", role=Role.ADMIN)


async def test_a_service_refusal_from_preflight_arrives_as_a_status() -> None:
    from sift.slices.media_edit.router import preflight

    with pytest.raises(HTTPException) as raised:
        await preflight(
            service=RefusingService(),  # type: ignore[arg-type]
            viewer=_anyone(),
            body=CompressRequest(asset_ids=["a"], preset=Preset.SMALL),
        )
    assert raised.value.status_code == status.HTTP_409_CONFLICT
    assert raised.value.detail == "Sift will not do that."


async def test_a_write_refusal_from_starting_arrives_as_a_status() -> None:
    from sift.slices.media_edit.router import start

    with pytest.raises(HTTPException) as raised:
        await start(
            service=RefusingService(),  # type: ignore[arg-type]
            viewer=_anyone(),
            body=CompressRequest(asset_ids=["a"], preset=Preset.SMALL),
        )
    assert raised.value.status_code == status.HTTP_409_CONFLICT
    assert raised.value.detail == "That folder is read-only."


async def test_the_table_is_not_rebuilt_on_a_database_that_already_has_it(
    temp_db: Database,
) -> None:
    from sift.slices.media_edit import schema

    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await schema.initialize(connection, schema.VERSION)

    rows = await temp_db.fetch_all("SELECT id FROM produced_files", ())
    assert rows == []


def test_a_file_concealed_by_the_vault_answers_locked_rather_than_gone() -> None:
    from fastapi import status

    from sift.kernel.reach import ConcealedByVault
    from sift.slices.media_edit.refusals import NotAllowed, NotFound
    from sift.slices.media_edit.router import _refusal

    assert _refusal(ConcealedByVault("shut")).status_code == status.HTTP_423_LOCKED
    assert _refusal(NotFound("no such file")).status_code == status.HTTP_404_NOT_FOUND
    assert _refusal(NotAllowed("not yours")).status_code == status.HTTP_403_FORBIDDEN
