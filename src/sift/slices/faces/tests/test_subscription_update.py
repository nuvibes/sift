# SPDX-License-Identifier: AGPL-3.0-or-later
"""A subscribed file taken in again: what a newer one keeps, replaces and takes out, and what a
check does and never does. The address is stood in: `fetch` answers what each test says."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import aiohttp
import pytest
from structlog.testing import capture_logs

from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.ledger import Actor
from sift.kernel.secret_store import SecretStore
from sift.slices.faces import jobs as face_jobs
from sift.slices.faces import service_subscriptions
from sift.slices.faces import settings as face_settings
from sift.slices.faces.jobs import FACE_PEOPLE_FROM_FILES, FACE_SWEEP
from sift.slices.faces.jobs_subscriptions import register_subscription_handlers
from sift.slices.faces.models import Origin
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_subscriptions import Subscriptions
from sift.slices.faces.store import Store
from sift.slices.faces.store_subscriptions import SubscriptionsStore
from sift.slices.faces.subscription_fetch import Fetched
from sift.slices.faces.tests.conftest import FakePreferences, make_person, person_vector
from sift.slices.faces.tests.test_packs import RECOGNISER, a_pack

KEY = b"k" * 32
ADDRESS = "https://faces.example/pub/set.zip?token=s3cret"


@asynccontextmanager
async def _never(url: str) -> AsyncIterator[tuple[aiohttp.ClientSession, str | None]]:
    async with aiohttp.ClientSession() as session:
        if url:
            raise AssertionError("the stand-in answers instead")
        yield session, None


async def _public(url: str, here: bool) -> None:
    return None


class Publisher:
    """What the address answers next, and how often it was asked."""

    def __init__(self) -> None:
        self.raw: bytes | None = None
        self.asked = 0

    async def fetch(self, url: str, **_: object) -> Fetched | None:
        assert url == ADDRESS
        self.asked += 1
        return None if self.raw is None else Fetched(raw=self.raw, etag='"e"', modified=None)


@pytest.fixture
def publisher(monkeypatch: pytest.MonkeyPatch) -> Publisher:
    stand_in = Publisher()
    monkeypatch.setattr(service_subscriptions, "fetch", stand_in.fetch)
    return stand_in


@pytest.fixture
async def queue(temp_db: Database, clean_handlers: None) -> JobQueue:
    return JobQueue(temp_db)


@pytest.fixture
async def subscriptions(
    service: FaceService, store: Store, temp_db: Database, queue: JobQueue
) -> Subscriptions:
    face_jobs.register_handlers(service=service)
    built = Subscriptions(
        SubscriptionsStore(temp_db),
        service,
        SecretStore(temp_db),
        opener=_never,
        vet=_public,
        queue=queue,
    )
    register_subscription_handlers(built)
    return built


async def _subscribed(subscriptions: Subscriptions) -> str:
    return await subscriptions.subscribe(name="Night Shift", address=ADDRESS, master_key=KEY)


async def _entry_of(temp_db: Database, name: str) -> dict[str, object] | None:
    row = await temp_db.fetch_one(
        "SELECT id, claimed_person_id FROM pack_entries WHERE name = ?", (name,)
    )
    return None if row is None else dict(row)


async def _queued(temp_db: Database) -> set[str]:
    return {str(row["type"]) for row in await temp_db.fetch_all("SELECT type FROM jobs", ())}


async def test_a_newer_file_replaces_the_older_one_in_place_and_does_not_pile_up(
    subscriptions: Subscriptions, publisher: Publisher, store: Store, temp_db: Database
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1", people=["Ada Lovelace", "Grace Hopper"])
    assert await subscriptions.check(subscribed, KEY) == "updated"
    kept = await _entry_of(temp_db, "Ada Lovelace")

    publisher.raw = a_pack(version="2", people=["Ada Lovelace"], faces_each=3)
    assert await subscriptions.check(subscribed, KEY) == "updated"

    assert len(await store.packs()) == 1
    assert await _entry_of(temp_db, "Grace Hopper") is None
    assert await _entry_of(temp_db, "Ada Lovelace") == kept
    assert len(await store.entry_faces(str(kept and kept["id"]))) == 3
    row = await subscriptions.one(subscribed)
    assert row is not None
    assert (row.outcome, row.people, row.fresh, row.etag) == ("updated", 1, 0, '"e"')


async def test_the_same_file_again_changes_nothing(
    subscriptions: Subscriptions, publisher: Publisher, temp_db: Database
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(subscribed, KEY)
    before = await _snapshot(temp_db)

    assert await subscriptions.check(subscribed, KEY) == "unchanged"
    assert await _snapshot(temp_db) == before


async def test_a_confirmed_match_stays_when_the_file_drops_its_person(
    subscriptions: Subscriptions,
    publisher: Publisher,
    service: FaceService,
    store: Store,
    temp_db: Database,
) -> None:
    """Only the faces the file gave go: the person, a face confirmed on her, and a face the file
    gave her that has since been matched to a file of hers, stay."""
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1", people=["Ada Lovelace", "Grace Hopper"])
    await subscriptions.check(subscribed, KEY)
    ada = await make_person(temp_db, "Ada Lovelace")
    assert await service.claim_for(ada, "Ada Lovelace") == 2
    await store.add_reference(
        ada,
        vector=person_vector(0, 5),
        quality=0.9,
        crop=b"confirmed",
        origin=Origin.CONFIRMED,
        recognizer=RECOGNISER,
        track_id="track-1",
    )
    matched = next(one for one in await store.references(ada) if one.origin == Origin.PACK)
    await temp_db.execute(
        "UPDATE face_references SET track_id = 'track-2' WHERE id = ?", (matched.id,)
    )

    publisher.raw = a_pack(version="2", people=["Grace Hopper"])
    assert await subscriptions.check(subscribed, KEY) == "updated"

    assert await temp_db.fetch_one("SELECT id FROM people WHERE id = ?", (ada,)) is not None
    left = await store.references(ada)
    assert matched.id in {reference.id for reference in left}
    assert sorted(reference.origin for reference in left) == sorted([Origin.PACK, Origin.CONFIRMED])
    assert await _entry_of(temp_db, "Ada Lovelace") is None


async def test_a_person_renamed_here_keeps_her_name_and_takes_the_newer_faces(
    subscriptions: Subscriptions,
    publisher: Publisher,
    service: FaceService,
    store: Store,
    temp_db: Database,
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(subscribed, KEY)
    ada = await make_person(temp_db, "Ada Lovelace")
    await service.claim_for(ada, "Ada Lovelace")
    await temp_db.execute("UPDATE people SET name = 'Ada Byron' WHERE id = ?", (ada,))

    publisher.raw = a_pack(version="2", faces_each=3)
    await subscriptions.check(subscribed, KEY)

    row = await temp_db.fetch_one("SELECT name FROM people WHERE id = ?", (ada,))
    assert row is not None and row["name"] == "Ada Byron"
    entry = await _entry_of(temp_db, "Ada Lovelace")
    assert entry is not None and entry["claimed_person_id"] == ada
    assert len(await store.references(ada)) == 3


async def test_a_merged_person_stays_merged(
    subscriptions: Subscriptions,
    publisher: Publisher,
    service: FaceService,
    store: Store,
    temp_db: Database,
) -> None:
    """A merge moves the file's claim to the person kept; the newer file follows it there."""
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(subscribed, KEY)
    ada = await make_person(temp_db, "Ada Lovelace")
    kept = await make_person(temp_db, "Ada Byron")
    await service.claim_for(ada, "Ada Lovelace")
    await temp_db.execute(
        "UPDATE pack_entries SET claimed_person_id = ? WHERE claimed_person_id = ?", (kept, ada)
    )
    await temp_db.execute(
        "UPDATE face_references SET person_id = ? WHERE person_id = ?", (kept, ada)
    )
    await temp_db.execute("DELETE FROM people WHERE id = ?", (ada,))

    publisher.raw = a_pack(version="2", faces_each=3)
    await subscriptions.check(subscribed, KEY)

    entry = await _entry_of(temp_db, "Ada Lovelace")
    assert entry is not None and entry["claimed_person_id"] == kept
    assert len(await store.references(kept)) == 3
    rows = await temp_db.fetch_all("SELECT id FROM people WHERE name = 'Ada Lovelace'", ())
    assert rows == []


async def test_a_face_taken_off_her_by_hand_is_not_given_back_by_the_next_file(
    subscriptions: Subscriptions,
    publisher: Publisher,
    service: FaceService,
    store: Store,
    temp_db: Database,
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(subscribed, KEY)
    ada = await make_person(temp_db, "Ada Lovelace")
    await service.claim_for(ada, "Ada Lovelace")
    first = (await store.references(ada))[0]
    await temp_db.execute("DELETE FROM face_references WHERE id = ?", (first.id,))

    publisher.raw = a_pack(version="2", faces_each=3)
    await subscriptions.check(subscribed, KEY)

    digests = {reference.crop_digest for reference in await store.references(ada)}
    assert first.crop_digest not in digests
    assert len(digests) == 2


_EVERY_ROW = {
    "face_packs": "SELECT * FROM face_packs ORDER BY id",
    "pack_entries": "SELECT * FROM pack_entries ORDER BY id",
    "pack_entry_faces": "SELECT * FROM pack_entry_faces ORDER BY id",
    "face_references": "SELECT * FROM face_references ORDER BY id",
    "people": "SELECT * FROM people ORDER BY id",
}


async def _snapshot(temp_db: Database) -> dict[str, list[tuple[object, ...]]]:
    return {
        table: [tuple(row) for row in await temp_db.fetch_all(_EVERY_ROW[table], ())]
        for table in _EVERY_ROW
    }


async def test_a_malformed_file_changes_nothing_and_the_row_says_why(
    subscriptions: Subscriptions, publisher: Publisher, temp_db: Database
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(subscribed, KEY)
    before = await _snapshot(temp_db)

    publisher.raw = b"PK\x03\x04 not a file of facial fingerprints"
    assert await subscriptions.check(subscribed, KEY) == "refused"

    assert await _snapshot(temp_db) == before
    row = await subscriptions.one(subscribed)
    assert row is not None
    assert row.outcome == "refused"
    assert row.said == "That file isn't a file of facial fingerprints."
    assert row.people == 1


async def test_with_faces_off_nothing_is_asked_or_queued(
    subscriptions: Subscriptions,
    publisher: Publisher,
    preferences: FakePreferences,
    temp_db: Database,
) -> None:
    subscribed = await _subscribed(subscriptions)
    preferences.set(face_settings.ENABLED_KEY, False)
    publisher.raw = a_pack(version="1")

    assert await subscriptions.ask_all() == 0
    assert await subscriptions.check(subscribed, KEY) is None
    assert publisher.asked == 0
    assert await _queued(temp_db) == set()
    assert [one.subscription.id for one in await subscriptions.listed()] == [subscribed]


async def test_the_daily_check_skips_a_paused_one_and_spreads_the_rest(
    subscriptions: Subscriptions, temp_db: Database
) -> None:
    first = await _subscribed(subscriptions)
    paused = await _subscribed(subscriptions)
    await subscriptions.pause(paused, paused=True)

    assert await subscriptions.ask_all() == 1
    rows = await temp_db.fetch_all("SELECT payload, run_after FROM jobs", ())
    assert len(rows) == 1
    assert first in str(rows[0]["payload"])
    assert rows[0]["run_after"] is not None


async def test_an_update_asks_what_an_import_asks_and_never_a_whole_library_pass(
    subscriptions: Subscriptions, publisher: Publisher, temp_db: Database
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(subscribed, KEY)
    publisher.raw = a_pack(version="2", people=["Ada Lovelace", "Grace Hopper"])
    await subscriptions.check(subscribed, KEY)

    queued = await _queued(temp_db)
    assert FACE_PEOPLE_FROM_FILES in queued
    assert FACE_SWEEP not in queued


async def test_the_address_is_sealed_and_in_no_log_line(
    subscriptions: Subscriptions, publisher: Publisher, temp_db: Database
) -> None:
    with capture_logs() as logs:
        subscribed = await _subscribed(subscriptions)
        publisher.raw = b"broken"
        await subscriptions.check(subscribed, KEY)
        publisher.raw = a_pack(version="1")
        await subscriptions.check(subscribed, KEY)

    assert logs
    assert all("faces.example" not in str(line) and "s3cret" not in str(line) for line in logs)
    stored = await temp_db.fetch_all("SELECT * FROM face_subscriptions", ())
    assert "s3cret" not in str([tuple(row) for row in stored])
    row = await subscriptions.one(subscribed)
    assert row is not None and row.host == "faces.example"


async def test_delete_face_data_takes_the_subscriptions_and_their_addresses(
    subscriptions: Subscriptions, publisher: Publisher, service: FaceService, temp_db: Database
) -> None:
    """Left in place, the next check would bring the deleted people back."""
    kept = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(kept, KEY)
    service.forgets_too(subscriptions.forget_all)

    await service.forget_everything(actor=Actor.user("admin"))

    assert await temp_db.fetch_all("SELECT id FROM face_subscriptions", ()) == []
    assert await temp_db.fetch_all("SELECT id FROM secrets", ()) == []
    assert await subscriptions.ask_all() == 0


async def test_unsubscribing_keeps_what_it_brought_unless_told_and_forgets_the_address(
    subscriptions: Subscriptions, publisher: Publisher, store: Store, temp_db: Database
) -> None:
    kept = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(kept, KEY)

    assert await subscriptions.unsubscribe(kept, keep=True, by="admin") is not None
    assert len(await store.packs()) == 1
    assert await temp_db.fetch_all("SELECT id FROM secrets", ()) == []

    taken = await _subscribed(subscriptions)
    publisher.raw = a_pack(name="Other set", version="1", people=["Grace Hopper"])
    await subscriptions.check(taken, KEY)
    removed = await subscriptions.unsubscribe(taken, keep=False, by="admin")
    assert removed is not None and removed.waiting == 1
    assert [str(row["name"]) for row in await store.packs()] == ["Sample set"]
    assert await subscriptions.unsubscribe(taken, keep=False, by="admin") is None
