# SPDX-License-Identifier: AGPL-3.0-or-later
"""Making, renaming and moving a folder, and telling Sift a library folder has moved.

Each is a write into somebody's library through the one door that decides whether Sift may change
files there, so most tests are about refusals. A rearranged folder keeps its id, and every write
announces itself to the other browsers.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import pytest

from sift.kernel import changes, lanes, library_write
from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.changes import About, ChangeBus
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore, Root, files_in_folders
from sift.kernel.content import library as library_module
from sift.kernel.content import schema as content_schema
from sift.kernel.db import Database, IntegrityError
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.library_write import LibraryWriteRefused, create_directory, move_directory
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.library_roots import jobs, moved_folders
from sift.slices.library_roots import service as service_module
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.walking import Walk
from sift.testing.fixtures import Actors

from .conftest import RecordingReindexer, draw
from .test_jobs import Context


@pytest.fixture
async def managed_root(library_store: LibraryStore, tmp_path: Path) -> Root:
    """A library Sift was handed read-write, which is what any of this needs."""
    directory = tmp_path / "managed"
    directory.mkdir()
    return await library_store.create_root(name="Managed", abs_path=directory)


async def _scan(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


# --- making one ----------------------------------------------------------------------------------


async def test_a_folder_is_made_on_the_disk_and_in_the_tree(
    managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """Both, in that order, and the row is written straight away.

    A folder somebody made in order to download into it is no use to them at the next walk of their
    library, which is when a row would otherwise appear.
    """
    top = await library_store.root_folder(managed_root.id)
    assert top is not None

    made = await service.create_folder(parent_id=top.id, name="Holidays")

    assert (Path(managed_root.abs_path) / "Holidays").is_dir()
    assert made.rel_path == "Holidays"
    assert await library_store.folder_at(managed_root.id, "Holidays") is not None


async def test_a_folder_is_refused_in_a_library_the_filesystem_will_not_let_sift_write_in(
    root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The filesystem's answer is the whole guard, asked before anything is made."""
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)
    top = await library_store.root_folder(root.id)
    assert top is not None

    with pytest.raises(LibraryWriteRefused):
        await service.create_folder(parent_id=top.id, name="Holidays")

    assert not (Path(root.abs_path) / "Holidays").exists()


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "sub/folder",
        "sub\\folder",
        "..",
        "   ",
        "CON",
        "trailing.",
    ],
)
async def test_a_name_that_is_not_a_name_is_refused(
    name: str, managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """A text box is what stands in front of the rest of the disk.

    A separator makes it a path rather than a name and `..` walks out of the folder the permission
    was resolved against. The last two are Windows: a reserved name cannot be created at all, and a
    trailing dot is silently dropped, so what gets made is not what was asked for, and the row
    Sift writes then names something that is not there.
    """
    top = await library_store.root_folder(managed_root.id)
    assert top is not None

    with pytest.raises(LibraryWriteRefused):
        await service.create_folder(parent_id=top.id, name=name)


async def test_a_name_already_taken_is_refused_rather_than_handed_back(
    managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """Making a folder that is already there is not the operation somebody asked for, and answering
    as though it worked is how two people end up believing they each made it."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    await service.create_folder(parent_id=top.id, name="Holidays")

    # The sentence, not the operating system's "File exists".
    with pytest.raises(
        LibraryWriteRefused, match=r'" already exists in that folder\. Choose a different name\.'
    ):
        await service.create_folder(parent_id=top.id, name="Holidays")


# --- rearranging one -----------------------------------------------------------------------------


async def test_renaming_a_folder_keeps_it_the_same_folder(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    access: Repository,
    actors: Actors,
) -> None:
    """The point of doing it here rather than in a file manager: nothing has to be recognised."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")
    await access.grant(ObjectType.FOLDER, made.id, actors.guest.id, Effect.SHARE)

    moved = await service.move_folder(
        folder_id=made.id, parent_id=None, name="Trips", actor=Actor.sift("folder")
    )

    assert moved.id == made.id
    assert moved.rel_path == "Trips"
    assert (Path(managed_root.abs_path) / "Trips").is_dir()
    assert not (Path(managed_root.abs_path) / "Holidays").exists()
    kept = await access.grants_on(ObjectType.FOLDER, moved.id)
    assert [one.subject_user_id for one in kept] == [actors.guest.id]


async def test_moving_a_folder_takes_its_files_and_its_children(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    context_for: Context,
    settings: Settings,
    reindexer: RecordingReindexer,
) -> None:
    """One act on the disk and one rewrite of the rows, for everything underneath."""
    draw(Path(managed_root.abs_path) / "shoot" / "inner" / "a.png", "testsrc2=size=64x48:rate=1")
    await _scan(context_for, managed_root, settings, service, reindexer)
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    holder = await service.create_folder(parent_id=top.id, name="Archive")
    shoot = await library_store.folder_at(managed_root.id, "shoot")
    assert shoot is not None

    await service.move_folder(
        folder_id=shoot.id, parent_id=holder.id, name=None, actor=Actor.sift("folder")
    )

    inner = await library_store.folder_at(managed_root.id, "Archive/shoot/inner")
    assert inner is not None
    assert (Path(managed_root.abs_path) / "Archive" / "shoot" / "inner" / "a.png").is_file()
    located = await library_store.locations_in_folder(inner.id)
    assert [one.rel_path for one in located] == ["Archive/shoot/inner/a.png"]


async def test_a_folder_row_forgotten_and_made_again_takes_back_its_files(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    temp_db: Database,
    context_for: Context,
    settings: Settings,
    reindexer: RecordingReindexer,
) -> None:
    """A rescan that records a folder row again gives it back the unchanged files lying in it,
    whose locations lost their folder when the old row went and are never rewritten."""
    draw(Path(managed_root.abs_path) / "shoot" / "a.png", "testsrc2=size=64x48:rate=1")
    draw(Path(managed_root.abs_path) / "shoot" / "deeper" / "b.png", "testsrc2=size=64x48:rate=1")
    await _scan(context_for, managed_root, settings, service, reindexer)
    await service.remove_folder(root_id=managed_root.id, rel_path="shoot")
    assert await library_store.folder_at(managed_root.id, "shoot") is None

    await _scan(context_for, managed_root, settings, service, reindexer)
    await files_in_folders.relink_settled(temp_db)

    again = await library_store.folder_at(managed_root.id, "shoot")
    assert again is not None
    located = await library_store.locations_in_folder(again.id)
    assert [one.rel_path for one in located] == ["shoot/a.png"], (
        "a file whose folder row was made again must be found in it, or no folder lists it"
    )
    deeper = await library_store.folder_at(managed_root.id, "shoot/deeper")
    assert deeper is not None
    assert [one.rel_path for one in await library_store.locations_in_folder(deeper.id)] == [
        "shoot/deeper/b.png"
    ], "a file in a folder below is that folder's, never the one above"


async def test_a_folder_cannot_be_moved_inside_itself(
    managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """The filesystem either refuses this confusingly or, on some of them, makes a tree with no
    bottom. Refused here, in a sentence."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    outer = await service.create_folder(parent_id=top.id, name="Outer")
    inner = await service.create_folder(parent_id=outer.id, name="Inner")

    with pytest.raises(LibraryWriteRefused, match=r"You can't move a folder into itself\."):
        await service.move_folder(
            folder_id=outer.id, parent_id=inner.id, name=None, actor=Actor.sift("folder")
        )


async def test_a_folder_cannot_be_moved_into_another_library(
    managed_root: Root,
    root: Root,
    service: LibraryService,
    library_store: LibraryStore,
) -> None:
    """Two libraries can have different permissions, so a folder crossing between them is a folder
    whose files change what may be seen of them. That is a different operation and not this one."""
    top = await library_store.root_folder(managed_root.id)
    other = await library_store.root_folder(root.id)
    assert top is not None and other is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")

    with pytest.raises(LibraryWriteRefused):
        await service.move_folder(
            folder_id=made.id, parent_id=other.id, name=None, actor=Actor.sift("folder")
        )


async def test_the_library_folder_itself_is_not_moved_this_way(
    managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """It is not a folder inside a library, it IS the library, and moving it is the operation with
    every check adding one has."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None

    with pytest.raises(LibraryWriteRefused, match="whole library folder"):
        await service.move_folder(
            folder_id=top.id, parent_id=None, name="Something", actor=Actor.sift("folder")
        )


# --- a library folder that moved -----------------------------------------------------------------


async def test_a_library_told_where_it_moved_keeps_everything_under_it(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    context_for: Context,
    settings: Settings,
    reindexer: RecordingReindexer,
    access: Repository,
    actors: Actors,
    tmp_path: Path,
) -> None:
    """The one case a walk cannot recognise, because Sift is not looking anywhere near the new name.

    Nothing under it is re-read: every file is recorded relative to its library folder, so one
    stored path changes and the whole library is correct again. Removing it and adding it back
    recovers the files by their digests and drops every grant on every folder, deliberately.
    """
    draw(Path(managed_root.abs_path) / "shoot" / "a.png", "testsrc2=size=64x48:rate=1")
    await _scan(context_for, managed_root, settings, service, reindexer)
    shoot = await library_store.folder_at(managed_root.id, "shoot")
    assert shoot is not None
    await access.grant(ObjectType.FOLDER, shoot.id, actors.guest.id, Effect.SHARE)

    moved_to = tmp_path / "somewhere-else"
    Path(managed_root.abs_path).rename(moved_to)
    repointed = await library_store.repoint_root(managed_root.id, moved_to)

    assert repointed is not None
    assert repointed.abs_path == str(moved_to)
    assert repointed.name == "somewhere-else"
    still = await library_store.folder_at(managed_root.id, "shoot")
    assert still is not None
    assert still.id == shoot.id
    kept = await access.grants_on(ObjectType.FOLDER, still.id)
    assert [one.subject_user_id for one in kept] == [actors.guest.id]


async def test_a_library_cannot_be_moved_on_top_of_another_one(
    managed_root: Root, root: Root, library_store: LibraryStore
) -> None:
    """Every refusal adding a library has, again. Otherwise this is a second way in that skips
    them all, and two libraries holding one folder have two answers to who may see it."""
    from sift.kernel.content import RootOverlap

    with pytest.raises(RootOverlap):
        await library_store.repoint_root(managed_root.id, Path(root.abs_path))


async def test_a_library_can_be_told_it_moved_even_while_its_old_path_is_gone(
    managed_root: Root, library_store: LibraryStore, tmp_path: Path
) -> None:
    """The overlap check skips this library's own row, and that is the case it is for.

    A library being told where it now is will almost always still be recorded at a path that has
    stopped existing. Compared against itself, the operation would be impossible exactly when it is
    needed.
    """
    moved_to = tmp_path / "elsewhere"
    Path(managed_root.abs_path).rename(moved_to)

    repointed = await library_store.repoint_root(managed_root.id, moved_to)

    assert repointed is not None
    assert repointed.abs_path == str(moved_to)


async def test_rearranging_is_refused_in_a_library_the_filesystem_will_not_let_sift_write_in(
    root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    context_for: Context,
    settings: Settings,
    reindexer: RecordingReindexer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Moving a folder asks the filesystem the same question making one does, per folder."""
    draw(Path(root.abs_path) / "shoot" / "a.png", "testsrc2=size=64x48:rate=1")
    await _scan(context_for, root, settings, service, reindexer)
    shoot = await library_store.folder_at(root.id, "shoot")
    assert shoot is not None
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)

    with pytest.raises(
        LibraryWriteRefused, match="Sift doesn't have permission to change files in this folder, so"
    ):
        await service.move_folder(
            folder_id=shoot.id, parent_id=None, name="Trips", actor=Actor.sift("folder")
        )

    assert (Path(root.abs_path) / "shoot").is_dir()


async def test_a_library_told_it_moved_to_where_it_already_is_is_not_refused(
    managed_root: Root, library_store: LibraryStore
) -> None:
    """Somebody pressing "it moved" and picking the folder it is already in has said something true.

    The overlap rule compares this library against every other one; compared against itself it would
    always match, and the answer would be a sentence saying the folder is already part of the
    library somebody is looking at.
    """
    repointed = await library_store.repoint_root(managed_root.id, Path(managed_root.abs_path))

    assert repointed is not None
    assert repointed.abs_path == managed_root.abs_path


@pytest.mark.parametrize("name", ["sub/folder", "..", "CON", "trailing.", "   "])
async def test_a_rename_to_something_that_is_not_a_name_is_refused_as_a_sentence(
    name: str, managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """The same rule making one applies to renaming one, and it has to arrive the same way.

    The check is the kernel's and raises the kernel's own refusal; left unconverted it would reach
    the route as something it does not catch, so a name with a slash in it would come back as a 500
    and the dialog somebody typed it in would have nothing to draw. What they must get is the
    sentence.
    """
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")

    with pytest.raises(LibraryWriteRefused):
        await service.move_folder(
            folder_id=made.id, parent_id=None, name=name, actor=Actor.sift("folder")
        )

    assert (Path(managed_root.abs_path) / "Holidays").is_dir()


# --- and the windows that did not do it -----------------------------------------------------------


@pytest.fixture
def told() -> Iterator[ChangeBus]:
    """A bus of this test's own, so what a write announced can be read back.

    Cleared afterwards rather than left. The listener is one per process, set by the application at
    start-up, and a bus left behind here would go on collecting what every later test announced.
    """
    bus = ChangeBus()
    changes.listens(bus)
    yield bus
    changes.listens(None)


#: Any id at all. What these writes reach is every admin, as a reach settled at the moment of
#: sending, so what has to exist for one to arrive is an open connection rather than a named user.
ANOTHER_WINDOW = "01HX00000000000000000WIN1"


async def test_making_a_folder_tells_a_window_that_did_not_make_it(
    managed_root: Root, service: LibraryService, library_store: LibraryStore, told: ChangeBus
) -> None:
    """The browser that did the writing re-reads by itself. Every other one is told, or it is wrong.

    Without this the second browser shows the list from before the folder existed until something
    else happens to make it read again, and there is no symptom: the write is correct, the row is
    right, and the screen is simply old.
    """
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    waiting = told.subscribe(ANOTHER_WINDOW)

    await service.create_folder(parent_id=top.id, name="Holidays")

    assert waiting.take(as_admin=True).about == (About.LIBRARY,)


async def test_rearranging_a_folder_tells_them_too(
    managed_root: Root, service: LibraryService, library_store: LibraryStore, told: ChangeBus
) -> None:
    """Subscribed after the folder is made, so what is read back is the move and nothing else."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")
    waiting = told.subscribe(ANOTHER_WINDOW)

    await service.move_folder(
        folder_id=made.id, parent_id=None, name="Trips", actor=Actor.sift("folder")
    )

    # The folder tree on the library bell, and the files under it on the arrivals bell.
    assert set(waiting.take(as_admin=True).about) == {About.ARRIVALS, About.LIBRARY}


async def test_adding_a_library_tells_them_too(
    service: LibraryService, tmp_path: Path, told: ChangeBus
) -> None:
    """The largest of the three: a library appearing is a row on every admin's library screen."""
    directory = tmp_path / "another"
    directory.mkdir()
    waiting = told.subscribe(ANOTHER_WINDOW)

    await service.add_root(abs_path=directory)

    assert waiting.take(as_admin=True).about == (About.LIBRARY,)


async def test_telling_sift_a_library_moved_tells_them_too(
    managed_root: Root, service: LibraryService, tmp_path: Path, told: ChangeBus
) -> None:
    """Every admin's library list shows where a folder is. Re-pointed without a word, every screen
    but the one that did it would go on showing the old place, and a root that does not exist
    moves nothing and says nothing."""
    moved = tmp_path / "moved"
    Path(managed_root.abs_path).rename(moved)
    waiting = told.subscribe(ANOTHER_WINDOW)

    assert await service.repoint_root(GONE, moved) is None
    assert waiting.take(as_admin=True).about == ()

    root = await service.repoint_root(managed_root.id, moved)

    assert root is not None and Path(root.abs_path) == moved.resolve()
    assert waiting.take(as_admin=True).about == (About.LIBRARY,)


async def test_a_window_that_is_not_an_admins_is_told_none_of_it(
    managed_root: Root, service: LibraryService, library_store: LibraryStore, told: ChangeBus
) -> None:
    """These are admin-only decisions about somebody's library, and the reach has to match.

    The role is applied when the message is sent rather than when it is published, so this is the
    same subscription as the test above reading itself back as what it is. A guest told to re-read
    a screen it may not open would be a request that can only be refused.
    """
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    waiting = told.subscribe(ANOTHER_WINDOW)

    await service.create_folder(parent_id=top.id, name="Holidays")

    assert waiting.take(as_admin=False).about == ()


# --- the refusals, and the two that are not refusals at all ---------------------------------------
#
# Each refusal is a sentence somebody reads, never the operating system's own words.

GONE = "01HX000000000000000000GONE"


async def test_making_a_folder_under_one_that_has_gone_is_refused(
    managed_root: Root, service: LibraryService
) -> None:
    """Well-formed and not there. Somebody else removed it while this screen was open."""
    with pytest.raises(LibraryWriteRefused, match=r"That folder doesn't exist anymore\."):
        await service.create_folder(parent_id=GONE, name="Holidays")


async def test_rearranging_a_folder_that_has_gone_is_refused(
    managed_root: Root, service: LibraryService
) -> None:
    with pytest.raises(LibraryWriteRefused, match=r"That folder doesn't exist anymore\."):
        await service.move_folder(
            folder_id=GONE, parent_id=None, name="Anything", actor=Actor.sift("folder")
        )


async def test_renaming_a_folder_to_the_name_it_already_has_does_nothing_and_is_not_an_error(
    managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """Somebody opening the rename box and pressing Rename without typing.

    Refusing would be a sentence about a mistake nobody made, and going through with it would ask
    the filesystem to move a folder on top of itself. The row comes back unchanged.
    """
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")

    same = await service.move_folder(
        folder_id=made.id, parent_id=None, name="Holidays", actor=Actor.sift("folder")
    )

    assert same.id == made.id
    assert same.rel_path == "Holidays"
    assert (Path(managed_root.abs_path) / "Holidays").is_dir()


async def test_a_move_the_rows_refuse_is_put_back_on_the_disk(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The disk is changed first, so a move the rows cannot record is undone there: the disk and
    the tree go on agreeing, and the sentence says so."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")

    async def records_nothing(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(library_store, "move_folder", records_nothing)

    with pytest.raises(
        LibraryWriteRefused,
        match=r"Sift couldn't save the move, so it moved the folder back\. Scan this library folder again\.",
    ):
        await service.move_folder(
            folder_id=made.id, parent_id=None, name="Trips", actor=Actor.sift("folder")
        )
    assert (Path(managed_root.abs_path) / "Holidays").is_dir()
    assert not (Path(managed_root.abs_path) / "Trips").exists()


async def test_a_file_already_recorded_at_the_new_path_puts_the_move_back(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A location an earlier walk left at the new path fails the rows' unique key: a refusal in
    words with the folder where it was, never a server error over a disk the tree disagrees with."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")

    async def collides(*_args: object, **_kwargs: object) -> None:
        raise IntegrityError("UNIQUE constraint failed: asset_locations.root_id")

    monkeypatch.setattr(library_store, "move_folder", collides)

    with pytest.raises(
        LibraryWriteRefused,
        match=r"Sift couldn't save the move, so it moved the folder back\. Scan this library folder again\.",
    ):
        await service.move_folder(
            folder_id=made.id, parent_id=None, name="Trips", actor=Actor.sift("folder")
        )
    assert (Path(managed_root.abs_path) / "Holidays").is_dir()


async def test_a_move_that_cannot_be_put_back_says_to_rescan(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Half done is said as half done: the folder really moved and the library still says otherwise."""
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")

    async def records_nothing(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(library_store, "move_folder", records_nothing)
    real = move_directory
    moves: list[Path] = []

    async def once(source: Path, destination: Path, _let_go: object = None) -> None:

        moves.append(destination)
        if len(moves) > 1:
            raise LibraryWriteRefused("held open")
        await real(source, destination)

    monkeypatch.setattr(service_module, "move_directory", once)

    with pytest.raises(
        LibraryWriteRefused,
        match=r"Sift moved the folder but couldn't save its new location\. Scan this library folder again\.",
    ):
        await service.move_folder(
            folder_id=made.id, parent_id=None, name="Trips", actor=Actor.sift("folder")
        )
    assert (Path(managed_root.abs_path) / "Trips").is_dir()


@pytest.mark.parametrize("press", ["create", "place", "move"])
async def test_a_folder_change_on_a_drive_that_stopped_answering_is_refused(
    managed_root: Root,
    service: LibraryService,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
    press: str,
) -> None:
    """Finding where the folder is asks the drive before the change does, and is given up too."""
    base = Path(managed_root.abs_path)
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    made = await service.create_folder(parent_id=top.id, name="Holidays")
    disk = SilentDisk(monkeypatch, library=base)
    presses: dict[str, Callable[[], Awaitable[object]]] = {
        "create": lambda: service.create_folder(parent_id=top.id, name="Trips"),
        "place": lambda: service.place_folder(parent_id=top.id, name="Trips"),
        "move": lambda: service.move_folder(
            folder_id=made.id, parent_id=None, name="Trips", actor=Actor.sift("folder")
        ),
    }
    disk.hangs(service_module, "confine", about=base)
    try:
        with pytest.raises(LibraryWriteRefused) as refused:
            await presses[press]()
        assert str(refused.value) == NOT_ANSWERING
        assert lanes.stuck() == {"library": 1}
    finally:
        await disk.answers()
    assert [one.name for one in base.iterdir()] == ["Holidays"]


async def test_removing_a_folder_that_is_already_gone_is_not_a_failure(
    managed_root: Root, service: LibraryService
) -> None:
    """An ancestor was removed first and took this one with it by cascade. The outcome asked for is
    the outcome there is, so the answer says nothing happened rather than that something failed."""
    assert await service.remove_folder(root_id=managed_root.id, rel_path="never/existed") is False


async def test_removing_a_folder_forgets_what_was_granted_on_everything_inside_it(
    managed_root: Root, service: LibraryService, library_store: LibraryStore
) -> None:
    """A grant names an id, and an id is not a promise never to be reused.

    Left behind, a grant on a folder inside the one being removed is a permission waiting for
    whatever gets that id next, so the tree is walked and each one dropped, rather than relying on
    a foreign key that does not reach these rows.
    """
    top = await library_store.root_folder(managed_root.id)
    assert top is not None
    outer = await service.create_folder(parent_id=top.id, name="Holidays")
    inner = await service.create_folder(parent_id=outer.id, name="2024")

    assert await service.remove_folder(root_id=managed_root.id, rel_path="Holidays") is True
    assert await library_store.get_folder(inner.id) is None
    assert await library_store.get_folder(outer.id) is None


# --- the write door's own refusals ----------------------------------------------------------------
#
#
# Driven directly: the service settles a same-name rename before the filesystem is asked.


async def test_moving_a_folder_to_where_it_already_is_asks_the_filesystem_for_nothing(
    managed_root: Root,
) -> None:
    """Renaming a directory onto itself is not something to hand to a filesystem: some refuse it,
    and the ones that do not have no work to do either."""
    here = Path(managed_root.abs_path) / "Holidays"
    here.mkdir()

    await move_directory(here, here)

    assert here.is_dir()


async def test_moving_a_folder_onto_something_already_there_is_refused_by_name(
    managed_root: Root,
) -> None:
    """The check is for the SENTENCE. `rename` refuses rather than overwrites, so nothing is lost
    either way, but its refusal does not say what is already sitting there."""
    base = Path(managed_root.abs_path)
    (base / "Holidays").mkdir()
    (base / "Trips").mkdir()

    with pytest.raises(LibraryWriteRefused, match='named "Trips" already exists in that folder'):
        await move_directory(base / "Holidays", base / "Trips")


async def test_a_folder_the_filesystem_will_not_make_is_reported_in_words(
    managed_root: Root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk, a name the filesystem will not take, a folder that went read-only in between.
    Whatever it was, the person asking gets the reason rather than a traceback."""

    def refuses(*_args: object, **_kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "mkdir", refuses)

    with pytest.raises(LibraryWriteRefused, match="because the disk is full"):
        await create_directory(Path(managed_root.abs_path), "Holidays")


async def test_a_folder_the_filesystem_will_not_move_is_reported_in_words(
    managed_root: Root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same for the other verb, and it is the likelier of the two: a folder somebody has open
    in another window cannot be renamed on Windows at all."""
    base = Path(managed_root.abs_path)
    (base / "Holidays").mkdir()

    def refuses(*_args: object, **_kwargs: object) -> None:
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(os, "rename", refuses)

    with pytest.raises(
        LibraryWriteRefused,
        match="because Sift doesn't have permission to change the folder, or another app is using the file",
    ):
        await move_directory(base / "Holidays", base / "Trips")


def _held(tries: list[str], *, free_after: int | None) -> Callable[[str, str], None]:
    """A rename Windows refuses while a file in the folder is open, until `free_after` tries."""
    real = os.rename

    def rename(source: str, destination: str) -> None:
        tries.append(source)
        if free_after is None or len(tries) <= free_after:
            refused = PermissionError(13, "Access is denied")
            refused.winerror = 5
            raise refused
        real(source, destination)

    return rename


async def test_a_folder_held_for_a_moment_is_moved_once_it_is_free(
    managed_root: Root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sift's own tasks open the files just imported, and Windows renames no folder meanwhile."""
    base = Path(managed_root.abs_path)
    (base / "Holidays").mkdir()
    tries: list[str] = []
    monkeypatch.setattr(os, "rename", _held(tries, free_after=2))
    monkeypatch.setattr(library_write, "HELD_TRY_SECONDS", 0.0)

    await move_directory(base / "Holidays", base / "Trips")

    assert len(tries) == 3
    assert (base / "Trips").is_dir()


async def test_a_folder_still_held_after_the_wait_is_refused_with_what_to_do(
    managed_root: Root, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wait ends: somebody else's program can hold a file for as long as it likes."""
    base = Path(managed_root.abs_path)
    (base / "Holidays").mkdir()
    tries: list[str] = []
    monkeypatch.setattr(os, "rename", _held(tries, free_after=None))
    monkeypatch.setattr(library_write, "HELD_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(library_write, "HELD_TRY_SECONDS", 0.01)

    with pytest.raises(
        LibraryWriteRefused,
        match="because Sift doesn't have permission to change the folder, or another app is using the file",
    ):
        await move_directory(base / "Holidays", base / "Trips")

    assert len(tries) > 1


async def test_a_wait_called_off_between_two_tries_makes_no_more() -> None:
    """Whoever waits is asked again after each pause, so a cancel is not kept waiting for a try."""
    tries: list[int] = []
    asked = iter([True, False])

    async def still_held() -> bool:
        tries.append(1)
        return False

    done = await library_write.until_free(still_held, seconds=60.0, going_on=lambda: next(asked))

    assert (done, len(tries)) == (False, 1)


async def test_a_move_refused_for_another_reason_is_not_tried_again(
    managed_root: Root, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = Path(managed_root.abs_path)
    (base / "Holidays").mkdir()
    tries: list[str] = []

    def full(source: str, _destination: str) -> None:
        tries.append(source)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "rename", full)

    with pytest.raises(LibraryWriteRefused, match="because the disk is full"):
        await move_directory(base / "Holidays", base / "Trips")

    assert len(tries) == 1


# --- every file in the folder its path names ------------------------------------------------------

_ASSET = (
    "INSERT INTO assets (id, identity, identity_version, media_type, size_bytes,"
    " original_filename, filename_sort, added_at) VALUES (?, ?, 1, 'image', 1, ?, ?, 0)"
)
_LOCATION = (
    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename, status,"
    " first_seen_at, last_seen_at, archive_rel_path, member_path)"
    " VALUES (?, ?, ?, NULL, ?, ?, ?, 0, 0, ?, ?)"
)
_FOLDER_OF = "SELECT folder_id FROM asset_locations WHERE id = ?"


async def _place(
    database: Database,
    root: Root,
    rel_path: str,
    *,
    status: str = "present",
    archive: str | None = None,
) -> str:
    """A file at a path with no folder given, the way a writer that forgot one leaves it."""
    asset, location = new_id(), new_id()
    name = rel_path.rsplit("/", 1)[-1]
    member = None if archive is None else rel_path[len(archive) + 1 :]
    async with database.write() as connection:
        await connection.execute(_ASSET, (asset, asset, name, name))
        await connection.execute(
            _LOCATION, (location, asset, root.id, rel_path, name, status, archive, member)
        )
    return location


async def _folder_of(database: Database, location: str) -> str | None:
    row = await database.fetch_one(_FOLDER_OF, (location,))
    return None if row is None else row["folder_id"]


async def _folderless(database: Database) -> int:
    async with database.write() as connection:
        return await files_in_folders.folderless(connection)


async def test_a_file_that_comes_back_after_its_folder_was_made_again_is_in_it(
    managed_root: Root, temp_db: Database, library_store: LibraryStore
) -> None:
    """Missing when its folder row went, the row made again while it was still missing, then the
    file back: it must land in the new row, or the folder's wall stays empty for ever."""
    folder = await library_store.upsert_folder(managed_root.id, "shoot")
    location = await _place(temp_db, managed_root, "shoot/a.png")
    assert await _folder_of(temp_db, location) == folder.id
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE asset_locations SET status = 'missing' WHERE id = ?", (location,)
        )
    assert await library_store.remove_folder(folder.id)
    assert await _folder_of(temp_db, location) is None

    again = await library_store.upsert_folder(managed_root.id, "shoot")
    await files_in_folders.relink_settled(temp_db)
    assert await _folder_of(temp_db, location) == again.id, "taken back while still missing"


async def test_no_writer_can_leave_a_file_outside_the_folder_its_path_names(
    managed_root: Root, temp_db: Database, library_store: LibraryStore
) -> None:
    """Whatever the statement: a file added with no folder, a picture inside an archive (its
    folder is the archive's), a file at the top, a file moved or marked present with none."""
    top = await library_store.root_folder(managed_root.id)
    shoot = await library_store.upsert_folder(managed_root.id, "shoot")
    other = await library_store.upsert_folder(managed_root.id, "other")
    assert top is not None
    loose = await _place(temp_db, managed_root, "shoot/a.png")
    member = await _place(temp_db, managed_root, "shoot/set.zip/in/01.jpg", archive="shoot/set.zip")
    at_top = await _place(temp_db, managed_root, "top.png")
    assert await _folder_of(temp_db, loose) == shoot.id
    assert await _folder_of(temp_db, member) == shoot.id
    assert await _folder_of(temp_db, at_top) == top.id

    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE asset_locations SET rel_path = 'other/a.png', folder_id = NULL WHERE id = ?",
            (loose,),
        )
        await connection.execute(
            "UPDATE asset_locations SET folder_id = NULL, status = 'missing' WHERE id = ?",
            (at_top,),
        )
    assert await _folder_of(temp_db, loose) == other.id
    assert await _folder_of(temp_db, at_top) == top.id
    assert await _folderless(temp_db) == 0


async def test_a_file_whose_folder_is_not_recorded_stays_without_one(
    managed_root: Root, temp_db: Database
) -> None:
    """No row at the parent path: nothing to link, and nothing loops trying."""
    location = await _place(temp_db, managed_root, "nowhere/a.png")
    assert await _folder_of(temp_db, location) is None
    assert await _folderless(temp_db) == 0


async def test_files_left_outside_their_folders_before_the_triggers_are_linked_behind_the_start(
    managed_root: Root, temp_db: Database, library_store: LibraryStore
) -> None:
    """A library from before: the triggers gone, files without a folder. The boot puts the
    triggers back and the fill behind the start links every one, in pages."""
    shoot = await library_store.upsert_folder(managed_root.id, "shoot")
    async with temp_db.write() as connection:
        for name in content_schema.FOLDER_TRIGGERS:
            await connection.execute("DROP TRIGGER " + name)  # nosemgrep: sift-no-string-built-sql
    placed = [await _place(temp_db, managed_root, f"shoot/{n}.png") for n in range(5)]
    stray = await _place(temp_db, managed_root, "nowhere/a.png")
    assert await _folderless(temp_db) == 5

    async with temp_db.write() as connection:
        await files_in_folders.keep_files_in_their_folders(connection)
        await files_in_folders.keep_files_in_their_folders(connection)
        assert await files_in_folders.relink_page(connection, 0, 2) is not None
    await files_in_folders.relink_in_background(temp_db)

    assert [await _folder_of(temp_db, one) for one in placed] == [shoot.id] * 5
    assert await _folder_of(temp_db, stray) is None
    assert await _folderless(temp_db) == 0


async def test_a_relink_that_fails_is_left_for_the_next_start(
    temp_db: Database, library_store: LibraryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_args: object) -> None:
        raise RuntimeError("disk gone")

    monkeypatch.setattr(files_in_folders, "relink_page", broken)
    await files_in_folders.relink_in_background(temp_db)


def test_a_directory_that_would_not_list_keeps_every_folder_beneath_it() -> None:
    """The walk saw nothing under it, so nothing under it is judged gone: a share that stalled on
    one directory must not cost the folder rows below it, and the files their place."""
    walk = Walk(files=(), directories=("a", "c"), unlisted=("a",))
    recorded = ["a", "a/b", "a/b/deep", "ab", "c", "d"]
    assert moved_folders._standing(walk, "", recorded) == {"a", "a/b", "a/b/deep", "c"}
    assert moved_folders._standing(Walk(files=(), directories=("a",)), "", recorded) == {"a"}
    under = Walk(files=(), directories=("x",), unlisted=("x",))
    assert moved_folders._standing(under, "top/", ["top/x/y"]) == {"top/x", "top/x/y"}


async def test_a_library_from_before_gains_the_folder_triggers_in_its_step(
    temp_db: Database, library_store: LibraryStore
) -> None:
    async with temp_db.write() as connection:
        for name in content_schema.FOLDER_TRIGGERS:
            await connection.execute("DROP TRIGGER " + name)  # nosemgrep: sift-no-string-built-sql
        await content_schema.initialize_content(connection, on_disk=36)
        rows = await connection.execute_fetchall(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name IN (?, ?)",
            content_schema.FOLDER_TRIGGERS,
        )
    assert sorted(row[0] for row in rows) == sorted(content_schema.FOLDER_TRIGGERS)


async def test_a_folder_made_again_takes_its_files_behind_the_write_not_in_it(
    managed_root: Root,
    temp_db: Database,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The insert holds the writer for one row at any size; the files follow in paced pages,
    and asking for a folder that is already there owes nothing."""
    placed = [
        await _place(temp_db, managed_root, f"big/{n}.png", status="missing") for n in range(7)
    ]
    owed: list[files_in_folders.Scope] = []
    real = files_in_folders.relink_soon
    monkeypatch.setattr(library_module, "relink_soon", lambda _db, scope: owed.append(scope))

    folder = await library_store.upsert_folder(managed_root.id, "big")
    assert [await _folder_of(temp_db, one) for one in placed] == [None] * 7, "not in the insert"
    real(temp_db, owed[0])
    await files_in_folders.relink_settled(temp_db)
    assert [await _folder_of(temp_db, one) for one in placed] == [folder.id] * 7
    assert owed == [(managed_root.id, "big")]

    await library_store.upsert_folder(managed_root.id, "big")
    assert owed == [(managed_root.id, "big")], "a folder already recorded owes no relink"
