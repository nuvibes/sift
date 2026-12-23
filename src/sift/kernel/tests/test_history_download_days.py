# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page's limit counts lines: a day of downloads is one line with the count of what happened on
it, however many acts that was, and an act another source says takes no line's place."""

from __future__ import annotations

import json

import pytest

import sift.slices.download.schema
import sift.slices.stash_boxes.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import ledger
from sift.kernel.access import Repository, history_thing_acts
from sift.kernel.access.history import Event
from sift.kernel.access.history_entity import history_of_site, history_of_tag, press_files_page
from sift.kernel.access.history_events import PRESS_FILES_PAGE
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.kernel.when import LOCAL_DAY_SQL
from sift.testing.fixtures import create_user
from sift.testing.steps import Counted
from sift.testing.writes import some_files

pytestmark = pytest.mark.anyio

SITE = "01HX0000000000000000000701"
TAG = "01HX0000000000000000000702"
SITE_NAME = "Sunsetter"
#: Noon, so a few hours either side are the same day on any machine's clock.
NOON = 1_700_049_600
A_DAY = 86_400

_SEES = "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)"


async def _site(database: Database) -> None:
    await database.execute(
        "INSERT INTO sites (id, name, name_sort) VALUES (?, ?, ?)", (SITE, SITE_NAME, "sunsetter")
    )


async def _sees(database: Database, user: str, files: list[str], concealed: int = 0) -> None:
    async with database.write() as connection:
        await connection.executemany(_SEES, [(user, one, concealed) for one in files])


async def _downloaded(database: Database, by: Actor, files: list[str], at: int) -> list[str]:
    """Each file downloaded from the Site as the queue records it, a second apart from `at`."""
    acts = []
    async with database.write() as connection:
        for after, one in enumerate(files):
            act = await record_event(
                connection,
                actor=by,
                verb="downloaded",
                subject=[
                    Subject(kind="asset", id=one, name=f"clip-{one}.mp4"),
                    Subject(kind="site", id=SITE, name=SITE_NAME),
                ],
                object=Object(kind="site", id=SITE, name=SITE_NAME),
                payload="{}",
            )
            await connection.execute(
                "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?", (at + after, act)
            )
            acts.append(act)
    return acts


async def _edited(database: Database, by: str, kind: str, thing: str, at: int) -> None:
    async with database.write() as connection:
        act = await record_event(
            connection,
            actor=Actor.user(by),
            verb="edited",
            subject=Subject(kind=kind, id=thing),  # type: ignore[arg-type]
            payload=json.dumps({"fields": [{"field": "details"}]}),
        )
        await connection.execute(
            "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?", (at, act)
        )


def _days(events: list[Event]) -> list[Event]:
    return [one for one in events if one.kind == "downloaded"]


async def _every_page(database: Database, viewer: Viewer, line: Event) -> list[str]:
    """The files of one line: the page it holds, then each page asked for after it."""
    assert line.press is not None
    (group,) = line.detail
    listed = [one.id for one in group.links]
    while len(listed) < line.press[1]:
        page = await press_files_page(
            database,
            viewer,
            line.press[0],
            object_kind="site",
            object_id=SITE,
            offset=len(listed),
        )
        assert page is not None and page.items and page.total == line.press[1]
        listed += [one.id for one in page.items]
    return listed


async def test_a_day_is_the_day_every_other_line_groups_by() -> None:
    assert LOCAL_DAY_SQL.format(column="d.decided_at") == history_thing_acts._DAY
    assert LOCAL_DAY_SQL.format(column="days.at") == history_thing_acts._THAT_DAY


async def test_a_day_counts_every_download_and_show_each_reaches_every_one(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    await _site(temp_db)
    files = await some_files(temp_db, PRESS_FILES_PAGE + 33)
    day, before = files[:-3], files[-3:]
    await _sees(temp_db, admin.id, files)
    await _downloaded(temp_db, Actor.user(admin.id), before, NOON - A_DAY)
    await _downloaded(temp_db, Actor.user(admin.id), day, NOON)

    for limit in (50, 5, 2):
        older, newest = _days(await history_of_site(temp_db, viewer, SITE, limit=limit))
        assert older.what == f"You downloaded 3 files from {SITE_NAME}"
        assert newest.what == f"You downloaded {len(day)} files from {SITE_NAME}"
        assert (newest.since, newest.at) == (NOON, NOON + len(day) - 1)
        assert newest.detail[0].words == f"{PRESS_FILES_PAGE} of {len(day)} files"
        assert older.detail[0].words == "3 files"
    # Newest first, each once.
    assert await _every_page(temp_db, viewer, newest) == day[::-1]

    # What lands after the page was read moves none of the pages behind it, in the same second too.
    late = await some_files(temp_db, 2)
    await _sees(temp_db, admin.id, late)
    await _downloaded(temp_db, Actor.user(admin.id), late[:1], NOON + len(day) - 1)
    await _downloaded(temp_db, Actor.user(admin.id), late[1:], NOON + 5_000)
    assert await _every_page(temp_db, viewer, newest) == day[::-1]
    assert _days(await history_of_site(temp_db, viewer, SITE))[-1].press[1] == len(day) + 2  # type: ignore[index]


async def test_the_limit_keeps_the_newest_lines_with_each_days_whole_count(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    await _site(temp_db)
    files = await some_files(temp_db, 12)
    await _sees(temp_db, admin.id, files)
    for back in range(4):
        await _downloaded(
            temp_db, Actor.user(admin.id), files[back * 3 : back * 3 + 3], NOON - back * A_DAY
        )
    await _edited(temp_db, admin.id, "site", SITE, NOON - A_DAY + 60)
    await _edited(temp_db, admin.id, "site", SITE, NOON - 3 * A_DAY - 60)

    lines = await history_of_site(temp_db, viewer, SITE, limit=3)

    assert [(one.kind, one.at) for one in lines] == [
        ("downloaded", NOON - A_DAY + 2),
        ("edited", NOON - A_DAY + 60),
        ("downloaded", NOON + 2),
    ]
    assert all(one.press is not None and one.press[1] == 3 for one in _days(lines))
    every = await history_of_site(temp_db, viewer, SITE)
    assert [one.kind for one in every].count("edited") == 2 and len(_days(every)) == 4


async def test_acts_said_elsewhere_take_no_lines_place(
    temp_db: Database, access: Repository
) -> None:
    """A tag's count says the files it was put on, so the acts of putting it on are no lines: an
    older edit stays on the page under more of them than the page holds, as it does under the
    hides of another user, which only that user is told of."""
    admin = await create_user(temp_db, Role.ADMIN)
    other = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, 'poolside', ?)", (TAG, NOON - 900)
    )
    files = await some_files(temp_db, 6)
    await _sees(temp_db, admin.id, files)
    await _edited(temp_db, admin.id, "tag", TAG, NOON)
    async with temp_db.write() as connection:
        for one in files:
            await record_event(
                connection,
                actor=Actor.user(admin.id),
                verb="linked",
                subject=Subject(kind="asset", id=one),
                object=Object(kind="tag", id=TAG, name="poolside"),
            )
            await record_event(
                connection,
                actor=Actor.user(other.id),
                verb="hidden",
                subject=Subject(kind="tag", id=TAG, name="poolside"),
            )

    lines = await history_of_tag(temp_db, viewer, TAG, limit=2)

    assert [one.kind for one in lines] == ["added", "edited"]


async def test_a_day_counts_only_the_files_its_reader_may_see(
    temp_db: Database, access: Repository
) -> None:
    """A guest's count and every page of the list are of the files they may see, whoever asked for
    them; Hidden takes its files out of an admin's until it is unlocked."""
    admin = await create_user(temp_db, Role.ADMIN)
    other = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    await _site(temp_db)
    files = await some_files(temp_db, PRESS_FILES_PAGE + 40)
    theirs, kept_from_them = files[:-20], files[-20:]
    await _sees(temp_db, admin.id, files)
    await _sees(temp_db, guest.id, theirs)
    acts = await _downloaded(temp_db, Actor.user(admin.id), theirs[:60] + kept_from_them, NOON)
    await _downloaded(temp_db, Actor.user(other.id), theirs[60:], NOON + 600)
    # A day with nothing of theirs is no line, and takes no line's place.
    await _downloaded(temp_db, Actor.user(admin.id), kept_from_them, NOON + A_DAY)

    as_guest = Viewer(id=guest.id, role=Role.GUEST)
    (line,) = _days(await history_of_site(temp_db, as_guest, SITE, limit=1))
    assert line.press is not None and line.press[1] == len(theirs)
    assert line.actor_name is None and f"{len(theirs)} files" in line.what
    assert set(await _every_page(temp_db, as_guest, line)) == set(theirs)
    # An act they are not told of pages nothing.
    assert (
        await press_files_page(
            temp_db, as_guest, acts[-1], object_kind="site", object_id=SITE, offset=0
        )
        is None
    )

    as_admin = Viewer(id=admin.id, role=Role.ADMIN)
    newest = _days(await history_of_site(temp_db, as_admin, SITE))
    assert [one.press and one.press[1] for one in newest] == [80, 60, 20]
    await _sees(temp_db, admin.id, theirs[:7], concealed=1)
    locked = _days(await history_of_site(temp_db, as_admin, SITE))[0]
    assert locked.press is not None and locked.press[1] == 73
    assert not set(await _every_page(temp_db, as_admin, locked)) & set(theirs[:7])
    unlocked = Viewer(id=admin.id, role=Role.ADMIN, show_hidden=True)
    whole = _days(await history_of_site(temp_db, unlocked, SITE))[0]
    assert whole.press is not None and whole.press[1] == 80


async def test_a_file_downloaded_twice_in_a_day_is_one_of_its_files(
    temp_db: Database, access: Repository
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    await _site(temp_db)
    one, two = await some_files(temp_db, 2)
    await _sees(temp_db, admin.id, [one, two])
    await _downloaded(temp_db, Actor.user(admin.id), [one, two, one], NOON)

    (line,) = _days(await history_of_site(temp_db, viewer, SITE))

    assert line.what == f"You downloaded 2 files from {SITE_NAME}"
    assert (line.since, line.at) == (NOON, NOON + 2)
    assert await _every_page(temp_db, viewer, line) == [one, two]

    # An act that kept no name for its file is told by the name the file has now.
    await temp_db.execute("UPDATE workbench_decision_subjects SET name = NULL")
    await temp_db.execute("UPDATE assets SET title = 'poolside' WHERE id = ?", (one,))
    (line,) = _days(await history_of_site(temp_db, viewer, SITE))
    assert line.detail[0].links[0].name == "poolside"


async def _steps_of_a_page(database: Database, viewer: Viewer) -> int:
    counted = Counted(database.path)
    lines = await history_of_site(counted, viewer, SITE, limit=2)  # type: ignore[arg-type]
    assert len(_days(lines)) == 2
    counted.connection.close()
    return counted.steps


async def test_a_page_does_not_weigh_the_downloads_older_than_it(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The vault is asked of the days on the page and of no older act, so ten times the older
    downloads cost far less than the ones the page counts."""
    admin = await create_user(temp_db, Role.ADMIN)
    viewer = Viewer(id=admin.id, role=Role.ADMIN)
    await _site(temp_db)
    files = await some_files(temp_db, 40)
    await _sees(temp_db, admin.id, files)
    by = Actor.user(admin.id)
    await _downloaded(temp_db, by, files[:20], NOON - 2 * A_DAY)
    await _downloaded(temp_db, by, files[20:], NOON - A_DAY)
    small = await _steps_of_a_page(temp_db, viewer)
    # Minted when they happened, as an act's id is.
    minted = iter(range(200))
    monkeypatch.setattr(ledger, "new_id", lambda: f"01H0{next(minted):022d}")
    older = await _downloaded(temp_db, by, files * 5, NOON - 40 * A_DAY)

    assert await _steps_of_a_page(temp_db, viewer) < small + 25 * len(older)
