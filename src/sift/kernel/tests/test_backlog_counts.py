# SPDX-License-Identifier: AGPL-3.0-or-later
"""The passes' counts kept as rows say what a walk of the library says, after every kind of write,
and a read after a write evaluates the files that moved, not the library."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Lack,
    VerdictProduct,
    backlog,
    lacks_derivative,
    lacks_fingerprint,
    wanted_outside,
)
from sift.kernel.content.backlog import Term, Totals, by_length
from sift.kernel.content.identity import RECIPE_VERSIONS
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sampling import sample_frames
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.fixtures import LibraryRoot
from sift.testing.owed import wanting
from sift.testing.steps import Counted

pytestmark = pytest.mark.unit

_EPOCH = 1_700_000_000


class _Walks:
    """Kept counts that are never there, so every count walks the library as it always did."""

    async def totals(self, terms: list[Term], *, snapshot: object = None) -> list[Totals] | None:
        return None


async def _file(
    database: Database, root: LibraryRoot, media_type: str = "video", *, read: bool = True
) -> str:
    asset_id = new_id()
    await database.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, duration_ms, added_at,"
        " probed_at) VALUES (?, ?, 1, ?, 5000, ?, ?)",
        (asset_id, f"digest-{asset_id}", media_type, _EPOCH, _EPOCH if read else None),
    )
    await database.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, rel_path, filename, status, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, ?, ?, 'present', ?, ?)",
        (new_id(), asset_id, root.id, f"{asset_id}.bin", f"{asset_id}.bin", _EPOCH, _EPOCH),
    )
    return asset_id


async def _picture(database: Database, asset_id: str, kind: DerivativeKind) -> None:
    await database.execute(
        "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at, recipe_version)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (new_id(), asset_id, kind.value, f"{kind.value}/{asset_id}", _EPOCH, RECIPE_VERSIONS[kind]),
    )


def _terms(root: LibraryRoot) -> list[Lack]:
    thumbs = lacks_derivative([DerivativeKind.THUMB])
    previews = lacks_derivative([DerivativeKind.PREVIEW])
    assert thumbs is not None and previews is not None
    return [
        replace(thumbs, product=VerdictProduct.THUMBNAILS.value),
        replace(previews, product=VerdictProduct.PREVIEWS.value),
        lacks_fingerprint(),
    ]


async def _every_count(store: ContentStore, root: LibraryRoot) -> list[object]:
    terms = _terms(root)
    refusing = wanted_outside([[root.id]])
    return [
        await store.count_lacking(terms),
        await store.count_lacking(terms, ticked=[True, False, True]),
        await store.count_lacking(terms, roots=[root.id]),
        await store.count_lacking_by_kind(terms),
        await wanting(store, VerdictProduct.PREVIEWS.value),
        await wanting(store, VerdictProduct.THUMBNAILS.value, refusing),
        await store.asset_count(),
        await store.asset_count(refusing),
    ]


@pytest.fixture
def walker(temp_db: Database, settings: Settings, content_store: ContentStore) -> ContentStore:
    walks = ContentStore(temp_db, settings)
    walks._kept_counts = _Walks()  # type: ignore[assignment]
    return walks


async def _agree(kept: ContentStore, walks: ContentStore, root: LibraryRoot) -> None:
    """The kept counts, once any term new to them is built, against the walk."""
    await _every_count(kept, root)
    await kept._kept.settled()
    assert await _every_count(kept, root) == await _every_count(walks, root)


@pytest.mark.parametrize("folded", [True, False], ids=["folded", "read_over_the_marks"])
async def test_every_kind_of_write_leaves_the_kept_counts_as_the_walk_counts(
    temp_db: Database,
    settings: Settings,
    content_store: ContentStore,
    walker: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
    folded: bool,
) -> None:
    """Unfolded, every read adds in the files marked since the last fold itself, and is as exact."""
    first = await _file(temp_db, library_root)
    photo = await _file(temp_db, library_root, "image")
    await _file(temp_db, library_root, read=False)
    await _agree(content_store, walker, library_root)
    assert await temp_db.fetch_all("SELECT bit FROM backlog_terms"), "nothing was kept"

    writes: list[tuple[str, Callable[[], Awaitable[object]]]] = [
        # A product landing, and going.
        ("INSERT", lambda: _picture(temp_db, first, DerivativeKind.THUMB)),
        ("DELETE", lambda: temp_db.execute("DELETE FROM derivatives WHERE asset_id = ?", (first,))),
        # A pass giving up on a file, and the verdict cleared.
        (
            "verdict",
            lambda: temp_db.execute(
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'previews', 'unreadable', 'test', 0, ?)",
                (first, _EPOCH),
            ),
        ),
        (
            "cleared",
            lambda: temp_db.execute("DELETE FROM file_verdicts WHERE asset_id = ?", (first,)),
        ),
        # Its only copy going missing, and coming back.
        (
            "missing",
            lambda: temp_db.execute(
                "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (first,)
            ),
        ),
        (
            "back",
            lambda: temp_db.execute(
                "UPDATE asset_locations SET status = 'present' WHERE asset_id = ?", (first,)
            ),
        ),
        # Read, fingerprinted, its kind read again.
        (
            "read",
            lambda: temp_db.execute("UPDATE assets SET probed_at = 1 WHERE probed_at IS NULL"),
        ),
        (
            "fingerprinted",
            lambda: temp_db.execute(
                "UPDATE assets SET phash = 'p', fingerprint_version = 99 WHERE id = ?", (photo,)
            ),
        ),
        (
            "kind",
            lambda: temp_db.execute("UPDATE assets SET media_type = 'gif' WHERE id = ?", (photo,)),
        ),
        # A file arriving and a file leaving.
        ("arrives", lambda: _file(temp_db, library_root, "image")),
        ("leaves", lambda: temp_db.execute("DELETE FROM assets WHERE id = ?", (photo,))),
    ]
    if not folded:
        monkeypatch.setattr(backlog.StoredCounts, "_fold_behind", lambda *_args: None)
    for what, write in writes:
        await write()
        await _agree(content_store, walker, library_root)
        moved = await temp_db.fetch_all("SELECT asset_id FROM backlog_moved")
        assert bool(moved) is not folded, what
    # A restart: a new process reads the same rows and marks.
    restarted = ContentStore(temp_db, settings)
    assert await _every_count(restarted, library_root) == await _every_count(walker, library_root)


async def test_a_kept_count_is_read_while_a_write_holds_the_writer(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    """A screen's count never queues behind an import's writes."""
    files = [await _file(temp_db, library_root) for _ in range(3)]
    terms = _terms(library_root)
    await content_store.count_lacking(terms)
    await content_store._kept.settled()
    await _picture(temp_db, files[0], DerivativeKind.THUMB)
    holding, let_go = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        async with temp_db.write():
            holding.set()
            await let_go.wait()

    writer = asyncio.create_task(hold())
    await holding.wait()
    try:
        counted = await asyncio.wait_for(content_store.count_lacking(terms), EVENTUALLY_SECONDS)
    finally:
        let_go.set()
        await writer
    assert counted.each[0] == 2
    await content_store._kept.settled()
    assert not await temp_db.fetch_all("SELECT asset_id FROM backlog_moved"), "never folded"


async def test_a_read_with_nothing_to_fold_leaves_the_writer_alone_until_its_asked_time_is_old(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    await _file(temp_db, library_root)
    kept = content_store._kept
    term = Term("1")
    await kept.totals([term])
    await kept.settled()
    await kept.totals([term])
    await kept.settled()

    assert await kept.totals([term]) == [{"video:5": 1}]
    assert kept._folding is None, "a read with nothing marked took the writer"

    await temp_db.execute("UPDATE backlog_terms SET asked_at = asked_at - ?", (7200,))
    await kept.totals([term])
    await kept.settled()
    (row,) = await temp_db.fetch_all("SELECT asked_at FROM backlog_terms")
    assert int(time.time()) - int(row["asked_at"]) < backlog.ASKED_EVERY_SECONDS


async def test_terms_folded_to_different_moves_carry_a_file_that_changed_kind_once(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two terms read together, one folded later than the other: a file that changed kind after
    both is moved once for each, not once per group of terms it is evaluated in."""
    asset_id = await _file(temp_db, library_root)
    kept = content_store._kept
    every, long_ones = Term("1"), Term("a.duration_ms > 0")
    for term in (every, long_ones):
        await kept.totals([term])
        await kept.settled()
    await temp_db.execute("UPDATE assets SET media_type = 'image' WHERE id = ?", (asset_id,))
    await kept.totals([every])
    await kept.settled()
    monkeypatch.setattr(backlog.StoredCounts, "_fold_behind", lambda *_args: None)
    await temp_db.execute("UPDATE assets SET media_type = 'gif' WHERE id = ?", (asset_id,))

    assert await kept.totals([every, long_ones]) == [{"gif": 1}, {"gif": 1}]


async def test_a_file_one_group_drops_is_no_row_to_the_group_evaluated_after_it(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two terms folded to different moves: a file that changes kind and leaves the first term's
    count, its row dropped, is evaluated for the second from no row, not the row it had."""
    asset_id = await _file(temp_db, library_root)
    kept = content_store._kept
    short, long_ones = Term("a.duration_ms < 9000"), Term("a.duration_ms >= 9000")
    for term in (short, long_ones):
        await kept.totals([term])
        await kept.settled()
    await temp_db.execute("UPDATE assets SET media_type = 'image' WHERE id = ?", (asset_id,))
    await kept.totals([short])
    await kept.settled()
    monkeypatch.setattr(backlog.StoredCounts, "_fold_behind", lambda *_args: None)
    await temp_db.execute(
        "UPDATE assets SET media_type = 'gif', duration_ms = 20000 WHERE id = ?", (asset_id,)
    )

    assert await kept.totals([short, long_ones]) == [{}, {"gif": 1}]


async def test_a_cancel_during_the_snapshots_rollback_returns_no_open_transaction() -> None:
    gate = asyncio.Event()

    class Rolling:
        in_transaction = True
        calls = 0

        async def rollback(self) -> None:
            self.calls += 1
            await gate.wait()
            self.in_transaction = False

    rolling = Rolling()
    task = asyncio.create_task(backlog._out_of_the_snapshot(rolling))  # type: ignore[arg-type]
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    gate.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert rolling.in_transaction is False


async def test_a_read_the_snapshot_cannot_answer_never_waits_on_the_writer(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A term the snapshot cannot answer is claimed behind the answer: the read takes no write,
    and the next read once it is claimed reads it as kept."""
    await _file(temp_db, library_root)
    kept = content_store._kept
    term = Term("1")
    writes = 0
    writing = temp_db.write

    def counted() -> Any:
        nonlocal writes
        writes += 1
        return writing()

    monkeypatch.setattr(temp_db, "write", counted)
    assert await kept.totals([term]) is None
    assert writes == 0, "a read that could not answer took the writer before it answered"
    await kept.settled()
    assert writes > 0
    assert await kept.totals([term]) == [{"video:5": 1}]

    read = backlog._read_counts

    async def refused(*_args: object) -> None:
        return None

    monkeypatch.setattr(backlog, "_read_counts", refused)
    writes = 0
    assert await kept.totals([term]) is None
    assert writes == 0
    await kept.settled()
    monkeypatch.setattr(backlog, "_read_counts", read)
    assert await kept.totals([term]) == [{"video:5": 1}]


async def test_a_fold_of_many_marks_is_a_page_per_write(
    temp_db: Database,
    content_store: ContentStore,
    walker: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bulk write marks every file; the fold behind the next read takes them a page per write,
    never the whole backlog in one, and the counts come out as the walk's."""
    files = [await _file(temp_db, library_root) for _ in range(7)]
    terms = _terms(library_root)
    await content_store.count_lacking(terms)
    await content_store._kept.settled()
    await content_store.count_lacking(terms)
    await content_store._kept.settled()
    for one in files:
        await _picture(temp_db, one, DerivativeKind.THUMB)
    monkeypatch.setattr(backlog, "_FOLD_FIRST_PAGE", 2)
    monkeypatch.setattr(backlog, "_FOLD_MOST_PAGE", 2)
    monkeypatch.setattr(backlog, "_FOLD_LEAST_PAGE", 2)
    pages: list[int] = []
    applying = backlog._apply

    async def applied(connection: Any, ids: Sequence[str], *rest: Any) -> None:
        pages.append(len(ids))
        await applying(connection, ids, *rest)

    monkeypatch.setattr(backlog, "_apply", applied)
    folds = 0
    folding = backlog.StoredCounts._fold

    async def fold(self: Any, connection: Any, pending: Any, most: int) -> bool:
        nonlocal folds
        folds += 1
        before = len(pages)
        more = await folding(self, connection, pending, most)
        assert sum(pages[before:]) <= 2, "one write folded more than its page"
        return more

    monkeypatch.setattr(backlog.StoredCounts, "_fold", fold)
    await content_store.count_lacking(terms)
    await content_store._kept.settled()
    assert folds >= 4, "seven marks folded in fewer than four writes of two"
    assert sum(pages) >= len(files)
    assert not await temp_db.fetch_all(
        "SELECT asset_id FROM backlog_moved WHERE seq > (SELECT MIN(folded_to) FROM backlog_terms)"
    )
    assert await _every_count(content_store, library_root) == await _every_count(
        walker, library_root
    )


async def test_a_fold_that_fails_leaves_the_marks_for_the_next(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = [await _file(temp_db, library_root) for _ in range(2)]
    terms = _terms(library_root)
    kept = content_store._kept
    await content_store.count_lacking(terms)
    await kept.settled()
    await _picture(temp_db, files[0], DerivativeKind.THUMB)
    folding = backlog.StoredCounts._fold

    async def broken(*_args: object) -> bool:
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(backlog.StoredCounts, "_fold", broken)
    assert (await content_store.count_lacking(terms)).each[0] == 1
    await kept.settled()
    assert kept._folding is None
    monkeypatch.setattr(backlog.StoredCounts, "_fold", folding)
    assert (await content_store.count_lacking(terms)).each[0] == 1
    await kept.settled()
    assert not await temp_db.fetch_all("SELECT asset_id FROM backlog_moved")


async def test_a_read_after_a_write_evaluates_only_the_file_that_moved(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    files = [await _file(temp_db, library_root) for _ in range(5)]
    terms = _terms(library_root)
    await content_store.count_lacking(terms)
    await content_store._kept.settled()
    await content_store.count_lacking(terms)
    await content_store._kept.settled()
    await _picture(temp_db, files[0], DerivativeKind.THUMB)

    marked = await temp_db.fetch_all(
        "SELECT asset_id FROM backlog_moved WHERE seq > (SELECT MIN(folded_to) FROM backlog_terms)"
    )
    assert [row["asset_id"] for row in marked] == [files[0]]
    counted = await content_store.count_lacking(terms)
    assert counted.each[0] == 4
    await content_store._kept.settled()
    assert (await content_store.count_lacking(terms)).each[0] == 4, "the fold lost the move"


async def test_a_count_that_disagrees_with_the_walk_is_built_again(
    temp_db: Database, content_store: ContentStore, walker: ContentStore, library_root: LibraryRoot
) -> None:
    await _file(temp_db, library_root)
    await _agree(content_store, walker, library_root)
    await temp_db.execute("UPDATE backlog_counts SET n = n + 5")
    await temp_db.execute("UPDATE backlog_terms SET checked_at = 0")

    # The read that finds the checks due answers from the rows; the checks run behind it.
    await _every_count(content_store, library_root)
    await content_store._kept.settled()
    walked = await temp_db.fetch_all(
        "SELECT bit FROM backlog_terms WHERE checked_at = 0 AND building = 0"
    )
    assert not walked, "a term was never checked"
    await _agree(content_store, walker, library_root)


def test_a_file_gone_before_it_was_ever_counted_moves_nothing() -> None:
    fold = backlog._Fold()
    fold.file("01-gone", None, None, [0, 1])
    assert (fold.rows, fold.dropped, fold.counts) == ({}, [], {})


async def test_a_check_that_fails_is_left_due_for_the_next_read(
    temp_db: Database,
    content_store: ContentStore,
    walker: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _file(temp_db, library_root)
    await _agree(content_store, walker, library_root)
    await temp_db.execute("UPDATE backlog_terms SET checked_at = 0")

    async def broken(*_args: object) -> None:
        raise sqlite3.OperationalError("the walk could not finish")

    monkeypatch.setattr(backlog.StoredCounts, "_check", broken)
    await _every_count(content_store, library_root)
    await content_store._kept.settled()

    still_due = await temp_db.fetch_all("SELECT bit FROM backlog_terms WHERE checked_at = 0")
    assert still_due, "a check that failed is asked again by the next read"


async def test_a_build_a_stopped_process_left_half_done_is_started_again(
    temp_db: Database, content_store: ContentStore, walker: ContentStore, library_root: LibraryRoot
) -> None:
    await _file(temp_db, library_root)
    await _agree(content_store, walker, library_root)
    await temp_db.execute("UPDATE backlog_terms SET building = 1")
    await temp_db.execute("UPDATE backlog_counts SET n = 0")

    await _agree(content_store, walker, library_root)


async def test_the_least_recently_asked_term_gives_its_bit_up(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backlog, "TERMS_KEPT", 3)
    kept = content_store._kept
    for n in range(5):
        term = Term(f"{n} = {n}")
        assert await kept.totals([term]) is None
        await kept.settled()
        assert await kept.totals([term]) == [{}]
    assert len(await temp_db.fetch_all("SELECT bit FROM backlog_terms")) == 3


async def test_a_count_nobody_asks_for_a_week_no_longer_keeps_the_marks(
    temp_db: Database,
    content_store: ContentStore,
    walker: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backlog, "_PRUNED_PER_WRITE", 2)
    kept = content_store._kept
    asked, left = Term("1"), Term("a.probed_at IS NULL")
    await kept.totals([asked, left])
    await kept.settled()
    files = [await _file(temp_db, library_root) for _ in range(5)]

    async def marks() -> int:
        await kept.totals([asked])
        await kept.settled()
        return len(await temp_db.fetch_all("SELECT 1 FROM backlog_moved"))

    # One left yesterday keeps them: it is folded from where it was.
    assert await marks() == 5
    await temp_db.execute(
        "UPDATE backlog_terms SET asked_at = asked_at - ?", (backlog.SET_ASIDE_SECONDS + 1,)
    )
    seen = [await marks()]
    while seen[-1] and len(seen) < 6:
        await _file(temp_db, library_root)
        seen.append(await marks())
    assert seen[-1] == 0, f"the marks were kept for a count nobody asks: {seen}"
    assert max(seen) <= 5

    # Asked again, it is built again and counts what a walk counts.
    await temp_db.execute("UPDATE assets SET probed_at = NULL WHERE id = ?", (files[0],))
    assert await kept.totals([left]) is None
    await kept.settled()
    assert await kept.totals([asked, left]) == [
        {"video:5": len(await temp_db.fetch_all("SELECT 1 FROM assets"))},
        {"video:5": 1},
    ]


async def test_a_poll_answers_none_while_a_term_is_built_and_the_count_once_it_is(
    temp_db: Database, content_store: ContentStore, walker: ContentStore, library_root: LibraryRoot
) -> None:
    """Never a walk: the first ask starts the build and says so, the next reads the kept rows."""
    await _file(temp_db, library_root)
    await _file(temp_db, library_root, read=False)
    terms = _terms(library_root)

    assert await content_store.count_lacking_kept([]) == await walker.count_lacking([])
    assert await content_store.count_lacking_kept(terms) is None
    await content_store._kept.settled()
    assert await content_store.count_lacking_kept(terms) == await walker.count_lacking(terms)


async def test_a_term_another_reader_is_building_is_walked(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    await _file(temp_db, library_root)
    kept = content_store._kept
    term = Term("1")
    await kept.totals([term])
    await kept.settled()
    assert await kept.totals([term]) == [{"video:5": 1}]
    kept._building.add(term.signature)
    assert await kept.totals([term]) is None


async def test_a_library_at_content_version_30_gets_the_kept_counts(temp_db: Database) -> None:
    from sift.kernel.content import schema

    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        await schema.initialize_content(connection, on_disk=0)
        for statement in (
            "DROP TABLE backlog_clock",
            "DROP TABLE backlog_moved",
            "DROP TABLE backlog_terms",
            "DROP TABLE backlog_files",
            "DROP TRIGGER backlog_assets_added",
        ):
            await connection.execute(statement)
        await schema.initialize_content(connection, on_disk=30)
        tables = {
            str(row[0])
            for row in await connection.execute_fetchall(
                "SELECT name FROM sqlite_master WHERE name LIKE 'backlog%'"
            )
        }
    assert {"backlog_clock", "backlog_terms", "backlog_assets_added"} <= tables


async def test_a_file_written_twice_before_a_read_under_an_upsert_is_marked_once(
    temp_db: Database, content_store: ContentStore, walker: ContentStore, library_root: LibraryRoot
) -> None:
    asset_id = await _file(temp_db, library_root)
    await _agree(content_store, walker, library_root)
    for code in ("unreadable", "too_short"):
        await temp_db.execute(
            "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
            " VALUES (?, 'previews', ?, 'test', 0, 1) ON CONFLICT(asset_id, product)"
            " DO UPDATE SET code = excluded.code",
            (asset_id, code),
        )
    await temp_db.execute(
        "INSERT OR IGNORE INTO derivatives (id, asset_id, kind, rel_cache_path, created_at)"
        " VALUES (?, ?, 'thumb', 'thumb/x', 1)",
        (new_id(), asset_id),
    )
    assert len(await temp_db.fetch_all("SELECT asset_id FROM backlog_moved")) == 1
    await _agree(content_store, walker, library_root)


async def test_a_build_that_fails_is_started_again_by_the_next_asker(
    temp_db: Database,
    content_store: ContentStore,
    walker: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _file(temp_db, library_root)
    applied = backlog._apply

    async def broken(*args: object) -> None:
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(backlog, "_apply", broken)
    term = Term("1")
    assert await content_store._kept.totals([term]) is None
    await content_store._kept.settled()
    monkeypatch.setattr(backlog, "_apply", applied)
    assert await content_store._kept.totals([term]) is None, "started again, walked meanwhile"
    await content_store._kept.settled()
    assert await content_store._kept.totals([term]) == [{"video:5": 1}]


async def test_more_terms_than_are_kept_are_walked(
    temp_db: Database,
    content_store: ContentStore,
    walker: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backlog, "TERMS_KEPT", 2)
    await _file(temp_db, library_root)
    terms = _terms(library_root)
    assert await content_store._kept.totals([Term("1"), Term("2"), Term("3")]) is None
    assert await content_store.count_lacking(terms) == await walker.count_lacking(terms)


async def test_a_term_given_up_meanwhile_is_not_folded(
    temp_db: Database, content_store: ContentStore
) -> None:
    async with temp_db.write() as connection:
        assert not await content_store._kept._fold(connection, [Term("1")], 10)


async def test_a_build_over_several_pages_counts_every_file(
    temp_db: Database,
    content_store: ContentStore,
    walker: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backlog, "_BUILD_PER_WRITE", 2)
    for _ in range(5):
        await _file(temp_db, library_root)
    await _agree(content_store, walker, library_root)
    assert await content_store.asset_count() == 5


async def test_a_term_given_up_to_another_reader_before_its_fold_is_walked(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _file(temp_db, library_root)
    kept = content_store._kept
    term = Term("1")
    await kept.totals([term])
    await kept.settled()
    ensured = kept._ensure

    async def taken_meanwhile(terms: Sequence[Term]) -> dict[str, int] | None:
        bits = await ensured(terms)
        async with temp_db.write() as connection:
            await backlog._forget(connection, bits[term.signature] if bits else 0)
        return bits

    kept._ensure = taken_meanwhile  # type: ignore[method-assign]

    async def refused(*_args: object) -> None:
        return None

    # A read the snapshot cannot answer goes to the writer behind it, where the term can be given
    # up; its fold then folds nothing.
    monkeypatch.setattr(backlog, "_read_counts", refused)
    assert await kept.totals([term]) is None
    await kept.settled()
    assert not await temp_db.fetch_all("SELECT bit FROM backlog_terms")


async def test_a_term_still_asked_keeps_its_bit_when_an_older_one_gives_way(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backlog, "TERMS_KEPT", 2)
    kept = content_store._kept
    first, second, third = Term("1 = 1"), Term("2 = 2"), Term("3 = 3")
    for term in (first, second):
        await kept.totals([term])
        await kept.settled()
    await kept.totals([first, third])
    await kept.settled()
    assert await kept.totals([first, third]) == [{}, {}]
    signatures = {
        str(row[0]) for row in await temp_db.fetch_all("SELECT signature FROM backlog_terms")
    }
    assert signatures == {first.signature, third.signature}


async def test_a_shutdown_stops_the_builds_before_the_database_closes(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _file(temp_db, library_root)
    started = asyncio.Event()
    never = asyncio.Event()

    async def held(*args: object) -> None:
        started.set()
        await never.wait()

    monkeypatch.setattr(backlog, "_apply", held)
    kept = content_store._kept
    assert await kept.totals([Term("1")]) is None
    await started.wait()

    await backlog.stop_builds()

    assert not kept._builds and not kept._building
    assert await kept.totals([Term("2")]) is None, "a stopped store walks and builds nothing"
    assert not kept._builds


class _Told:
    """A read connection that writes down each statement it runs, with its values."""

    def __init__(self, connection: Any, told: list[tuple[str, Any]]) -> None:
        self._connection = connection
        self._told = told

    async def execute_fetchall(self, sql: str, params: Any = ()) -> Any:
        self._told.append((sql, params))
        return await self._connection.execute_fetchall(sql, params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)


async def _steps(path: Path, told: Sequence[tuple[str, Any]]) -> int:
    """SQLite's own count of the work these statements do, run again on the file."""
    counted = Counted(path)
    try:
        for sql, params in told:
            await counted.fetch_all(sql, params)
    finally:
        counted.connection.close()
    return counted.steps


async def _due_read(size: int, tmp_path: Path, holds: list[str]) -> tuple[list[str], int]:
    """The statements one read runs on a library of `size` files once its check is due, and
    their steps; `holds` hears every time the writer is taken."""
    path = tmp_path / f"due{size}.sqlite3"
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
        root = LibraryRoot(id=new_id(), path=tmp_path)
        await database.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
            (root.id, "library", str(tmp_path), _EPOCH),
        )
        for _ in range(size):
            await _file(database, root)
        kept = backlog.StoredCounts(database, time.time)
        term = Term("a.probed_at IS NOT NULL")
        await kept.totals([term])
        await kept.settled()
        await database.execute("UPDATE backlog_terms SET checked_at = 0")
        told: list[tuple[str, Any]] = []
        reading, writing = database.read, database.write

        @asynccontextmanager
        async def read() -> AsyncIterator[Any]:
            async with reading() as connection:
                yield _Told(connection, told)

        def write() -> Any:
            holds.append("writer")
            return writing()

        database.read, database.write = read, write  # type: ignore[method-assign]
        holds.clear()
        assert await kept.totals([term]) == [{"video:5": size}]
        assert not holds, "the read took the writer"
        assert not any("GROUP BY" in sql for sql, _ in told), "the read walked the library"
        database.read, database.write = reading, writing  # type: ignore[method-assign]
        await kept.settled()
        (row,) = await database.fetch_all("SELECT checked_at FROM backlog_terms")
        assert row["checked_at"] > 0, "the check did not run behind the read"
        await kept.stop()
        return [sql for sql, _ in told], await _steps(path, told)
    finally:
        await database.close()


async def test_a_read_with_its_check_due_costs_the_same_on_a_library_four_times_the_size(
    tmp_path: Path,
) -> None:
    """A check walks every file; the read that finds it due answers from the rows and leaves the
    walk to run behind it, so a screen that polls never pays for the library."""
    holds: list[str] = []
    small = await _due_read(30, tmp_path, holds)
    large = await _due_read(120, tmp_path, holds)
    assert small[0] == large[0]
    assert large[1] == small[1] > 0


async def test_a_check_walks_on_a_read_snapshot_with_the_writer_free(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _file(temp_db, library_root)
    kept = content_store._kept
    term = Term("1")
    await kept.totals([term])
    await kept.settled()
    await temp_db.execute("UPDATE backlog_terms SET checked_at = 0")
    walking, go = asyncio.Event(), asyncio.Event()
    checked = backlog._checked

    async def held(*args: Any) -> Any:
        walking.set()
        await go.wait()
        return await checked(*args)

    monkeypatch.setattr(backlog, "_checked", held)
    assert await kept.totals([term]) == [{"video:5": 1}]
    await walking.wait()
    try:
        async with asyncio.timeout(EVENTUALLY_SECONDS), temp_db.write():
            pass
    finally:
        go.set()
    await kept.settled()
    (row,) = await temp_db.fetch_all("SELECT checked_at FROM backlog_terms")
    assert row["checked_at"] > 0


async def test_a_check_leaves_a_bit_that_changed_hands_during_its_walk(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _file(temp_db, library_root)
    kept = content_store._kept
    term = Term("1")
    await kept.totals([term])
    await kept.settled()
    await temp_db.execute("UPDATE backlog_counts SET n = n + 5")
    await temp_db.execute("UPDATE backlog_terms SET checked_at = 0")
    checked = backlog._checked

    async def handed_on(*args: Any) -> Any:
        found = await checked(*args)
        await temp_db.execute("UPDATE backlog_terms SET signature = 'another'")
        return found

    monkeypatch.setattr(backlog, "_checked", handed_on)
    await kept.totals([term])
    await kept.settled()
    rows = await temp_db.fetch_all("SELECT signature, checked_at FROM backlog_terms")
    assert [(row["signature"], row["checked_at"]) for row in rows] == [("another", 0)]


def test_the_lifespan_stops_the_builds_after_the_work_and_before_the_database_closes() -> None:
    """Handed to the teardown right after the database: undone in reverse, so after everything
    built later (the workers, the screens' reads) and before the close the database handed first."""
    import inspect

    from sift.wiring import lifespan

    ground = inspect.getsource(lifespan._ground)
    built = ground.index("store = await build_storage(")
    assert ground.index("teardown.push_async_callback(stop_builds)") > built
    assert "from sift.kernel.content.backlog import stop_builds" in inspect.getsource(lifespan)


async def test_a_split_asked_off_the_kept_counts_never_walks_the_library(
    temp_db: Database, content_store: ContentStore, walker: ContentStore, library_root: LibraryRoot
) -> None:
    await _file(temp_db, library_root, "video")
    await _file(temp_db, library_root, "image")
    terms = _terms(library_root)
    assert await walker.count_lacking_by_kind(terms, kept_only=True) == {}, "never kept: no walk"
    assert await content_store.count_lacking_by_kind(terms, kept_only=True) == {}
    await content_store._kept.settled()
    assert await content_store.count_lacking_by_kind(
        terms, kept_only=True
    ) == await walker.count_lacking_by_kind(terms)


async def test_the_videos_a_term_holds_are_counted_by_length_and_follow_a_change_of_it(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    """In the steps a sampler's frames change at, so the count alone says how many it will read."""
    lengths = {1: 1, 11_000: 11, 20_000: 20, 20_001: 21, 60_000: 60, 60_001: 70, 9_000_000: 301}
    files = [await _file(temp_db, library_root) for _ in lengths]
    await _file(temp_db, library_root, "image")
    for asset_id, long in zip(files, lengths, strict=True):
        await temp_db.execute("UPDATE assets SET duration_ms = ? WHERE id = ?", (long, asset_id))
    kept, term = content_store._kept, Term("a.probed_at IS NOT NULL")
    await kept.totals([term])
    await kept.settled()
    (totals,) = await kept.totals([term]) or [{}]
    assert by_length(totals) == (
        {"video": len(files), "image": 1},
        dict.fromkeys(lengths.values(), 1),
    )
    for long, steps in lengths.items():
        assert len(sample_frames(max(long, 1000))) == len(sample_frames(steps * 1000))
    await temp_db.execute("UPDATE assets SET duration_ms = 5000 WHERE id = ?", (files[-1],))
    (moved,) = await kept.totals([term]) or [{}]
    assert by_length(moved)[1] == {1: 1, 11: 1, 20: 1, 21: 1, 60: 1, 70: 1, 5: 1}
