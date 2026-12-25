# SPDX-License-Identifier: AGPL-3.0-or-later
"""A subscribed file taken in again: what a newer one keeps, replaces and takes out, and what a
check does and never does. The address is stood in: `fetch` answers what each test says."""

from __future__ import annotations

import zipfile
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from io import BytesIO

import aiohttp
import pytest
from structlog.testing import capture_logs

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    SystemCapabilities,
    WaitingForPassword,
    registered_handlers,
)
from sift.kernel.ledger import Actor
from sift.kernel.secret_store import SecretStore
from sift.kernel.workbench import DOER, Recorded
from sift.slices.faces import jobs as face_jobs
from sift.slices.faces import packs, service_subscriptions
from sift.slices.faces import settings as face_settings
from sift.slices.faces.jobs import FACE_PEOPLE_FROM_FILES, FACE_SWEEP
from sift.slices.faces.jobs_subscriptions import (
    FACE_SUBSCRIPTIONS,
    SEALED,
    register_subscription_handlers,
)
from sift.slices.faces.models import Origin
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_pack_update import PACK_UPDATED_QUEUE, UpdatedPackRecords
from sift.slices.faces.service_subscriptions import (
    ADDRESS_MOST,
    FACE_SUBSCRIPTION_CHECK,
    NAME_MOST,
    NEEDS_A_NAME,
    TOO_LONG,
    SubscriptionRefused,
    Subscriptions,
    Unsubscribed,
)
from sift.slices.faces.store import Store
from sift.slices.faces.store_subscriptions import SubscriptionsStore
from sift.slices.faces.subscription_fetch import UNREACHED, Fetched, Refused
from sift.slices.faces.tests.conftest import FakePreferences, make_person, person_vector
from sift.slices.faces.tests.test_packs import RECOGNISER, a_pack
from sift.slices.workbench.store import Store as WorkbenchStore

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


async def test_a_name_or_an_address_past_its_limit_is_refused_and_nothing_is_kept(
    subscriptions: Subscriptions, temp_db: Database
) -> None:
    long_address = "https://faces.example/" + "a" * ADDRESS_MOST
    for name, address, said in (
        ("   ", ADDRESS, NEEDS_A_NAME),
        ("n" * (NAME_MOST + 1), ADDRESS, NEEDS_A_NAME),
        ("Night Shift", long_address, TOO_LONG),
    ):
        with pytest.raises(SubscriptionRefused) as refused:
            await subscriptions.subscribe(name=name, address=address, master_key=KEY)
        assert str(refused.value) == said
    assert await subscriptions.listed() == []
    assert await temp_db.fetch_all("SELECT id FROM secrets", ()) == []


async def test_a_file_removed_by_hand_during_an_unsubscribe_takes_nothing_twice(
    subscriptions: Subscriptions,
    publisher: Publisher,
    service: FaceService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")
    await subscriptions.check(subscribed, KEY)
    (brought,) = await service.installed_packs()

    async def forget(secret_id: str) -> None:
        assert await service.remove_pack(brought.id, by="another admin") is not None

    monkeypatch.setattr(subscriptions._secrets, "forget", forget)

    assert await subscriptions.unsubscribe(subscribed, keep=False, by="admin") == Unsubscribed()


async def test_forgetting_all_counts_only_the_ones_it_forgot_itself(
    subscriptions: Subscriptions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One is removed by its own press while the others go."""
    older = await _subscribed(subscriptions)
    await _subscribed(subscriptions)
    real = subscriptions._secrets.forget

    async def forget(secret_id: str) -> None:
        await real(secret_id)
        monkeypatch.setattr(subscriptions._secrets, "forget", real)
        assert await subscriptions.unsubscribe(older, keep=True, by="admin") is not None

    monkeypatch.setattr(subscriptions._secrets, "forget", forget)

    assert await subscriptions.forget_all() == 1
    assert await subscriptions.listed() == []


async def test_a_check_of_one_gone_or_paused_since_it_was_queued_asks_nothing(
    subscriptions: Subscriptions, publisher: Publisher
) -> None:
    subscribed = await _subscribed(subscriptions)
    await subscriptions.pause(subscribed, paused=True)

    assert await subscriptions.check("no-such-one", KEY) is None
    assert await subscriptions.check(subscribed, KEY, scheduled=True) is None
    assert publisher.asked == 0
    # A press asks a paused one all the same.
    assert await subscriptions.check(subscribed, KEY) == "unchanged"
    assert publisher.asked == 1


async def test_an_address_the_key_does_not_open_is_said_and_never_asked(
    subscriptions: Subscriptions, publisher: Publisher
) -> None:
    subscribed = await _subscribed(subscriptions)

    assert await subscriptions.check(subscribed, b"x" * 32) == "refused"

    assert publisher.asked == 0
    row = await subscriptions.one(subscribed)
    assert row is not None
    assert row.said == (
        "Sift couldn't open the saved address. Remove this subscription and add it again."
    )


async def test_what_refused_the_address_is_what_the_row_says(
    subscriptions: Subscriptions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refusing(url: str, **_: object) -> Fetched | None:
        raise Refused(UNREACHED, reason="unreached")

    monkeypatch.setattr(service_subscriptions, "fetch", refusing)
    subscribed = await _subscribed(subscriptions)

    with capture_logs() as logs:
        assert await subscriptions.check(subscribed, KEY) == "refused"

    row = await subscriptions.one(subscribed)
    assert row is not None and (row.outcome, row.said) == ("refused", UNREACHED)
    assert [one["reason"] for one in logs if one["event"] == "faces.subscription.checked"] == [
        "unreached"
    ]


async def test_an_address_with_nothing_newer_is_unchanged_and_clears_the_last_refusal(
    subscriptions: Subscriptions, publisher: Publisher
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = b"broken"
    await subscriptions.check(subscribed, KEY)

    publisher.raw = None
    assert await subscriptions.check(subscribed, KEY) == "unchanged"

    row = await subscriptions.one(subscribed)
    assert row is not None and (row.outcome, row.said) == ("unchanged", None)


async def test_faces_turned_off_while_the_file_was_read_takes_nothing_in(
    subscriptions: Subscriptions,
    publisher: Publisher,
    preferences: FakePreferences,
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1")

    async def fetch(url: str, **asked: object) -> Fetched | None:
        preferences.set(face_settings.ENABLED_KEY, False)
        return await publisher.fetch(url, **asked)

    monkeypatch.setattr(service_subscriptions, "fetch", fetch)

    assert await subscriptions.check(subscribed, KEY) is None

    assert publisher.asked == 1
    assert await store.packs() == []
    row = await subscriptions.one(subscribed)
    assert row is not None and (row.outcome, row.checked_at) == (None, None)


async def test_a_file_with_its_numbers_missing_is_refused_as_not_one(
    subscriptions: Subscriptions, publisher: Publisher, store: Store
) -> None:
    """The manifest reads and the numbers it lists are not in the file."""
    subscribed = await _subscribed(subscriptions)
    whole = BytesIO()
    with zipfile.ZipFile(BytesIO(a_pack())) as held, zipfile.ZipFile(whole, "w") as cut:
        cut.writestr(packs.MANIFEST, held.read(packs.MANIFEST))
    publisher.raw = whole.getvalue()

    assert await subscriptions.check(subscribed, KEY) == "refused"

    row = await subscriptions.one(subscribed)
    assert row is not None and row.said == packs.NOT_ONE
    assert await store.packs() == []


async def test_people_a_newer_file_drops_go_whether_or_not_it_held_faces_for_them(
    subscriptions: Subscriptions, publisher: Publisher, temp_db: Database
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1", people=["Ada Lovelace", "Grace Hopper"], faces_each=0)
    assert await subscriptions.check(subscribed, KEY) == "updated"

    publisher.raw = a_pack(version="2", people=["Halla Nordquist"])
    assert await subscriptions.check(subscribed, KEY) == "updated"

    names = await temp_db.fetch_all("SELECT name FROM pack_entries", ())
    assert [str(row["name"]) for row in names] == ["Halla Nordquist"]


async def test_a_file_of_numbers_alone_leaves_no_picture_to_delete(
    subscriptions: Subscriptions,
    publisher: Publisher,
    service: FaceService,
    store: Store,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1", include_pictures=False)
    await subscriptions.check(subscribed, KEY)
    ada = await make_person(temp_db, "Ada Lovelace")
    assert await service.claim_for(ada, "Ada Lovelace") == 2
    deleted: list[str] = []

    async def remove(crops: Sequence[str]) -> None:
        deleted.extend(crops)

    monkeypatch.setattr(store, "remove_entry_pictures", remove)

    publisher.raw = a_pack(version="2", people=["Grace Hopper"], include_pictures=False)
    assert await subscriptions.check(subscribed, KEY) == "updated"

    assert await store.references(ada) == []
    assert deleted == []


def _recorded(payload: str, title: str = "") -> Recorded:
    return Recorded(
        id="01R", queue=PACK_UPDATED_QUEUE, payload=payload, title=title, detail="", decided_at=0
    )


async def test_each_file_taken_in_is_a_history_line_that_says_what_came_and_what_went(
    subscriptions: Subscriptions, publisher: Publisher, service: FaceService, temp_db: Database
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    subscribed = await _subscribed(subscriptions)
    publisher.raw = a_pack(version="1", people=["Ada Lovelace", "Grace Hopper"])
    await subscriptions.check(subscribed, KEY)
    publisher.raw = a_pack(version="2", people=["Ada Lovelace"])
    await subscriptions.check(subscribed, KEY)
    # The same file again is no line.
    await subscriptions.check(subscribed, KEY)

    lines = await temp_db.fetch_all(
        "SELECT title, payload, user_id FROM workbench_decisions WHERE queue = ? ORDER BY id",
        (PACK_UPDATED_QUEUE,),
    )
    title = "Imported the facial fingerprints file from Night Shift"
    assert [(line["title"], line["user_id"]) for line in lines] == [(title, None)] * 2
    said = [UpdatedPackRecords().worded(_recorded(str(line["payload"]))) for line in lines]
    assert [one and one.said for one in said] == [
        (DOER, " imported the facial fingerprints file from Night Shift")
    ] * 2
    assert [one and one.more for one in said] == [
        ("The file has 2 people, and 2 are new.",),
        (
            "The file has 1 person, and 0 are new.",
            "The file no longer has 1 person, so Sift removed the faces that came with the file.",
        ),
    ]


async def test_a_file_taken_in_draws_no_picture_and_has_no_undo_of_its_own() -> None:
    records = UpdatedPackRecords()
    payload = '{"from": "Night Shift", "people": 3, "fresh": 1, "dropped": 0}'

    assert records.reversible is False
    assert await records.pictures_of(None, payload) == ()
    assert await records.reverse(None, "01R", payload) is False
    worded = records.worded(_recorded(payload))
    assert worded is not None and worded.more == ("The file has 3 people, and 1 is new.",)
    for unread in (
        "{not json",
        '{"from": "Night Shift", "people": 3}',
        '{"people": 3, "fresh": 1}',
    ):
        assert records.worded(_recorded(unread)) is None


class _Unlocked:
    """The system's key, or None while it waits for a password."""

    def __init__(self, key: bytes | None) -> None:
        self._key = key

    async def master_key(self) -> bytes | None:
        return self._key


async def test_the_daily_run_queues_the_checks_and_each_asks_once_the_key_is_there(
    subscriptions: Subscriptions,
    publisher: Publisher,
    queue: JobQueue,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
) -> None:
    subscribed = await _subscribed(subscriptions)

    async def run(key: bytes | None) -> JobContext:
        job = await queue.claim("a-worker")
        assert job is not None
        context = JobContext(
            job=job,
            worker_id="a-worker",
            queue=queue,
            capabilities=SystemCapabilities(
                content=content_store, library=library_store, secrets=_Unlocked(key)
            ),
        )
        await registered_handlers()[job.type](context)
        done = await temp_db.fetch_one("SELECT progress FROM jobs WHERE id = ?", (job.id,))
        assert done is not None and done["progress"] == 1.0
        return context

    await queue.enqueue(FACE_SUBSCRIPTIONS, {})
    assert (await run(KEY)).job.type == FACE_SUBSCRIPTIONS
    assert publisher.asked == 0
    assert FACE_SUBSCRIPTION_CHECK in await _queued(temp_db)
    await temp_db.execute("UPDATE jobs SET run_after = NULL", ())

    with pytest.raises(WaitingForPassword) as waiting:
        await run(None)
    assert str(waiting.value).endswith(f"{SEALED}.")
    assert publisher.asked == 0

    # Paused since it was queued: a daily check keeps to that, and a press does not.
    await subscriptions.pause(subscribed, paused=True)
    await temp_db.execute(
        "UPDATE jobs SET state = 'queued', claimed_by = NULL WHERE type = ?",
        (FACE_SUBSCRIPTION_CHECK,),
    )
    await run(KEY)
    assert publisher.asked == 0
    await temp_db.execute("DELETE FROM jobs", ())
    await subscriptions.ask_now(subscribed, by="admin")
    await run(KEY)
    assert publisher.asked == 1
