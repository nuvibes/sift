# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every way a file leaves keeps who could see it then and whose Hidden held it, read while it still
had a location to be hidden by, and History names it no more than it did."""

from __future__ import annotations

import errno
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Role, Viewer
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.sentences import feed_line, mention, text_of
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.delete import service
from sift.slices.delete.refusals import DeleteRefused
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import Library
from sift.testing.fixtures import create_user, hide

pytestmark = pytest.mark.anyio

FOLDER = "Low Tide"
WAYS = ("one, sift", "one, disk", "many, sift", "many, disk", "folder")


async def _went(deleter: Deleter, way: str, asset_id: str, folder_id: str, viewer: Viewer) -> None:
    """The file leaves by `way`, by an admin with Hidden open."""
    actor = replace(viewer, show_hidden=True)
    if way == "folder":
        await deleter.remove_folder(folder_id, actor=actor)
        return
    how, mode = way.split(", ")
    if how == "one":
        await deleter.remove(asset_id, mode=mode, actor=actor)  # type: ignore[arg-type]
    else:
        await deleter.remove_many([asset_id], mode=mode, actor=actor)  # type: ignore[arg-type]


async def _kept(database: Database, asset_id: str) -> tuple[int, dict[str, int]]:
    row = await database.fetch_one(
        "SELECT viewers_known FROM file_departures WHERE asset_id = ?", (asset_id,)
    )
    assert row is not None
    seen = await database.fetch_all(
        "SELECT user_id, concealed FROM file_departure_viewers WHERE asset_id = ?", (asset_id,)
    )
    return int(row["viewers_known"]), {str(one["user_id"]): int(one["concealed"]) for one in seen}


@pytest.mark.parametrize(
    ("way", "held", "copies"),
    [
        *((way, held, 1) for way in WAYS for held in ("folder", None)),
        *((way, "asset", 2) for way in WAYS),
        ("one, disk", "person", 1),
    ],
)
async def test_whose_hidden_held_a_file_is_kept_as_it_goes(
    deleter: Deleter,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    guest: Viewer,
    temp_db: Database,
    way: str,
    held: str | None,
    copies: int,
) -> None:
    await create_user(temp_db, Role.GUEST)
    folder = await deleter._library.upsert_folder(managed.root.id, FOLDER)
    for n in range(copies):
        added = await add_file(managed, f"{FOLDER}/{n}-sandbar.mp4", folder_id=folder.id)
    asset_id, person = added.asset.id, new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Neve Alder', 0)", (person,)
    )
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person)
    )
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'folder', ?, ?, 'share', 0)",
        (new_id(), folder.id, guest.id),
    )
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    if held is not None:
        things = {"asset": asset_id, "folder": folder.id, "person": person}
        await hide(temp_db, held, things[held], admin.id)

    await _went(deleter, way, asset_id, folder.id, admin)

    # Where it stays on the disk, Skipped knows which file it was.
    left = await temp_db.fetch_all("SELECT asset_id FROM scan_rejections")
    assert [row["asset_id"] for row in left] == ([asset_id] * copies if "sift" in way else [])
    # The guest was shown the file and hid nothing; the User it was never shared with has no row.
    assert await _kept(temp_db, asset_id) == (1, {admin.id: int(held is not None), guest.id: 0})
    opened = replace(admin, show_hidden=True)
    assert "sandbar" in repr(await presses_recent(temp_db, opened))
    lines, total = await presses_recent(temp_db, admin)
    assert ("sandbar" in repr(lines), len(lines)) == (held is None, total)


@pytest.mark.parametrize("hidden", ["folder", "root", None])
async def test_a_file_cleared_after_its_library_folder_went_is_held_from_whose_hidden_held_it(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    library_store: LibraryStore,
    content_store: ContentStore,
    temp_db: Database,
    hidden: str | None,
) -> None:
    """It leaves everybody's sight as it loses its last place, and its record goes much later."""
    folder = await library_store.upsert_folder(managed.root.id, FOLDER)
    added = await add_file(managed, f"{FOLDER}/sandbar.mp4", folder_id=folder.id)
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    if hidden:
        place = folder.id if hidden == "folder" else managed.root.id
        await hide(temp_db, hidden, place, admin.id)
    async with temp_db.write() as connection:
        await record_event(
            connection,
            actor=Actor.user(admin.id),
            verb="edited",
            subject=Subject(kind="asset", id=added.asset.id, name="sandbar.mp4"),
        )

    await library_store.delete_root(managed.root.id, actor=Actor.user(admin.id))
    assert await content_store.remove_asset_if_unplaced(added.asset.id)

    # Who else was shown it is not known.
    assert await _kept(temp_db, added.asset.id) == (0, {admin.id: 1} if hidden else {})
    lines, total = await presses_recent(temp_db, admin)
    assert ("sandbar" in repr(lines), len(lines)) == (not hidden, total)
    lines, _ = await presses_recent(temp_db, replace(admin, show_hidden=True))
    assert "sandbar" in repr(lines)


@pytest.mark.parametrize("hidden", [True, False])
async def test_an_empty_folder_deleted_is_a_line_of_its_own(
    deleter: Deleter,
    managed: Library,
    library_store: LibraryStore,
    admin: Viewer,
    temp_db: Database,
    hidden: bool,
) -> None:
    (managed.path / "Coast" / FOLDER).mkdir(parents=True)
    await library_store.upsert_folder(managed.root.id, "Coast")
    folder = await library_store.upsert_folder(managed.root.id, f"Coast/{FOLDER}")
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    if hidden:
        await hide(temp_db, "folder", folder.id, admin.id)
    opened = replace(admin, show_hidden=True)

    await deleter.remove_folder(folder.id, actor=opened)

    assert not (managed.path / "Coast" / FOLDER).exists()
    lines, total = await presses_recent(temp_db, opened, verb="deleted")
    said = [
        feed_line(
            one.event.verb or "",
            by="You",
            subjects=[
                ("folder", mention(Subject("folder", sub.id, sub.name)))
                for sub in one.event.subjects
            ],
            payload=json.loads(one.event.payload or "{}"),
        )
        for one in lines
    ]
    assert [text_of(one.pieces) for one in said] == [
        f"You deleted the folder Coast/{FOLDER} from the disk"
    ]
    assert total == 1
    # Vault locked, a folder that was in Hidden is not named, as a file that was is not.
    locked, _ = await presses_recent(temp_db, admin, verb="deleted")
    assert (FOLDER in repr(locked)) is not hidden


async def test_a_folder_that_stayed_has_no_line_saying_it_went(
    deleter: Deleter,
    managed: Library,
    library_store: LibraryStore,
    admin: Viewer,
    temp_db: Database,
) -> None:
    (managed.path / FOLDER).mkdir()
    (managed.path / FOLDER / "notes.txt").write_text("not a file Sift keeps", encoding="utf-8")
    folder = await library_store.upsert_folder(managed.root.id, FOLDER)

    cleared = await deleter.remove_folder(folder.id, actor=admin)

    assert cleared.left_behind
    assert await presses_recent(temp_db, admin, verb="deleted") == ([], 0)


def _refuses(monkeypatch: pytest.MonkeyPatch, called: str, name: str) -> None:
    """The disk refuses to delete the file called `name`, through the service's `called`."""
    real = getattr(service, called)

    def delete(target: Path) -> None:
        if target.name == name:
            raise OSError(errno.EIO, "input/output error")
        real(target)

    monkeypatch.setattr(service, called, delete)


async def test_a_refused_copy_leaves_the_file_with_that_copy_alone(
    deleter: Deleter,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("a/clip.mp4", "b/kept.mp4"):
        added = await add_file(managed, name)
    _refuses(monkeypatch, "_unlink", "kept.mp4")
    with pytest.raises(OSError, match="input/output"):
        await deleter.remove(added.asset.id, mode="disk", actor=admin)
    left = await content_store.locations(added.asset.id)
    assert [one.filename for one in left] == ["kept.mp4"]


async def test_a_folder_delete_the_disk_refuses_in_part_still_records_the_files_that_went(
    deleter: Deleter,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = await deleter._library.upsert_folder(managed.root.id, FOLDER)
    names: dict[str, str] = {}
    for name, source in (("reef.mp4", None), ("shoal.webm", "accepted.webm")):
        more = {"source": source} if source else {}
        added = await add_file(managed, f"{FOLDER}/{name}", folder_id=folder.id, **more)
        names[added.asset.id] = name
    first, second = sorted(names)
    _refuses(monkeypatch, "_unlink", names[second])
    with pytest.raises(DeleteRefused, match="couldn't delete the file from the disk"):
        await deleter.remove_folder(folder.id, actor=admin)
    assert await deleter.gone_of([first, second]) == [first]
    lines, _total = await presses_recent(temp_db, admin, verb="deleted")
    assert [one.id for line in lines for one in line.event.subjects if one.kind == "asset"] == [
        first
    ]


async def test_a_file_whose_last_copy_went_meanwhile_is_removed(
    deleter: Deleter,
    managed: Library,
    add_file: Callable[..., Any],
    library_store: LibraryStore,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await library_store.delete_root(managed.root.id, actor=Actor.user(admin.id))
    assert await deleter._let_go(added.asset.id, [])
    assert await deleter.gone_of([added.asset.id]) == [added.asset.id]
