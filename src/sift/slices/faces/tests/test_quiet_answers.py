# SPDX-License-Identifier: AGPL-3.0-or-later
"""The quiet answers: what a read says while recognition is off, about something that is not
there, or when it is asked about nothing at all. Each is an answer a screen draws, so each is
asserted as the value it is, never only reached."""

from __future__ import annotations

import asyncio

import pytest
from structlog.testing import capture_logs

from sift.kernel.access import Role
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces import service_may_be
from sift.slices.faces import settings as face_settings
from sift.slices.faces.service import FaceService, Recognition
from sift.slices.faces.service_base import FacesDisabled
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import FakePreferences, make_person
from sift.slices.faces.tests.test_packs import a_pack
from sift.testing.fixtures import create_user
from sift.testing.logs import uncached_log

pytestmark = pytest.mark.integration


# --- the seam the swap asks ----------------------------------------------------------------------


async def test_the_packs_holding_somebody_s_faces_are_none_while_recognition_is_off() -> None:
    """The swap's page asks on every visit; an install with the feature off answers none."""

    class Off:
        async def held_packs(self, person_id: str, name: str) -> list[str]:
            raise FacesDisabled()

    class On:
        async def held_packs(self, person_id: str, name: str) -> list[str]:
            return ["swap one device"]

    assert await Recognition(Off()).held_packs("p1", "Ada") == []  # type: ignore[arg-type]
    assert await Recognition(On()).held_packs("p1", "Ada") == ["swap one device"]  # type: ignore[arg-type]


async def test_the_packs_holding_somebody_s_faces_are_those_with_one_she_lacks(
    service: FaceService, temp_db: Database
) -> None:
    """A pack whose every face she already has as a reference holds nothing for her, so it is
    not named; a pack with one she lacks is, by its own name."""
    known = await make_person(temp_db, "Bryn Calloway")
    assert await service.held_packs(known, "Bryn Calloway") == []

    await service.take_from_swap(
        a_pack(name="Theirs", people=["Bryn Calloway"], faces_each=2), suggest_only=False
    )
    await service.take_from_swap(
        a_pack(name="swap first device", people=["Bryn Calloway"], faces_each=2),
        suggest_only=True,
    )
    assert await service.held_packs(known, "Bryn Calloway") == [], "every face is already hers"

    await service.take_from_swap(
        a_pack(name="swap second device", people=["Bryn Calloway"], faces_each=3),
        suggest_only=True,
    )

    assert await service.held_packs(known, "Bryn Calloway") == ["swap second device"]


async def test_the_packs_holding_somebody_s_faces_are_refused_by_the_service_while_off(
    service: FaceService, preferences: FakePreferences, temp_db: Database
) -> None:
    known = await make_person(temp_db, "Bryn Calloway")
    preferences.set(face_settings.ENABLED_KEY, False)

    with pytest.raises(FacesDisabled):
        await service.held_packs(known, "Bryn Calloway")


# --- off -----------------------------------------------------------------------------------------


async def test_with_recognition_off_the_backlog_and_the_disagreements_are_empty(
    service: FaceService, preferences: FakePreferences, temp_db: Database
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    person = await make_person(temp_db, "Ada Lovelace")
    preferences.set(face_settings.ENABLED_KEY, False)

    assert await service.backlog() == (0, 0)
    assert await service.disagreeing_people(admin) == []
    assert await service.disagreements_of(admin, person, limit=10, offset=0) == ([], 0)
    # Read by the Needs your input position only after its own check; off, it tells nothing too.
    assert await service._disagreeing_shown(admin) == ([], {})


# --- not there -----------------------------------------------------------------------------------


async def test_a_face_that_is_not_there_is_neither_seen_nor_cut(
    service: FaceService, temp_db: Database
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    missing = new_id()

    assert await service.see_face(admin, missing) is None
    assert await service.crop_file(missing) is None


async def test_a_file_that_is_not_there_owes_no_look_and_one_never_looked_at_does(
    service: FaceService, clip: Ingested
) -> None:
    """Absent is settled, like a file that cannot hold a face; a video nobody has looked at yet
    is the one answer that says a look is owed."""
    assert await service.looked_at(new_id()) is True
    assert await service.looked_at(clip.asset.id) is False


# --- asked about nothing -------------------------------------------------------------------------


async def test_asked_about_no_groups_or_no_people_the_kept_reads_answer_nothing(
    store: Store,
) -> None:
    assert await store.unnamed_files_of_piles([]) == {}
    assert await store.proposed_of([], each=5) == {}


# --- a working-out behind the reads --------------------------------------------------------------


async def test_a_working_out_that_failed_is_logged_and_one_that_was_cancelled_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uncached_log(monkeypatch, service_may_be)
    loop = asyncio.get_running_loop()
    failed: asyncio.Future[bool] = loop.create_future()
    failed.set_exception(RuntimeError("the database was locked"))
    cancelled: asyncio.Future[bool] = loop.create_future()
    cancelled.cancel()
    landed: asyncio.Future[bool] = loop.create_future()
    landed.set_result(True)

    with capture_logs() as logs:
        for done in (failed, cancelled, landed):
            service_may_be._logged(done)

    [said] = [one for one in logs if one["event"] == "faces.near_refresh_failed"]
    assert "the database was locked" in said["error"]
