# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from sift.kernel.access.sites import site_address
from sift.kernel.db import Database
from sift.kernel.jobs import Workspaces, register_handler
from sift.kernel.jobs.tuning import PRESSED_FILE_PRIORITY, WAITED_ON_PRIORITY
from sift.kernel.sql_splice import splice
from sift.slices.download.service import (
    DownloadService,
    DownloadView,
    PasteChoices,
    _creator_scope_of,
    _shown_url,
    site_home_of,
    site_name_of,
)
from sift.slices.download.service_ledger import MOST_LEFT_OUT_KEPT
from sift.slices.download.sources import url_hash
from sift.slices.download.sources.resolved import LeftOut

_URL = "https://www.tiktok.com/@creator/video/1"


async def _view(service: DownloadService, download_id: str) -> DownloadView:
    view = await service.get(download_id)
    assert view is not None
    return view


async def _secret_id(service: DownloadService, site: str) -> str:
    secret = await service.connection_for_site(site)
    assert secret is not None and secret.secret_id is not None
    return secret.secret_id


@pytest.fixture
def registered_download() -> Iterator[None]:

    async def noop(_ctx: object) -> None:
        return None

    register_handler("download", noop, name="Test job")
    yield


async def _insert_download(
    db: Database,
    download_id: str,
    *,
    state: str,
    url: str = _URL,
    asset_id: str | None = None,
) -> None:
    await db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, 0)",
        (download_id, url, url_hash(url), state, asset_id),
    )


async def _insert_asset(db: Database, asset_id: str) -> None:
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
        (asset_id, f"hash-{asset_id}"),
    )


async def _insert_job(db: Database, download_id: str, *, state: str) -> None:
    await db.execute(
        "INSERT INTO jobs (id, type, state, payload, created_at, updated_at) "
        "VALUES (?, 'download', ?, ?, 0, 0)",
        (f"job-{download_id}", state, json.dumps({"download_id": download_id})),
    )
    await db.execute(
        "UPDATE downloads SET job_id = ? WHERE id = ?", (f"job-{download_id}", download_id)
    )


async def _named_job(db: Database, download_id: str) -> str | None:
    row = await db.fetch_one("SELECT job_id FROM downloads WHERE id = ?", (download_id,))
    assert row is not None
    return None if row["job_id"] is None else str(row["job_id"])


async def test_submit_records_a_row_and_queues_a_job(
    download_service: DownloadService, temp_db: Database, registered_download: None
) -> None:
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)

    job = await download_service.job_input(download_id)
    assert job is not None
    assert job.url == _URL
    assert job.dest_folder_id is None

    queued = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM jobs WHERE type = 'download'")
    assert queued is not None
    assert queued["n"] == 1
    the_job = await temp_db.fetch_one("SELECT id FROM jobs WHERE type = 'download'")
    assert the_job is not None
    assert await _named_job(temp_db, download_id) == str(the_job["id"])


async def test_what_a_paste_chose_for_itself_is_on_the_row_and_outlives_a_retry(
    download_service: DownloadService, temp_db: Database, registered_download: None
) -> None:
    chosen = await download_service.submit_url(url=_URL, choices=PasteChoices(remember=False))
    await temp_db.execute("UPDATE downloads SET state = 'failed' WHERE id = ?", (chosen,))
    assert await download_service.retry(chosen) is True

    job = await download_service.job_input(chosen)
    assert job is not None
    assert job.choices == PasteChoices(remember=False)

    kept = await download_service.submit_url(
        url="https://www.tiktok.com/@a/video/3", choices=PasteChoices(remember=True)
    )
    kept_job = await download_service.job_input(kept)
    assert kept_job is not None
    assert kept_job.choices == PasteChoices(remember=True)

    plain = await download_service.submit_url(url="https://www.tiktok.com/@a/video/2")
    plain_job = await download_service.job_input(plain)
    assert plain_job is not None
    assert plain_job.choices == PasteChoices(remember=None)


async def test_a_row_run_again_names_its_newest_job(
    download_service: DownloadService, temp_db: Database, registered_download: None
) -> None:
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)
    first = await _named_job(temp_db, download_id)
    assert first is not None
    await temp_db.execute("UPDATE downloads SET state = 'failed' WHERE id = ?", (download_id,))

    assert await download_service.retry(download_id) is True
    second = await _named_job(temp_db, download_id)
    assert second is not None and second != first

    await temp_db.execute("UPDATE downloads SET state = 'skipped' WHERE id = ?", (download_id,))
    assert await download_service.fetch_anyway(download_id) is True
    third = await _named_job(temp_db, download_id)
    assert third is not None and third not in {first, second}


async def test_job_input_is_none_for_a_row_that_is_gone(
    download_service: DownloadService,
) -> None:
    assert await download_service.job_input("nope") is None


async def test_the_ledger_recognizes_a_finished_url(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_asset(temp_db, "a1")
    await _insert_download(temp_db, "d1", state="done", asset_id="a1")
    assert await download_service.is_already_done(url_hash(_URL)) is True
    assert await download_service.is_already_done(url_hash("https://other.example/x")) is False


async def test_a_duplicate_url_also_counts_as_finished(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_asset(temp_db, "a1")
    await _insert_download(temp_db, "d1", state="duplicate", asset_id="a1")
    assert await download_service.is_already_done(url_hash(_URL)) is True


async def test_a_finished_url_whose_file_was_deleted_can_be_fetched_again(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_asset(temp_db, "a1")
    await _insert_download(temp_db, "d1", state="done", asset_id="a1")
    assert await download_service.is_already_done(url_hash(_URL)) is True

    await temp_db.execute("DELETE FROM assets WHERE id = ?", ("a1",))

    assert await download_service.is_already_done(url_hash(_URL)) is False


async def test_state_transitions(download_service: DownloadService, temp_db: Database) -> None:
    await _insert_download(temp_db, "d1", state="queued")

    await download_service.mark_running("d1")
    assert (await _view(download_service, "d1")).status == "running"

    await download_service.mark_failed("d1", error="a plain message")
    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert view.error == "a plain message"

    await _insert_download(temp_db, "d2", state="queued")
    await download_service.mark_skipped("d2")
    assert (await _view(download_service, "d2")).status == "skipped"


async def test_a_blocked_job_shows_the_download_as_waiting(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "d1", state="running")
    await _insert_job(temp_db, "d1", state="blocked")

    view = await _view(download_service, "d1")
    assert view.status == "blocked"

    page = await download_service.list_downloads(limit=10)
    assert page.downloads[0].status == "blocked"


async def test_an_exhausted_job_shows_the_download_as_failed(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "d1", state="running")
    await _insert_job(temp_db, "d1", state="failed")
    assert (await _view(download_service, "d1")).status == "failed"


async def test_list_is_newest_first_and_counts_the_whole_ledger(
    download_service: DownloadService, temp_db: Database
) -> None:
    for index in range(3):
        await temp_db.execute(
            "INSERT INTO downloads (id, url, url_hash, state, created_at) VALUES (?, ?, ?, 'done', ?)",
            (f"d{index}", f"https://x.example/{index}", f"h{index}", index),
        )
    page = await download_service.list_downloads(limit=2)
    assert page.total == 3
    assert [view.id for view in page.downloads] == ["d2", "d1"]


async def test_a_download_with_two_jobs_is_still_one_row(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "d1", state="running")
    await temp_db.execute(
        "INSERT INTO jobs (id, type, state, payload, created_at, updated_at) "
        "VALUES ('job-old', 'download', 'failed', ?, 1, 1)",
        (json.dumps({"download_id": "d1"}),),
    )
    await temp_db.execute(
        "INSERT INTO jobs (id, type, state, payload, created_at, updated_at) "
        "VALUES ('job-new', 'download', 'running', ?, 2, 2)",
        (json.dumps({"download_id": "d1"}),),
    )
    await temp_db.execute("UPDATE downloads SET job_id = 'job-new' WHERE id = 'd1'")

    page = await download_service.list_downloads(limit=10)

    assert [view.id for view in page.downloads] == ["d1"]
    assert page.total == 1
    assert page.downloads[0].status == "running"
    assert (await _view(download_service, "d1")).status == "running"


async def test_get_is_none_for_a_missing_download(download_service: DownloadService) -> None:
    assert await download_service.get("nope") is None


async def test_an_empty_ledger_lists_nothing(download_service: DownloadService) -> None:
    page = await download_service.list_downloads(limit=10)
    assert page.downloads == []
    assert page.total == 0


async def test_saving_a_login_seals_the_cookie_and_lists_the_connection(
    download_service: DownloadService, master_key: bytes, admin_id: str
) -> None:
    await download_service.save_connection(
        site="TikTok", cookie="c=1", master_key=master_key, by=admin_id
    )

    connections = await download_service.list_connections()
    assert len(connections) == 1
    assert connections[0].site == "TikTok"

    secret = await download_service.connection_for_site("TikTok")
    assert secret is not None and secret.secret_id is not None
    assert await download_service.open_cookie(secret.secret_id, master_key) == "c=1"


async def test_replacing_a_login_forgets_the_old_cookie(
    download_service: DownloadService, master_key: bytes, admin_id: str
) -> None:
    first_id = await download_service.save_connection(
        site="TikTok", cookie="old", master_key=master_key, by=admin_id
    )
    old_secret = await _secret_id(download_service, "TikTok")

    second_id = await download_service.save_connection(
        site="TikTok", cookie="new", master_key=master_key, by=admin_id
    )
    assert second_id == first_id

    new_secret = await _secret_id(download_service, "TikTok")
    assert new_secret != old_secret
    assert await download_service.open_cookie(old_secret, master_key) is None
    assert await download_service.open_cookie(new_secret, master_key) == "new"


async def test_deleting_a_login_removes_it(
    download_service: DownloadService, master_key: bytes, admin_id: str
) -> None:
    connection_id = await download_service.save_connection(
        site="TikTok", cookie="c", master_key=master_key, by=admin_id
    )
    assert await download_service.delete_connection(connection_id, by=admin_id) is True
    assert await download_service.list_connections() == []
    assert await download_service.delete_connection(connection_id, by=admin_id) is False


async def test_no_connection_for_an_unknown_site(download_service: DownloadService) -> None:
    assert await download_service.connection_for_site("Nowhere") is None


@dataclass(frozen=True, slots=True)
class _Event:
    verb: str
    actor: tuple[str, str | None]
    payload: str
    about: tuple[tuple[str, str | None], ...]


async def _events(db: Database) -> list[_Event]:
    rows = await db.fetch_all(
        "SELECT id, verb, actor_kind, actor_id, payload FROM workbench_decisions ORDER BY id", ()
    )
    events = []
    for row in rows:
        about = await db.fetch_all(
            "SELECT kind, subject_id, name FROM workbench_decision_subjects WHERE decision_id = ?",
            (row["id"],),
        )
        events.append(
            _Event(
                verb=str(row["verb"]),
                actor=(str(row["actor_kind"]), row["actor_id"]),
                payload=str(row["payload"]),
                about=tuple((str(one["kind"]), one["name"]) for one in about),
            )
        )
    return events


async def test_saving_cookies_is_on_the_record_against_the_site(
    download_service: DownloadService, temp_db: Database, master_key: bytes, admin_id: str
) -> None:
    await download_service.save_connection(
        site="TikTok", cookie="c=1", master_key=master_key, by=admin_id
    )

    events = await _events(temp_db)
    assert [one.verb for one in events] == ["cookies_saved"]
    assert events[0].actor == ("user", admin_id)
    assert events[0].about == (("site", "TikTok"),)


async def test_replacing_cookies_says_it_replaced_them(
    download_service: DownloadService, temp_db: Database, master_key: bytes, admin_id: str
) -> None:
    await download_service.save_connection(
        site="TikTok", cookie="old", master_key=master_key, by=admin_id
    )
    await download_service.save_connection(
        site="TikTok", cookie="new", master_key=master_key, by=admin_id
    )

    events = await _events(temp_db)
    assert [one.verb for one in events] == ["cookies_saved", "cookies_replaced"]


async def test_forgetting_cookies_outlives_the_row_it_deleted(
    download_service: DownloadService, temp_db: Database, master_key: bytes, admin_id: str
) -> None:
    connection_id = await download_service.save_connection(
        site="TikTok", cookie="c", master_key=master_key, by=admin_id
    )

    assert await download_service.delete_connection(connection_id, by=admin_id) is True

    events = await _events(temp_db)
    assert events[-1].verb == "cookies_forgotten"
    assert events[-1].about == (("site", "TikTok"),)
    assert await download_service.list_connections() == []


async def test_a_forget_that_finds_no_row_records_nothing(
    download_service: DownloadService, temp_db: Database, admin_id: str
) -> None:
    assert await download_service.delete_connection("no-such-connection", by=admin_id) is False
    assert await _events(temp_db) == []


async def test_a_site_the_cookies_form_makes_names_who_saved_them(
    download_service: DownloadService, temp_db: Database, master_key: bytes, admin_id: str
) -> None:
    await download_service.save_connection(
        site="Northlight Group", cookie="c=1", master_key=master_key, by=admin_id
    )
    row = await temp_db.fetch_one(
        "SELECT created_by_kind, created_by_user_id FROM sites WHERE name = ?",
        ("Northlight Group",),
    )
    assert row is not None
    assert (row["created_by_kind"], row["created_by_user_id"]) == ("user", admin_id)


async def test_a_site_the_cookies_list_makes_wears_the_catalogs_spelling(
    download_service: DownloadService, temp_db: Database, master_key: bytes, admin_id: str
) -> None:
    await download_service.save_connection(
        site="saint", cookie="c=1", master_key=master_key, by=admin_id
    )
    names = [str(row["name"]) for row in await temp_db.fetch_all("SELECT name FROM sites", ())]
    assert names == ["Saint"]
    events = await _events(temp_db)
    assert events[-1].about == (("site", "Saint"),)


async def _connection_without_secret(db: Database, connection_id: str, site: str) -> None:
    from sift.kernel.access import MADE_BY_A_PERSON, ensure_site

    site_id = await ensure_site(db, site, made=MADE_BY_A_PERSON)
    await db.execute(
        "INSERT INTO site_connections (id, site_id, secret_id, status, updated_at) "
        "VALUES (?, ?, NULL, 'saved', 0)",
        (connection_id, site_id),
    )


async def test_replacing_a_connection_that_had_no_secret(
    download_service: DownloadService, temp_db: Database, master_key: bytes, admin_id: str
) -> None:
    await _connection_without_secret(temp_db, "sc1", "TikTok")
    assert (
        await download_service.save_connection(
            site="TikTok", cookie="c", master_key=master_key, by=admin_id
        )
        == "sc1"
    )


async def test_deleting_a_connection_that_had_no_secret(
    download_service: DownloadService, temp_db: Database, admin_id: str
) -> None:
    await _connection_without_secret(temp_db, "sc2", "X")
    assert await download_service.delete_connection("sc2", by=admin_id) is True


async def test_the_schema_is_a_noop_once_it_is_current(temp_db: Database) -> None:
    from sift.slices.download.schema import DOWNLOAD_VERSION, initialize_download

    async with temp_db.write() as connection:
        await initialize_download(connection, DOWNLOAD_VERSION)


async def test_cancel_stops_a_queued_download_and_its_job(
    download_service: DownloadService,
    temp_db: Database,
    registered_download: None,
    admin_id: str,
) -> None:
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)

    assert await download_service.cancel(download_id, by=admin_id) is True
    assert (await _view(download_service, download_id)).status == "canceled"

    job = await temp_db.fetch_one(
        "SELECT state FROM jobs WHERE json_extract(payload, '$.download_id') = ?", (download_id,)
    )
    assert job is not None and job["state"] == "canceled"


async def test_cancel_is_false_for_a_finished_download(
    download_service: DownloadService, temp_db: Database, admin_id: str
) -> None:
    await _insert_download(temp_db, "d1", state="done")
    assert await download_service.cancel("d1", by=admin_id) is False
    assert (await _view(download_service, "d1")).status == "done"


async def test_cancel_marks_a_download_that_has_no_job_row(
    download_service: DownloadService, temp_db: Database, admin_id: str
) -> None:
    await _insert_download(temp_db, "d1", state="queued")
    assert await download_service.cancel("d1", by=admin_id) is True
    assert (await _view(download_service, "d1")).status == "canceled"


async def test_cancel_is_false_for_a_download_that_is_gone(
    download_service: DownloadService, admin_id: str
) -> None:
    assert await download_service.cancel("nope", by=admin_id) is False


async def test_cancelling_is_on_the_record_with_who_pressed_it(
    download_service: DownloadService, temp_db: Database, admin_id: str
) -> None:
    await _insert_download(temp_db, "d1", state="queued")

    assert await download_service.cancel("d1", by=admin_id) is True

    events = await _events(temp_db)
    assert [one.verb for one in events] == ["canceled"]
    assert events[0].actor == ("user", admin_id)
    assert [kind for kind, _ in events[0].about] == ["download"]


async def test_giving_up_is_on_the_record_about_the_row_and_never_a_file(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "d1", state="queued")

    await download_service.mark_failed("d1", error="The page is gone.", code="http-410")

    events = await _events(temp_db)
    assert [one.verb for one in events] == ["download_failed"]
    assert [kind for kind, _ in events[0].about] == ["download"]


async def test_a_cancel_that_changes_nothing_records_nothing(
    download_service: DownloadService, temp_db: Database, admin_id: str
) -> None:
    await _insert_download(temp_db, "d1", state="done")

    assert await download_service.cancel("d1", by=admin_id) is False
    assert await _events(temp_db) == []


async def test_fetching_anyway_re_queues_the_same_row_and_says_to_pass_the_ledger(
    download_service: DownloadService, temp_db: Database, registered_download: None
) -> None:
    await _insert_download(temp_db, "d1", state="skipped")

    assert await download_service.fetch_anyway("d1") is True

    assert (await _view(download_service, "d1")).status == "queued"
    rows = await temp_db.fetch_all("SELECT id FROM downloads")
    assert len(rows) == 1
    job = await temp_db.fetch_one(
        "SELECT payload FROM jobs WHERE json_extract(payload, '$.download_id') = ?", ("d1",)
    )
    assert job is not None
    assert json.loads(str(job["payload"]))["ignore_ledger"] is True


async def test_fetching_anyway_a_download_that_is_gone_is_false_and_queues_nothing(
    download_service: DownloadService, temp_db: Database
) -> None:
    assert await download_service.fetch_anyway("nope") is False
    assert await temp_db.fetch_all("SELECT id FROM jobs") == []


async def test_a_username_that_is_not_a_person_is_recorded_without_inventing_one(
    download_service: DownloadService, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at) "
        "VALUES ('a1', 'digest-a1', 'image', 4, 'x.png', 0)"
    )

    await download_service.attribute(
        asset_id="a1", site="Reddit", username="pics", username_is_a_person=False
    )

    username = await temp_db.fetch_one("SELECT name FROM usernames")
    assert username is not None and username["name"] == "pics"
    assert await temp_db.fetch_all("SELECT id FROM people") == []
    assert await temp_db.fetch_all("SELECT asset_id FROM asset_people") == []


async def test_a_settled_row_records_when_it_stopped(
    download_service: DownloadService, registered_download: None
) -> None:
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)
    assert (await _view(download_service, download_id)).finished_at is None

    await download_service.mark_running(download_id)
    assert (await _view(download_service, download_id)).finished_at is None, (
        "a download that is still going has not finished"
    )

    await download_service.mark_done(download_id, asset_id=None, site="TikTok", username="creator")
    settled = await _view(download_service, download_id)
    assert settled.finished_at is not None
    assert settled.finished_at >= settled.created_at


async def test_going_again_clears_the_stop_time_of_the_attempt_before(
    download_service: DownloadService, registered_download: None
) -> None:
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)
    await download_service.mark_failed(download_id, error="the site refused")
    assert (await _view(download_service, download_id)).finished_at is not None

    await download_service.mark_running(download_id)
    assert (await _view(download_service, download_id)).finished_at is None


def test_no_address_is_no_second_form_and_no_name() -> None:
    assert _shown_url(None) is None
    assert site_name_of(None) is None
    assert _creator_scope_of(None, "somebody") is None


def test_a_site_that_files_uploads_under_a_channel_names_no_creator() -> None:
    assert (
        _creator_scope_of("https://cdn.discordapp.com/attachments/1/2/clip.mp4", "somebody") is None
    )


async def test_a_row_whose_job_gave_up_is_not_counted_as_still_downloading(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "orphan", state="running")
    await _insert_job(temp_db, "orphan", state="failed")

    page = await download_service.list_downloads(limit=10)

    assert page.running == 0, "the count says nothing is downloading"
    assert [one.status for one in page.downloads] == ["failed"], "and so does the row"


async def test_a_row_whose_job_is_still_going_is_counted(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "live", state="running")
    await _insert_job(temp_db, "live", state="running")

    page = await download_service.list_downloads(limit=10)

    assert page.running == 1
    assert [one.status for one in page.downloads] == ["running"]


async def test_state_counts_agree_with_the_list(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "orphan", state="running")
    await _insert_job(temp_db, "orphan", state="failed")
    await _insert_download(temp_db, "live", state="running")
    await _insert_job(temp_db, "live", state="running")
    await _insert_download(temp_db, "asking", state="queued")
    await _insert_job(temp_db, "asking", state="blocked")
    await _insert_download(temp_db, "landed", state="done")
    await _insert_download(temp_db, "held", state="paused")
    await _insert_job(temp_db, "held", state="paused")

    page = await download_service.list_downloads(limit=10)

    shown: dict[str, int] = {}
    for one in page.downloads:
        shown[one.status] = shown.get(one.status, 0) + 1
    assert page.by_state == shown
    assert page.by_state == {"failed": 1, "running": 1, "blocked": 1, "done": 1, "paused": 1}
    assert (page.running, page.queued) == (1, 0)


async def test_a_paused_job_under_a_row_that_was_not_told_reads_as_paused(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "mid", state="running")
    await _insert_job(temp_db, "mid", state="paused")

    page = await download_service.list_downloads(limit=10)

    assert [one.status for one in page.downloads] == ["paused"]
    assert page.running == 0, "and it is not counted as downloading either"


async def test_the_line_is_numbered_in_the_order_the_queue_will_take_them(
    download_service: DownloadService, temp_db: Database
) -> None:
    for name in ("first", "second", "third"):
        await _insert_download(temp_db, name, state="queued")
        await _insert_job(temp_db, name, state="queued")

    page = await download_service.list_downloads(limit=10)
    assert {one.id: one.position for one in page.downloads} == {
        "first": 1,
        "second": 2,
        "third": 3,
    }

    await temp_db.execute("UPDATE jobs SET priority = ? WHERE id = ?", (0, "job-third"))
    page = await download_service.list_downloads(limit=10)
    assert {one.id: one.position for one in page.downloads} == {
        "third": 1,
        "first": 2,
        "second": 3,
    }


async def test_nothing_that_is_not_waiting_has_a_place_in_the_line(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "going", state="running")
    await _insert_job(temp_db, "going", state="running")
    await _insert_download(temp_db, "held", state="paused")
    await _insert_job(temp_db, "held", state="paused")
    await _insert_download(temp_db, "landed", state="done")

    page = await download_service.list_downloads(limit=10)

    assert {one.position for one in page.downloads} == {None}


async def test_a_pause_is_refused_for_anything_that_is_not_going(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "landed", state="done")
    await _insert_download(temp_db, "held", state="paused")

    assert await download_service.pause("landed", by="user-1") is False
    assert await download_service.pause("no-such-row", by="user-1") is False
    assert await download_service.resume("landed", by="user-1") is False
    assert await download_service.resume("no-such-row", by="user-1") is False

    rows = {
        one.id: one.status for one in (await download_service.list_downloads(limit=10)).downloads
    }
    assert rows == {"landed": "done", "held": "paused"}


async def test_a_row_put_away_comes_back_and_only_the_once(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "tidied", state="done")
    assert await download_service.hide("tidied") is None
    assert [one.id for one in (await download_service.list_downloads(limit=10)).downloads] == []

    assert await download_service.restore("tidied") is True
    assert [one.id for one in (await download_service.list_downloads(limit=10)).downloads] == [
        "tidied"
    ]

    assert await download_service.restore("tidied") is False
    assert await download_service.restore("no-such-row") is False


async def test_the_sweep_settles_an_orphan_and_says_how_many(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "orphan", state="running")
    await _insert_job(temp_db, "orphan", state="failed")

    assert await download_service.settle_orphans() == 1

    row = await temp_db.fetch_one("SELECT state, error FROM downloads WHERE id = 'orphan'")
    assert row is not None
    assert row["state"] == "failed", "the ROW, not merely how it is displayed"
    assert "Sift closed before this download finished. Try again." in str(row["error"])


async def test_the_sweep_leaves_a_download_that_is_really_running(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "live", state="running")
    await _insert_job(temp_db, "live", state="running")

    assert await download_service.settle_orphans() == 0
    row = await temp_db.fetch_one("SELECT state FROM downloads WHERE id = 'live'")
    assert row is not None and row["state"] == "running"


async def test_a_row_a_stop_left_with_no_job_is_queued_again_and_a_new_one_is_left(
    download_service: DownloadService, temp_db: Database, registered_download: None
) -> None:
    await _insert_download(temp_db, "stranded", state="queued")
    await temp_db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, created_at) VALUES (?, ?, ?, ?, ?)",
        ("fresh", _URL, url_hash(_URL), "queued", int(time.time()) + 60),
    )

    assert await download_service.settle_orphans() == 1

    stranded = await _named_job(temp_db, "stranded")
    assert stranded is not None
    job = await temp_db.fetch_one("SELECT type, state, payload FROM jobs WHERE id = ?", (stranded,))
    assert job is not None and job["type"] == "download" and job["state"] == "queued"
    assert json.loads(job["payload"]) == {"download_id": "stranded"}
    assert await _named_job(temp_db, "fresh") is None
    assert await download_service.settle_orphans() == 0, "settled once, not on every start"


async def test_a_submitted_link_is_one_write_holding_its_job(
    download_service: DownloadService, registered_download: None, temp_db: Database
) -> None:
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)

    job_id = await _named_job(temp_db, download_id)
    assert job_id is not None
    job = await temp_db.fetch_one("SELECT payload FROM jobs WHERE id = ?", (job_id,))
    assert job is not None and json.loads(job["payload"]) == {"download_id": download_id}


async def test_a_finished_download_tells_the_file_where_it_came_from(
    download_service: DownloadService, registered_download: None, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('a1', 'a1', 'video', 0)"
    )
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)

    await download_service.mark_done(download_id, asset_id="a1", site="TikTok", username="creator")

    row = await temp_db.fetch_one("SELECT download_url FROM assets WHERE id = 'a1'")
    assert row is not None
    assert row["download_url"] == _URL


async def test_an_album_that_lost_a_file_keeps_how_many_on_its_row(
    download_service: DownloadService, registered_download: None, temp_db: Database
) -> None:
    await _insert_asset(temp_db, "a1")
    album = await download_service.submit_url(url=_URL, dest_folder_id=None)
    whole = await download_service.submit_url(
        url="https://www.tiktok.com/@creator/video/2", dest_folder_id=None
    )

    await download_service.mark_done(
        album,
        asset_id="a1",
        site="TikTok",
        username="creator",
        offered=219,
        left_out=[LeftOut("clip.mp4", "Bunkr answered 404 Not Found.")],
    )
    await download_service.mark_done(
        whole, asset_id="a1", site="TikTok", username="creator", offered=40, left_out=[]
    )

    lost = await _view(download_service, album)
    assert (lost.files_offered, lost.files_left_out) == (219, 1)
    assert lost.left_out_name == "clip.mp4"
    assert await download_service.left_out_of(album) == [
        LeftOut("clip.mp4", "Bunkr answered 404 Not Found.")
    ]
    assert await download_service.left_out_of(whole) == []
    kept = await _view(download_service, whole)
    assert (kept.files_offered, kept.files_left_out, kept.left_out_name) == (None, None, None)
    page = await download_service.list_downloads(limit=10)
    listed = {one.id: (one.files_left_out, one.left_out_name) for one in page.downloads}
    assert listed == {album: (1, "clip.mp4"), whole: (None, None)}


async def test_a_long_list_of_files_left_out_is_kept_in_part_and_counted_whole(
    download_service: DownloadService, registered_download: None, temp_db: Database
) -> None:
    await _insert_asset(temp_db, "a1")
    album = await download_service.submit_url(url=_URL, dest_folder_id=None)
    lost = [LeftOut(f"clip-{n}.mp4", "Too large.") for n in range(MOST_LEFT_OUT_KEPT + 5)]

    await download_service.mark_done(
        album, asset_id="a1", site="TikTok", username="creator", offered=200, left_out=lost
    )

    assert await download_service.left_out_of(album) == lost[:MOST_LEFT_OUT_KEPT]
    assert (await _view(download_service, album)).files_left_out == len(lost)


async def test_a_read_its_tunnel_refused_stays_on_a_row_that_landed(
    download_service: DownloadService, registered_download: None, temp_db: Database
) -> None:
    from sift.slices.download.router import _item

    await _insert_asset(temp_db, "a1")
    one = await download_service.submit_url(url=_URL, dest_folder_id=None)
    said = "Sift didn't read the music. The tunnel Sweden is turned off, so nothing was sent."

    await download_service.mark_done(
        one, asset_id="a1", site="TikTok", username=None, reads_refused=said
    )

    view = await _view(download_service, one)
    assert view.status == "done" and view.reads_refused == said
    assert _item(view).reads_refused == said
    page = await download_service.list_downloads(limit=10)
    assert [row.reads_refused for row in page.downloads] == [said]
    await download_service.mark_done(one, asset_id="a1", site="TikTok", username=None)
    assert (await _view(download_service, one)).reads_refused is None


async def test_a_ledger_row_with_no_address_seeds_nothing(
    download_service: DownloadService, registered_download: None, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('a1', 'a1', 'video', 0)"
    )
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)
    await temp_db.execute("UPDATE downloads SET url = '' WHERE id = ?", (download_id,))

    await download_service.mark_done(download_id, asset_id="a1", site="TikTok", username="creator")

    row = await temp_db.fetch_one("SELECT download_url FROM assets WHERE id = 'a1'")
    assert row is not None
    assert row["download_url"] is None


async def test_a_site_with_no_username_on_it_is_still_recorded(
    download_service: DownloadService, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at) "
        "VALUES ('a1', 'digest-a1', 'image', 4, 'x.png', 0)"
    )

    await download_service.attribute(asset_id="a1", site="Pmvhaven", username=None)

    filed = await temp_db.fetch_all(
        "SELECT p.name, a.name AS username FROM asset_usernames aa"
        " JOIN usernames a ON a.id = aa.username_id"
        " JOIN sites p ON p.id = a.site_id"
        " WHERE aa.asset_id = 'a1'"
    )
    assert [(str(row["name"]), str(row["username"])) for row in filed] == [("Pmvhaven", "")]


async def test_a_download_s_filing_says_it_was_a_download(
    download_service: DownloadService, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at) "
        "VALUES ('a1', 'digest-a1', 'image', 4, 'x.png', 0)"
    )

    await download_service.attribute(asset_id="a1", site="TikTok", username="creator")

    rows = await temp_db.fetch_all(
        "SELECT aa.source AS source FROM asset_usernames aa"
        " JOIN usernames a ON a.id = aa.username_id WHERE aa.asset_id = 'a1' AND a.name = 'creator'"
    )
    assert [row["source"] for row in rows] == ["download"]


async def test_a_site_a_download_makes_is_made_knowing_where_it_lives(
    download_service: DownloadService, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at) "
        "VALUES ('a1', 'digest-a1', 'image', 4, 'x.png', 0)"
    )

    await download_service.attribute(
        asset_id="a1",
        site="Quillhouse",
        username=None,
        address="https://www.quillhouse.example/v/1.mp4?sig=abc",
    )
    await download_service.attribute(
        asset_id="a1",
        site="TikTok",
        username="creator",
        address="https://m.tiktok.com/@creator/video/1",
    )

    rows = await temp_db.fetch_all(
        splice(
            "SELECT s.name AS name, {{SITE_ADDRESS}} AS site_url FROM sites s ORDER BY s.name",
            SITE_ADDRESS=site_address("s"),
        )
    )
    assert [(str(row["name"]), row["site_url"]) for row in rows] == [
        ("Quillhouse", "https://quillhouse.example"),
        ("TikTok", "https://tiktok.com"),
    ]


def test_a_sites_home_is_the_catalogs_own_host_or_the_one_fetched_from() -> None:
    assert site_home_of("https://vm.tiktok.com/abc") == "https://tiktok.com"
    assert site_home_of("https://www.quillhouse.example/a?b=c") == "https://quillhouse.example"
    assert site_home_of("https://localhost/x") is None
    assert site_home_of(None) is None


async def test_asking_where_a_download_that_does_not_exist_was_aimed(
    download_service: DownloadService,
) -> None:
    assert await download_service.aim_of("01HX0000000000000000000099") is None


async def test_a_download_is_queued_ahead_of_a_library_wide_pass(
    download_service: DownloadService, temp_db: Database, registered_download: None
) -> None:
    download_id = await download_service.submit_url(url=_URL, dest_folder_id=None)

    rows = await temp_db.fetch_all(
        "SELECT priority FROM jobs WHERE type = 'download' AND payload LIKE ?",
        (f"%{download_id}%",),
    )

    assert [row["priority"] for row in rows] == [PRESSED_FILE_PRIORITY]
    assert PRESSED_FILE_PRIORITY < WAITED_ON_PRIORITY


def _paused(download_id: str, job_id: str | None, status: str = "paused") -> DownloadView:
    return DownloadView(
        id=download_id,
        status=status,
        dest_folder_id=None,
        site=None,
        username=None,
        asset_id=None,
        error=None,
        created_at=0,
        job_id=job_id,
    )


async def test_a_paused_row_the_registry_lost_is_measured_on_disk(
    download_service: DownloadService, tmp_path: Path
) -> None:
    workspaces = Workspaces(tmp_path / "jobs")
    media = workspaces.of("job-a") / "media"
    media.mkdir()
    (media / "clip.mp4.part").write_bytes(b"x" * 4096)
    (media / "clip.info").write_bytes(b"y" * 100)

    kept = await download_service.kept_on_disk([_paused("one", "job-a")], workspaces, measured=())

    assert kept == {"one": 4196}


async def test_only_a_paused_row_with_no_figure_and_something_kept_is_measured(
    download_service: DownloadService, tmp_path: Path
) -> None:
    workspaces = Workspaces(tmp_path / "jobs")
    for job in ("job-live", "job-running"):
        (workspaces.of(job) / "part").write_bytes(b"x" * 10)
    workspaces.of("job-empty")

    kept = await download_service.kept_on_disk(
        [
            _paused("live", "job-live"),
            _paused("running", "job-running", status="running"),
            _paused("empty", "job-empty"),
            _paused("none", "job-none"),
            _paused("pruned", None),
        ],
        workspaces,
        measured={"live"},
    )

    assert kept == {}
    assert not (tmp_path / "jobs" / "job-none").exists()


async def test_no_workspaces_is_no_figure_rather_than_a_fault(
    download_service: DownloadService,
) -> None:
    assert await download_service.kept_on_disk([_paused("one", "job-a")], None, measured=()) == {}


async def test_a_download_whose_job_was_pruned_still_pauses_and_resumes_on_a_fresh_one(
    download_service: DownloadService,
    temp_db: Database,
    admin_id: str,
    registered_download: None,
) -> None:
    await _insert_download(temp_db, "d1", state="queued")

    assert await download_service.pause("d1", by=admin_id) is True
    assert (await _view(download_service, "d1")).status == "paused"

    assert await download_service.resume("d1", by=admin_id) is True
    job_id = await _named_job(temp_db, "d1")
    assert job_id is not None, "the row names the fresh job it was given"
    job = await temp_db.fetch_one("SELECT state, payload FROM jobs WHERE id = ?", (job_id,))
    assert job is not None and job["state"] == "queued"
    assert json.loads(str(job["payload"])) == {"download_id": "d1"}
    assert [one.verb for one in await _events(temp_db)] == ["paused", "resumed"]


async def test_pausing_a_landed_link_fetched_again_is_filed_against_its_file(
    download_service: DownloadService,
    temp_db: Database,
    admin_id: str,
    registered_download: None,
) -> None:
    await _insert_asset(temp_db, "a1")
    await _insert_download(temp_db, "d1", state="done", asset_id="a1")
    assert await download_service.fetch_anyway("d1") is True

    assert await download_service.pause("d1", by=admin_id) is True

    events = await _events(temp_db)
    assert [one.verb for one in events] == ["paused"]
    assert [kind for kind, _ in events[0].about] == ["asset"]


async def test_removing_a_row_that_is_not_there_is_a_quiet_success(
    download_service: DownloadService, temp_db: Database
) -> None:
    assert await download_service.hide("no-such-row") is None
    assert await temp_db.fetch_all("SELECT id FROM downloads") == []


async def test_a_failure_for_a_row_that_has_gone_records_no_event(
    download_service: DownloadService, temp_db: Database
) -> None:
    await download_service.mark_failed("no-such-row", error="It failed.")

    assert await _events(temp_db) == []
    assert await temp_db.fetch_all("SELECT id FROM downloads") == []


async def test_the_site_list_leaves_out_an_address_no_site_can_be_named_from(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_download(temp_db, "d1", state="done", url="https://www.youtube.com/watch?v=abc")
    await _insert_download(temp_db, "d2", state="done", url="https://intranet/clip.mp4")
    await _insert_download(temp_db, "d3", state="done", url="clip.mp4")

    assert [(one.name, one.count) for one in await download_service.site_counts()] == [
        ("YouTube", 1)
    ]
    assert len((await download_service.list_downloads(limit=10)).downloads) == 3


async def test_a_song_named_from_a_page_the_library_has_no_site_for_names_no_site(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _insert_asset(temp_db, "a1")
    await _insert_asset(temp_db, "a2")
    await _insert_asset(temp_db, "a3")
    await temp_db.execute("INSERT INTO sites (id, name) VALUES ('s-yt', 'YouTube')")

    assert await download_service.seed_music(
        "a1", "A Song", url="https://www.youtube.com/watch?v=abc"
    )
    assert await download_service.seed_music("a2", "A Song", url="https://vimeo.com/123")
    assert await download_service.seed_music("a3", "A Song", url="https://intranet/clip.mp4")

    named = await temp_db.fetch_all(
        "SELECT verb, object_kind, object_id FROM workbench_decisions ORDER BY id"
    )
    assert [tuple(row) for row in named] == [
        ("song_named", "site", "s-yt"),
        ("song_named", None, None),
        ("song_named", None, None),
    ]
    songs = await temp_db.fetch_all("SELECT music FROM assets ORDER BY id")
    assert [row["music"] for row in songs] == ["A Song"] * 3


async def test_a_landing_is_the_act_of_whoever_asked_for_it(
    download_service: DownloadService, registered_download: None, temp_db: Database, admin_id: str
) -> None:
    await _insert_asset(temp_db, "a1")
    await _insert_asset(temp_db, "a2")
    asked = await download_service.submit_url(url=_URL, dest_folder_id=None, requested_by=admin_id)
    unasked = await download_service.submit_url(
        url="https://www.tiktok.com/@creator/video/2", dest_folder_id=None
    )

    await download_service.mark_done(asked, asset_id="a1", site="TikTok", username="creator")
    await download_service.mark_done(unasked, asset_id="a2", site="TikTok", username="creator")

    landed = [one.actor for one in await _events(temp_db) if one.verb == "downloaded"]
    assert landed == [("user", admin_id), ("sift", "download")]


async def test_a_deleted_user_s_download_is_sift_s_again(
    download_service: DownloadService, registered_download: None, temp_db: Database, admin_id: str
) -> None:
    await _insert_asset(temp_db, "a1")
    asked = await download_service.submit_url(url=_URL, dest_folder_id=None, requested_by=admin_id)
    await temp_db.execute("PRAGMA foreign_keys = ON")
    await temp_db.execute("DELETE FROM users WHERE id = ?", (admin_id,))

    await download_service.mark_done(asked, asset_id="a1", site="TikTok", username="creator")

    landed = [one.actor for one in await _events(temp_db) if one.verb == "downloaded"]
    assert landed == [("sift", "download")]
