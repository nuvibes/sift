# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.library_write import LibraryWriteRefused
from sift.kernel.reach import VAULT_LOCKED
from sift.kernel.refused import Answered
from sift.slices.media_edit.models import CompressRequest
from sift.slices.media_edit.refusals import NotAllowed, NotFound, Refused, VaultLocked
from sift.slices.media_edit.router import _refused_in_words
from sift.slices.media_edit.service import CompressService
from sift.slices.media_edit.settings import Preset
from sift.slices.media_edit.tests.conftest import Library
from sift.slices.organize import service as organize

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("stub_handlers")]


def answer(raised: Exception) -> tuple[int, str]:
    with pytest.raises(Answered) as caught, _refused_in_words():
        raise raised
    return caught.value.status, caught.value.told()


@pytest.mark.parametrize(
    ("raised", "status"),
    [
        (NotFound("Said."), 404),
        (NotAllowed("Said."), 403),
        (Refused("Said."), 409),
        (LibraryWriteRefused("Said."), 409),
        (organize.NotFound("Said."), 409),
    ],
)
def test_a_refusal_has_its_status_and_keeps_its_own_sentence(
    raised: Exception, status: int
) -> None:
    assert answer(raised) == (status, "Said.")


@pytest.mark.parametrize("raised", [VaultLocked("shut"), organize.VaultLocked("shut")])
def test_a_file_concealed_by_the_vault_answers_locked_rather_than_gone(raised: Exception) -> None:
    assert answer(raised) == (423, VAULT_LOCKED)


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

    with pytest.raises(Refused) as raised:
        await preflight(
            service=RefusingService(),  # type: ignore[arg-type]
            viewer=_anyone(),
            body=CompressRequest(asset_ids=["a"], preset=Preset.SMALL),
        )
    assert raised.value.status == 409
    assert raised.value.told() == "Sift will not do that."


async def test_a_write_refusal_from_starting_arrives_as_a_status() -> None:
    from sift.slices.media_edit.router import start

    with pytest.raises(Refused) as raised:
        await start(
            service=RefusingService(),  # type: ignore[arg-type]
            viewer=_anyone(),
            body=CompressRequest(asset_ids=["a"], preset=Preset.SMALL),
        )
    assert raised.value.status == 409
    assert raised.value.told() == "That folder is read-only."


async def test_the_table_is_not_rebuilt_on_a_database_that_already_has_it(
    temp_db: Database,
) -> None:
    from sift.slices.media_edit import schema

    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await schema.initialize(connection, schema.VERSION)

    rows = await temp_db.fetch_all("SELECT id FROM produced_files", ())
    assert rows == []
