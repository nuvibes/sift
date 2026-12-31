# SPDX-License-Identifier: AGPL-3.0-or-later
"""The store's reads a pass pages through and a scan asks of places: the files lacking a product,
page by page and as a kept count, the files whose every copy is gone, the pictures of an archive,
and the kept counts' refusals (a column no mark watches, a fold too far behind, a build that
fails)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from sift.kernel.content import ContentStore, DerivativeKind, backlog
from sift.kernel.content.backlog import Term
from sift.kernel.content.identity_places import _holds_anything
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_backlog_counts import _file, _picture, _terms
from sift.testing.fixtures import LibraryRoot

pytestmark = pytest.mark.unit


async def _place(
    database: Database,
    root: LibraryRoot,
    rel_path: str,
    *,
    archive: str | None = None,
    folder_id: str | None = None,
    status: str = "present",
    asset_id: str | None = None,
) -> tuple[str, str]:
    """A file at this path (a picture of `archive` when named); its id and its place's id."""
    if asset_id is None:
        asset_id = new_id()
        await database.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at, probed_at)"
            " VALUES (?, ?, 1, 'image', 1, 1)",
            (asset_id, f"digest-{asset_id}"),
        )
    place = new_id()
    await database.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
        " archive_rel_path, folder_id, size_bytes, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 10, 1, 1)",
        (place, asset_id, root.id, rel_path, rel_path.rsplit("/")[-1], status, archive, folder_id),
    )
    return asset_id, place


async def test_the_lacking_pages_walk_until_kept_and_then_read_the_kept_rows(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    files = sorted([await _file(temp_db, library_root) for _ in range(3)])
    await _picture(temp_db, files[1], DerivativeKind.THUMB)
    thumbs = _terms(library_root)[:1]

    nothing = await content_store.lacking_page([], limit=5)
    assert (nothing.ids, nothing.last, nothing.done) == ([], "", True)
    walked = await content_store.lacking_page(thumbs, limit=1)
    assert (walked.ids, walked.last, walked.done) == ([files[0]], files[0], False)
    await content_store._kept.settled()

    first = await content_store.lacking_page(thumbs, limit=5)
    assert (first.ids, first.done) == ([files[0], files[2]], True)
    # A file given its picture since it was counted is decided again as it is now.
    await _picture(temp_db, files[2], DerivativeKind.THUMB)
    again = await content_store.lacking_page(thumbs, limit=5)
    assert again.ids == [files[0]]
    past = await content_store.lacking_page(thumbs, after=files[-1], limit=5)
    assert (past.ids, past.last, past.done) == ([], files[-1], True)

    assert await content_store.true_among(thumbs[0], []) == set()
    assert await content_store.true_among(thumbs[0], [*files, files[0]]) == {files[0]}


async def test_an_admin_s_polled_count_is_none_until_kept_then_the_count_less_nothing_concealed(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    await _file(temp_db, library_root)
    terms = _terms(library_root)

    assert (await content_store.count_lacking_visible_kept("admin", [])).files == 0  # type: ignore[union-attr]
    assert await content_store.count_lacking_visible_kept("admin", terms) is None
    await content_store._kept.settled()

    kept = await content_store.count_lacking_visible_kept("admin", terms)
    assert kept == await content_store.count_lacking_visible("admin", terms, admin=True)
    assert kept is not None and kept.files == 1


async def test_files_with_every_copy_gone_are_counted_by_folder_and_paged(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    gone, _ = await _place(temp_db, library_root, "a.png", status="missing")
    await _place(temp_db, library_root, "b.png", status="missing", asset_id=gone)
    kept, _ = await _place(temp_db, library_root, "c.png", status="missing")
    await _place(temp_db, library_root, "d.png", asset_id=kept)

    assert await content_store.gone_by_root() == {library_root.id: 1}
    assert await content_store.gone_count() == 1
    assert await content_store.gone_page("", 10) == [gone]
    assert await content_store.gone_page(gone, 10) == []


async def test_an_archive_s_pictures_move_with_it_keeping_their_ids(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    picture, _ = await _place(
        temp_db, library_root, "set/shoot.zip/01.png", archive="set/shoot.zip"
    )
    # A neighbour whose name only starts the same, and a plain file under the old path's folder.
    await _place(temp_db, library_root, "set/shoot.zip2/01.png", archive="set/shoot.zip2")
    await _place(temp_db, library_root, "set/other.png")

    assert (
        await content_store.relocate_archive(
            library_root.id,
            "set/none.zip",
            to_root_id=library_root.id,
            to_rel_path="x.zip",
            folder_id=None,
        )
        == 0
    )
    moved = await content_store.relocate_archive(
        library_root.id,
        "set/shoot.zip",
        to_root_id=library_root.id,
        to_rel_path="kept/shoot.zip",
        folder_id=None,
    )

    assert moved == 1
    (member,) = await content_store.archive_members(library_root.id, "kept/shoot.zip")
    assert (member.asset_id, member.rel_path) == (picture, "kept/shoot.zip/01.png")
    assert await content_store.archive_members(library_root.id, "set/shoot.zip") == []
    (known,) = await content_store.known_in_archive(library_root.id, "kept/shoot.zip")
    assert (known.rel_path, known.asset_id, known.status) == (
        "kept/shoot.zip/01.png",
        picture,
        "present",
    )
    under = await content_store.locations_under(library_root.id, "set")
    assert sorted(one.rel_path for one in under) == ["set/other.png", "set/shoot.zip2/01.png"]


async def test_a_folder_s_files_are_known_by_path_and_no_move_is_in_progress(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
) -> None:
    folder = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, 'trip', 'trip')",
        (folder, library_root.id),
    )
    await _place(temp_db, library_root, "trip/a.png", folder_id=folder)

    known = await content_store.known_in_folder(library_root.id, "trip")
    assert list(known) == ["trip/a.png"] and known["trip/a.png"].probed
    assert not await content_store.moving_at(library_root.id, "trip/a.png")
    assert not await content_store.folder_moving(library_root.id)


async def test_a_folder_s_archives_are_listed_with_their_pictures_on_disk(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    folder = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, 'trip', 'trip')",
        (folder, library_root.id),
    )
    shoot: list[str] = []
    for name in ("02", "01"):
        picture, place = await _place(
            temp_db,
            library_root,
            f"trip/shoot.zip/{name}.png",
            archive="trip/shoot.zip",
            folder_id=folder,
        )
        await temp_db.execute(
            "UPDATE asset_locations SET first_seen_at = ? WHERE id = ?", (len(shoot), place)
        )
        shoot.append(picture)
    other, _ = await _place(
        temp_db, library_root, "trip/b.zip/01.png", archive="trip/b.zip", folder_id=folder
    )
    await _place(
        temp_db,
        library_root,
        "trip/gone.zip/01.png",
        archive="trip/gone.zip",
        folder_id=folder,
        status="missing",
    )
    await _place(temp_db, library_root, "trip/plain.png", folder_id=folder)
    await _place(temp_db, library_root, "top.zip/01.png", archive="top.zip")

    assert await content_store.archives_in(folder) == {
        (library_root.id, "trip/shoot.zip"): shoot,
        (library_root.id, "trip/b.zip"): [other],
    }


async def test_files_are_matched_together_each_by_its_name_size_and_age(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    _, first = await _place(temp_db, library_root, "a/one.png")
    _, copy = await _place(temp_db, library_root, "b/one.png")
    _, second = await _place(temp_db, library_root, "a/two.png")
    await _place(temp_db, library_root, "set.zip/one.png", archive="set.zip")
    await temp_db.execute("UPDATE asset_locations SET mtime = 7")

    found = await content_store.recorded_like(
        [("two.png", 10, 7), ("one.png", 11, 7), ("one.png", 10, 8), ("one.png", 10, 7)]
    )

    assert [{one.id for one in places} for places in found] == [
        {second},
        set(),
        set(),
        {first, copy},
    ]


async def test_a_copy_is_proved_gone_only_in_a_folder_that_answers_and_holds_something(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    _, place = await _place(temp_db, library_root, "a.png", status="missing")
    was = await content_store.location(place)
    assert was is not None

    assert not await content_store.proved_gone(was), "an empty folder is a drive not mounted"
    (library_root.path / "other.png").write_bytes(b"x")
    assert await content_store.proved_gone(was)
    assert not await content_store.proved_gone(replace(was, root_id=new_id()))
    assert not await content_store.proved_gone(replace(was, rel_path="../a.png"))
    (library_root.path / "a.png").write_bytes(b"x")
    assert not await content_store.proved_gone(was), "it is there"

    away = library_root.path / "unplugged"
    await temp_db.execute("UPDATE library_roots SET abs_path = ?", (str(away),))
    assert not await content_store.proved_gone(was)
    assert not _holds_anything(away)


async def test_the_other_copies_end_with_the_last_ones_only_when_each_is_proved_gone(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    (library_root.path / "going.png").write_bytes(b"x")
    asset_id, _ = await _place(temp_db, library_root, "going.png")
    going = await content_store.locations(asset_id)
    assert await content_store.lost_beside(asset_id, going) == []

    for name in ("one.png", "two.png"):
        await _place(temp_db, library_root, name, status="missing", asset_id=asset_id)
    lost = await content_store.lost_beside(asset_id, going)
    assert sorted(one.rel_path for one in lost) == ["one.png", "two.png"]

    (library_root.path / "two.png").write_bytes(b"x")
    assert await content_store.lost_beside(asset_id, going) == [], "one is on disk after all"
    (library_root.path / "two.png").unlink()
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'present' WHERE rel_path = 'two.png'"
    )
    assert await content_store.lost_beside(asset_id, going) == [], "one is not marked missing"


async def test_the_files_a_forget_ends_are_recorded_in_its_own_write(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    asset_id, place = await _place(temp_db, library_root, "a.png")
    recorded: list[list[str]] = []

    async def record(connection: Connection, ended: list[str]) -> None:
        assert connection.in_transaction
        recorded.append(ended)

    assert await content_store.forget_locations([place], recorded=record) == [asset_id]
    assert recorded == [[asset_id]]


async def test_a_term_reading_a_column_no_mark_watches_is_never_kept(
    content_store: ContentStore,
) -> None:
    kept = content_store._kept
    assert backlog.unwatched(Term("zz.anything = 1")) == {"zz.anything"}
    assert await kept.totals([Term("zz.anything = 1")]) is None
    await kept.settled()
    assert await kept.totals([Term("zz.anything = 1")]) is None, "walked every time"


async def test_a_read_too_far_behind_its_marks_waits_for_the_fold(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backlog, "READ_MOST_MARKS", 1)
    files = [await _file(temp_db, library_root) for _ in range(3)]
    terms = _terms(library_root)
    kept = content_store._kept
    assert await content_store.count_lacking_kept(terms) is None
    await kept.settled()
    for one in files:
        await _picture(temp_db, one, DerivativeKind.THUMB)

    assert await content_store.count_lacking_kept(terms) is None
    await kept.settled()
    counted = await content_store.count_lacking_kept(terms)
    assert counted is not None and counted.each[0] == 0


async def test_a_count_not_kept_beside_one_far_behind_is_built_and_both_then_answer(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fold waits for every count asked together, so the missing one is built first: else a
    screen asking the two reads "still counting" for as long as it asks."""
    monkeypatch.setattr(backlog, "READ_MOST_MARKS", 1)
    kept = content_store._kept
    old, new = Term("a.probed_at IS NOT NULL"), Term("a.media_type = 'video'")
    files = [await _file(temp_db, library_root) for _ in range(3)]
    assert await kept.totals([old]) is None
    await kept.settled()
    for one in files:
        await _picture(temp_db, one, DerivativeKind.THUMB)

    answers = []
    for _ in range(3):
        answers.append(await kept.totals([old, new]))
        await kept.settled()
    assert answers[0] is None, "one far behind, one not kept"
    assert answers[-1] == [{"video:5": 3}, {"video:5": 3}]


async def test_a_build_asked_for_that_fails_is_asked_again(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _file(temp_db, library_root)
    kept = content_store._kept
    ensure = backlog.StoredCounts._ensure

    async def broken(*_args: object) -> None:
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(backlog.StoredCounts, "_ensure", broken)
    assert await kept.totals([Term("1")]) is None
    await kept.settled()
    assert not kept._ensuring
    monkeypatch.setattr(backlog.StoredCounts, "_ensure", ensure)
    assert await kept.totals([Term("1")]) is None
    await kept.settled()
    assert await kept.totals([Term("1")]) == [{"video:5": 1}]
