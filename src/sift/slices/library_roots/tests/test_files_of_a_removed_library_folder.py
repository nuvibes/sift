# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of a library folder that was removed stay on record with no place until they are cleared:
History names them to an admin and Insights counts them as before, those in that admin's Hidden with it
open alone, and a guest is told of none."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Role, Viewer
from sift.kernel.access.history_events import (
    events_of_asset,
    events_recent,
    press_files,
    subjects_present,
)
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.job_lines import held_among
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event, record_press
from sift.kernel.vocabulary import Subject
from sift.slices.insights.metrics import rows_of
from sift.slices.insights.store import count_day, local_today
from sift.slices.library_roots.service import LibraryService
from sift.testing.fixtures import create_user, hide

pytestmark = pytest.mark.anyio

SHARED, HELD, PLAIN = "lighthouse", "sandbar", "harbor"
NAMES = (SHARED, HELD, PLAIN)
SITE = "INSERT INTO sites (id, name) VALUES ('w-one', 'Alderway')"
USERNAME = (
    "INSERT INTO usernames (id, site_id, name, created_at) VALUES ('u-one', 'w-one', 'tide', 0)"
)


class Library(NamedTuple):
    db: Database
    service: LibraryService
    content: ContentStore
    admin: Viewer
    other: Viewer
    guest: Viewer
    root: Root
    files: dict[str, str]
    folders: dict[str, str]
    press: str

    async def place(self, root: Root) -> None:
        """Each file in a folder of its own, as a scan finds them again."""
        for name, file in self.files.items():
            folder = await self.service._library.upsert_folder(root.id, name)
            self.folders[name] = folder.id
            await self.db.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), file, root.id, folder.id, f"{name}/{name}.jpg", f"{name}.jpg"),
            )

    async def removed(self, root: Root) -> None:
        assert await self.service.remove_root(root.id, actor=Actor.user(self.admin.id))

    async def added_again(self) -> Root:
        again = await self.service._library.create_root(
            name="Coast", abs_path=Path(self.root.abs_path)
        )
        await self.place(again)
        return again

    async def cleared(self) -> None:
        for file in self.files.values():
            assert await self.content.remove_asset_if_unplaced(file)

    async def named(self, viewer: Viewer) -> list[str]:
        """Which files History names to this reader, every read of it saying the same."""
        page, total = await presses_recent(self.db, viewer)
        if viewer.is_admin:
            assert len(page) == total, "the count is of the lines shown"
        # A press on many files is told where any of them may be, so a file's own act is what is asked.
        own = [
            one
            for one in NAMES
            for act in await events_of_asset(self.db, viewer, self.files[one])
            if act.verb == "edited"
        ]
        pressed, count = await press_files(self.db, viewer, self.press)
        assert count == len(pressed)
        for said in (page, await events_recent(self.db, viewer, limit=100), pressed):
            assert [one for one in NAMES if f"{one}.jpg" in repr(said)] == own
        return own

    async def counted(self, viewer: Viewer, metric: str = "files_added") -> tuple[int, int]:
        """An Insights figure of today: with Hidden open, and with it locked."""
        rows = await count_day(self.db.fetch_all, viewer.id, local_today(), [metric])
        return (rows[0].whole, rows[0].shown(locked=True)) if rows else (0, 0)


Make = Callable[..., Awaitable[Library]]


@pytest.fixture
def make(
    temp_db: Database,
    service: LibraryService,
    library_store: LibraryStore,
    content_store: ContentStore,
    tmp_path: Path,
) -> Make:
    async def made(hidden: str = "folder") -> Library:
        """A library folder of three files, each named by an act and by one press on them all: one
        shared with a guest, and one in an admin's Hidden, itself or by its folder."""
        admin, other, guest = [
            await create_user(temp_db, role) for role in (Role.ADMIN, Role.ADMIN, Role.GUEST)
        ]
        await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
        (tmp_path / "coast").mkdir()
        root = await library_store.create_root(name="Coast", abs_path=tmp_path / "coast")
        files, by = {name: new_id() for name in NAMES}, Actor.user(admin.id)
        async with temp_db.write() as connection:
            await connection.execute(SITE)
            await connection.execute(USERNAME)
            for name, file in files.items():
                await connection.execute(
                    "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
                    " VALUES (?, ?, 'image', ?, ?)",
                    (file, name, f"{name}.jpg", int(time.time())),
                )
                await connection.execute(
                    "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, 'u-one')",
                    (file,),
                )
                of = Subject(kind="asset", id=file, name=f"{name}.jpg")
                await record_event(connection, actor=by, verb="edited", subject=of)
            press = await record_press(
                connection,
                actor=by,
                verb="linked",
                files=list(files.values()),
                object=Object(kind="tag", id="t-one", name="Dusk"),
            )
        library = Library(
            *(temp_db, service, content_store, admin, other, guest, root, files, {}, press)
        )
        await library.place(root)
        things = {"asset": files[HELD], "folder": library.folders[HELD]}
        await hide(temp_db, hidden, things[hidden], admin.id)
        await temp_db.execute(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
            " VALUES (?, 'item', ?, ?, 'share', 0)",
            (new_id(), files[SHARED], guest.id),
        )
        return library

    return made


@pytest.mark.parametrize("hidden", ["asset", "folder"])
async def test_an_admin_is_told_of_a_removed_folders_files_as_before(
    make: Make, hidden: str
) -> None:
    library = await make(hidden)
    opened = replace(library.admin, show_hidden=True)

    async def as_before() -> None:
        assert await library.named(library.admin) == [SHARED, PLAIN]
        assert await library.named(opened) == list(NAMES)
        assert await library.named(library.other) == list(NAMES)
        assert await library.counted(library.admin) == (3, 2)
        assert await library.counted(library.other) == (3, 3)
        for viewer, whole, held in ((library.admin, 3, 1), (library.other, 3, 0)):
            (row,) = await rows_of(
                "files_added:site",
                library.db.fetch_all,
                {"user": viewer.id, "start": 0, "end": int(time.time()) + 60},
            )
            assert (row["key"], row["whole"], row["hidden"]) == ("w-one", whole, held)
        assert await held_among(library.db, list(library.files.values())) == {library.admin.id: 1}

    await as_before()
    await library.removed(library.root)
    await as_before()
    await library.cleared()
    await as_before()
    assert await library.counted(library.admin, "files_removed") == (3, 2)
    assert await library.counted(library.other, "files_removed") == (3, 3)


async def test_a_guest_is_told_of_no_file_of_a_removed_folder(make: Make) -> None:
    """Shown to them or not, as of a file deleted."""
    library = await make()
    assert await library.named(library.guest) == [SHARED]
    assert await library.counted(library.guest) == (1, 1)
    for step in (library.removed(library.root), library.cleared()):
        await step
        for viewer in (library.guest, replace(library.guest, show_hidden=True)):
            assert await library.named(viewer) == []
        assert await library.counted(library.guest) == (0, 0)


async def test_a_folder_added_again_and_removed_again_keeps_what_was_true_last(make: Make) -> None:
    """What held a file as its first library folder went says nothing once the file is shown."""
    library = await make()
    await library.removed(library.root)
    again = await library.added_again()
    assert await library.named(library.guest) == [SHARED]
    # The hide on the folder that went is the file's own now, until a person shows the file.
    assert await library.named(library.admin) == [SHARED, PLAIN]
    await hide(library.db, "asset", library.files[HELD], library.admin.id, hidden=False)
    # And its folder, hidden again on the row made at the same place.
    await hide(library.db, "folder", library.folders[HELD], library.admin.id, hidden=False)
    assert await library.named(library.admin) == list(NAMES)
    await hide(library.db, "asset", library.files[PLAIN], library.admin.id)
    await library.removed(again)
    assert await library.named(library.admin) == [SHARED, HELD]
    await library.cleared()
    assert await library.named(library.admin) == [SHARED, HELD]
    assert await library.counted(library.admin) == (3, 2)


async def test_a_file_nobody_can_say_was_shown_is_held_from_an_admin_with_a_pin(make: Make) -> None:
    """One whose library folder went before whose Hidden held it was kept."""
    library = await make()
    await library.removed(library.root)
    await library.db.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held)"
        " SELECT id, 'asset', ?, 0, pin_hash IS NOT NULL FROM users",
        (library.files[PLAIN],),
    )
    assert await library.named(library.admin) == [SHARED]
    assert await library.named(library.other) == list(NAMES)


async def test_a_file_with_no_place_has_no_page_to_go_to(make: Make) -> None:
    library = await make()
    file = library.files[PLAIN]
    assert await subjects_present(library.db, {"asset": [file]}) == {("asset", file): file}
    await library.removed(library.root)
    assert await subjects_present(library.db, {"asset": [file]}) == {}
