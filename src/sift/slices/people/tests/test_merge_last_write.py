# SPDX-License-Identifier: AGPL-3.0-or-later
"""What grows with the files and the acts of the one going moves in pages before a large merge's
last write, which costs the same whatever it had; a merge stopped after any page ends as one never
stopped; and no act of one held in Hidden is told on the way."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository, Viewer, visibility_moving, visibility_refill
from sift.kernel.access.history_events import events_recent
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.history_press_totals import totals_differences
from sift.kernel.access.viewer import Role
from sift.kernel.access.visibility_settled import OWED_FROM
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.people import merge, merge_paged, merge_task, site_merge
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.tests.conftest import Library, db_path, make_person, sign_in, write
from sift.slices.people.tests.test_site_merge import _make_site
from sift.testing.fixtures import create_user, hide
from sift.testing.writes import Writes, count_of, every_file_hidden, some_files

BOTH = pytest.mark.parametrize("kind", [PERSON, SITE])
NAMES = {PERSON: ("Bryn C", "Bryn Calloway"), SITE: ("alphasite", "betasite")}
CREATED = {
    PERSON: "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
    SITE: "INSERT INTO sites (id, name) VALUES (?, ?)",
}
GONE = {PERSON: "DELETE FROM people WHERE id = ?", SITE: "DELETE FROM sites WHERE id = ?"}
#: The rows of one table that name a thing, and what tells two such rows apart but the thing.
ROWS = {
    PERSON: {
        "asset_people": "SELECT asset_id AS one FROM asset_people WHERE person_id = ?",
        "face_references": "SELECT crop_digest AS one FROM face_references WHERE person_id = ?",
        "face_confirmations": "SELECT asset_id AS one FROM face_confirmations WHERE person_id = ?",
        "face_rejected": "SELECT asset_id AS one FROM face_rejected WHERE person_id = ?",
        "refusals": "SELECT asset_id AS one FROM asset_person_refusals WHERE person_id = ?",
        "downloads": "SELECT url_hash AS one FROM downloads WHERE person_id = ?",
    },
    SITE: {
        "usernames": "SELECT name AS one FROM usernames WHERE site_id = ?",
        "files": (
            "SELECT DISTINCT au.asset_id AS one FROM asset_usernames au"
            " JOIN usernames u ON u.id = au.username_id WHERE u.site_id = ?"
        ),
        "watermarks": "SELECT asset_id AS one FROM watermark_reads WHERE site_id = ?",
        "links": "SELECT url AS one FROM people_links WHERE site_id = ?",
        "downloads": "SELECT url_hash AS one FROM downloads WHERE site_id = ?",
    },
}
#: More runs, each a write longer than the last, than any merge here takes to end.
MANY_RUNS = 100
#: More statements than a connection keeps prepared.
MORE_THAN_PREPARED = 300
DONE_WITH = "SELECT id FROM workbench_decisions WHERE object_id = ?"
ABOUT = "SELECT decision_id AS id FROM workbench_decision_subjects WHERE subject_id = ?"
LINES = "SELECT decision_id AS id FROM merged_lines WHERE thing_id = ?"


class Pair:
    """Two of a kind: the one going on every file, with acts about it, done with it and about both."""

    def __init__(self, db: Database, kind: str, admin: Viewer) -> None:
        self.db, self.kind, self.admin = db, kind, admin
        self.going, self.kept = new_id(), new_id()
        self.actor = Actor.user(admin.id)
        self.done_with: set[str] = set()
        self.about: set[str] = set()
        self.about_both = ""
        self.own = ""

    async def build(self, acts: int, files: list[str], names: tuple[str, str]) -> Pair:
        self.names = names
        async with self.db.write() as connection:
            await connection.execute(CREATED[self.kind], (self.going, names[0]))
            await connection.execute(CREATED[self.kind], (self.kept, names[1]))
            await self._filed(connection, files)
            for at in range(acts):
                going = {"kind": self.kind, "id": self.going, "name": names[0]}
                file = Subject(kind="asset", id=files[at % len(files)], name=None)
                about = at % 5 == 0
                act = await record_event(
                    connection,
                    actor=self.actor,
                    verb="edited" if about else "linked",
                    subject=Subject(**going) if about else file,  # type: ignore[arg-type]
                    object=None if about else Object(**going),  # type: ignore[arg-type]
                )
                (self.about if about else self.done_with).add(str(act))
            self.own = await self._about(connection, self.kept, names[1])
            self.about_both = await self._about(connection, self.going, names[0])
            await connection.execute(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, ?, ?, ?)",
                (self.about_both, self.kind, self.kept, names[1]),
            )
        return self

    async def _about(self, connection: Any, thing: str, name: str) -> str:
        return str(
            await record_event(
                connection,
                actor=self.actor,
                verb="edited",
                subject=Subject(kind=self.kind, id=thing, name=name),  # type: ignore[arg-type]
            )
        )

    async def _filed(self, connection: Any, files: list[str]) -> None:
        going = [(file, self.going) for file in files]
        keyed = [(new_id(), file, self.going) for file in files]
        if self.kind == PERSON:
            statements = [
                ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", going),
                (
                    "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at)"
                    " VALUES (?, ?, 0)",
                    going,
                ),
                (
                    "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, created_at)"
                    " VALUES (?, ?, ?, x'00', 0)",
                    keyed,
                ),
                (
                    "INSERT INTO face_rejected (id, asset_id, person_id, embedding, created_at)"
                    " VALUES (?, ?, ?, x'00', 0)",
                    keyed,
                ),
                (
                    "INSERT INTO face_references (id, crop_digest, person_id, embedding, quality,"
                    " origin, recognizer, created_at) VALUES (?, ?, ?, x'00', 1, 'added', 'r', 0)",
                    # The one kept has the first of them already.
                    [*keyed, (new_id(), files[0], self.kept)],
                ),
                (
                    "INSERT INTO downloads (id, url, url_hash, state, created_at, person_id)"
                    " VALUES (?, 'u', ?, 'done', 0, ?)",
                    keyed,
                ),
            ]
        else:
            # A Username of each Site by one name, and one only the Site going has.
            twin, its_twin, alone = new_id(), new_id(), new_id()
            named = [(twin, self.going, "bryn"), (its_twin, self.kept, "bryn")]
            named.append((alone, self.going, "calloway"))
            who = new_id()
            await connection.execute(CREATED[PERSON], (who, f"Dax {self.names[0]}"))
            statements = [
                (
                    "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                    named,
                ),
                (
                    "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                    [(file, twin if at % 2 else alone) for at, file in enumerate(files)],
                ),
                (
                    "INSERT INTO watermark_reads (asset_id, site_id, text, site, confidence, read_at)"
                    " VALUES (?, ?, 't', 's', 1, 0) ON CONFLICT DO NOTHING",
                    going,
                ),
                (
                    "INSERT INTO people_links (id, url, site_id, person_id, created_at)"
                    " VALUES (?, ?, ?, ?, 0)",
                    [(*one, who) for one in keyed],
                ),
                (
                    "INSERT INTO downloads (id, url, url_hash, state, created_at, site_id)"
                    " VALUES (?, 'u', ?, 'done', 0, ?)",
                    keyed,
                ),
            ]
        for statement, rows in statements:
            await connection.executemany(statement, rows)

    async def begin(self) -> None:
        begin = merge_paged.begin_people if self.kind == PERSON else merge_paged.begin_sites
        await begin(self.db, losing=[self.going], keeping=self.kept, actor=self.actor)

    async def carry(self, access: Repository) -> int:
        async def moved(_rows: int) -> None:
            return None

        return await merge_paged.carry_out(self.db, access, self.kind, self.kept, moved=moved)

    async def acts(self, statement: str, thing: str) -> set[str]:
        return {str(row["id"]) for row in await self.db.fetch_all(statement, (thing,))}

    async def ended(self) -> dict[str, list[str]]:
        """What the one kept has at the end; nothing of it names the one that went."""
        found: dict[str, list[str]] = {}
        for table, statement in ROWS[self.kind].items():
            rows = await self.db.fetch_all(statement, (self.kept,))
            found[table] = sorted(str(row["one"]) for row in rows)
            assert list(await self.db.fetch_all(statement, (self.going,))) == [], table
        return found


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(merge_paged, "PAGE_FIRST", 3)
    monkeypatch.setattr(merge_paged, "PAGE_MOST", 3)
    monkeypatch.setattr(merge_paged, "ACTS_LEAST", 1)


async def _last_write_steps(
    db: Database, access: Repository, pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> int:
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    real: Callable[..., Any] = merge_paged._finish

    async def counted(*args: Any, **kwargs: Any) -> None:
        writer: Any = db._require_writer()
        # A statement being prepared is counted too, and a merge of many pages finds none of its
        # last write's still prepared: every one is measured that way.
        for at in range(MORE_THAN_PREPARED):
            # nosemgrep: sift-no-string-built-sql (the loop's own number, so each text differs)
            await writer.execute_fetchall(f"SELECT {at}")
        await writer.set_progress_handler(step, 1)
        try:
            await real(*args, **kwargs)
        finally:
            await writer.set_progress_handler(None, 1)

    with monkeypatch.context() as patched:
        patched.setattr(merge_paged, "_finish", counted)
        await pair.begin()
        assert await pair.carry(access) == 1
    return steps


@pytest.mark.integration
@BOTH
async def test_the_last_write_costs_the_same_whatever_the_one_going_had(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    asked = ((5, 5, "Ada", "Neve"), (20, 20, "Tam", "Wren"), (400, 200, "Dax", "Bryn"))
    pairs = []
    for acts, files, going, kept in asked:
        pair = Pair(temp_db, kind, admin)
        pairs.append(await pair.build(acts, await some_files(temp_db, files), (going, kept)))

    steps = [await _last_write_steps(temp_db, access, pair, monkeypatch) for pair in pairs]

    # Eighty times the acts and forty times the files, within 2 per cent.
    assert max(steps) < min(steps) * 1.02, f"{steps} steps with 5, 20 and 400 acts"


@pytest.mark.integration
async def test_the_last_write_costs_the_same_however_many_files_the_one_kept_has(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    steps = []
    for files, going, kept in ((5, "Ada", "Neve"), (20, "Tam", "Wren"), (800, "Dax", "Bryn")):
        pair = await Pair(temp_db, PERSON, admin).build(
            5, await some_files(temp_db, 5), (going, kept)
        )
        own = await some_files(temp_db, files)
        async with temp_db.write() as connection:
            await connection.executemany(
                "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, 'filename')",
                [(file, pair.kept) for file in own],
            )
        steps.append(await _last_write_steps(temp_db, access, pair, monkeypatch))

    assert max(steps) < min(steps) * 1.02, f"{steps} steps with 5, 20 and 800 files on the one kept"


@pytest.mark.integration
async def test_the_last_write_costs_the_same_however_many_usernames_two_sites_share(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    steps = []
    for shared, going, kept in ((1, "Ada", "Neve"), (5, "Tam", "Wren"), (40, "Dax", "Bryn")):
        pair = await Pair(temp_db, SITE, admin).build(
            5, await some_files(temp_db, 5), (going, kept)
        )
        async with temp_db.write() as connection:
            await connection.executemany(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                [
                    (new_id(), site, f"wren{at}")
                    for at in range(shared)
                    for site in (pair.going, pair.kept)
                ],
            )
        steps.append(await _last_write_steps(temp_db, access, pair, monkeypatch))

    assert max(steps) < min(steps) * 1.02, f"{steps} steps with 1, 5 and 40 Usernames on both"


@pytest.mark.integration
async def test_a_username_both_sites_have_is_folded_once_no_move_waits(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Username going reads every file a move left waiting, all in the write that folds it."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    admin = await create_user(temp_db, Role.ADMIN)
    pair = await Pair(temp_db, SITE, admin).build(5, await some_files(temp_db, 5), NAMES[SITE])
    here, there, moving = new_id(), new_id(), new_id()
    files = await some_files(temp_db, OWED_FROM + 1)
    async with temp_db.write() as connection:
        for site, name in ((here, "gammasite"), (there, "deltasite")):
            await connection.execute(CREATED[SITE], (site, name))
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'wren', 0)",
            (moving, here),
        )
        await connection.executemany(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            [(file, moving) for file in files],
        )
    await pair.begin()
    while await visibility_refill.next_page(temp_db):
        pass
    await temp_db.execute("UPDATE usernames SET site_id = ? WHERE id = ?", (there, moving))
    assert await temp_db.fetch_one(visibility_moving.ANY_WAITING) is not None
    waiting: list[int] = []
    real: Callable[..., Any] = site_merge.fold_twin

    async def fold(connection: Any, **twin: str) -> None:
        waiting.append(len(list(await connection.execute_fetchall(visibility_moving.ANY_WAITING))))
        await real(connection, **twin)

    monkeypatch.setattr(site_merge, "fold_twin", fold)

    assert await pair.carry(access) == 1

    assert waiting == [0]


@pytest.mark.integration
@BOTH
async def test_a_merge_stopped_after_any_page_ends_as_one_never_stopped(
    temp_db: Database,
    access: Repository,
    small_pages: None,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    # A file has one watermark reading, so each merge has files of its own.
    paged = await Pair(temp_db, kind, admin).build(24, await some_files(temp_db, 7), NAMES[kind])
    whole = await Pair(temp_db, kind, admin).build(
        24, await some_files(temp_db, 7), ("Ada", "Neve")
    )
    await paged.begin()

    writes, stops = Writes(temp_db, monkeypatch), 0
    # Each run is let make one write more than the last, so every write is a run's last once.
    for most in range(1, MANY_RUNS):
        writes.opened, writes.fail_at = 0, most + 1
        try:
            assert await paged.carry(access) == 1
            break
        except RuntimeError:
            stops += 1
            assert await totals_differences(temp_db) == []
    writes.fail_at = 0
    assert stops >= 10
    together = merge.merge_many if kind == PERSON else site_merge.merge_many
    await together(temp_db, access, losing=[whole.going], keeping=whole.kept, actor=whole.actor)

    here, there = await paged.ended(), await whole.ended()
    assert {table: len(rows) for table, rows in here.items()} == {
        table: len(rows) for table, rows in there.items()
    }
    assert all(len(rows) >= 2 for rows in here.values())
    for one in (paged, whole):
        assert one.done_with <= await one.acts(DONE_WITH, one.kept)
        assert await one.acts(DONE_WITH, one.going) == set()
        assert await one.acts(ABOUT, one.kept) == {*one.about, one.about_both, one.own}
        # The merge's own act, and one about both, still name the one that went.
        named = await one.acts(ABOUT, one.going)
        assert one.about_both in named and len(named) == 2
        assert {*one.about, *one.done_with, one.about_both} <= await one.acts(LINES, one.going)
    assert await totals_differences(temp_db) == []


@pytest.mark.integration
@BOTH
@pytest.mark.parametrize("hidden", ["itself", "by its files"])
async def test_no_act_of_one_in_hidden_is_told_at_any_moment_of_its_merge(
    temp_db: Database,
    access: Repository,
    small_pages: None,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    hidden: str,
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    pair = await Pair(temp_db, kind, admin).build(12, await some_files(temp_db, 5), NAMES[kind])
    if hidden == "itself":
        await hide(temp_db, kind, pair.going, admin.id)
    else:
        await every_file_hidden(temp_db, admin.id)
    held = {*pair.about, *pair.done_with, pair.about_both}

    async def told(viewer: Viewer) -> set[str]:
        lines, total = await presses_recent(temp_db, viewer)
        assert len(lines) == total
        return {one.id for one in await events_recent(temp_db, viewer, limit=200)}

    assert not held & await told(admin)
    await pair.begin()
    writes, stops, ended = Writes(temp_db, monkeypatch), 0, 0
    for most in range(1, MANY_RUNS):
        if ended:
            break
        writes.opened, writes.fail_at = 0, most + 1
        try:
            ended = await pair.carry(access)
        except RuntimeError:
            stops += 1
        assert not held & await told(admin), f"after {stops} stops"
    assert ended and stops > 5


@pytest.mark.integration
@BOTH
async def test_a_survivor_deleted_part_way_gives_the_acts_back(
    temp_db: Database,
    access: Repository,
    small_pages: None,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    pair = await Pair(temp_db, kind, admin).build(20, await some_files(temp_db, 5), NAMES[kind])
    await pair.begin()

    async def stopped(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("cut short before the last write")

    with monkeypatch.context() as patched:
        patched.setattr(merge_paged, "_finish", stopped)
        with pytest.raises(RuntimeError):
            await pair.carry(access)
    assert await pair.acts(DONE_WITH, pair.going) == set()
    await temp_db.execute(GONE[kind], (pair.kept,))

    assert await pair.carry(access) == 0

    assert await pair.acts(DONE_WITH, pair.going) == pair.done_with
    assert pair.about < await pair.acts(ABOUT, pair.going)
    assert await pair.acts(LINES, pair.going) == set()
    assert await count_of(temp_db, "SELECT COUNT(*) AS n FROM merging") == 0
    assert await totals_differences(temp_db) == []


@pytest.mark.integration
@BOTH
def test_one_with_few_files_and_many_acts_is_merged_by_its_task(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    sign_in(client)
    create = make_person if kind == PERSON else _make_site
    gone, kept = (create(client, name) for name in NAMES[kind])
    many = merge_paged.MOST_WHILE_WAITING + 1
    act = (
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
        " object_kind, object_id) VALUES (?, 'ledger', 't', '', '{}', 0, 'linked', ?, ?)"
    )
    write(db_path(client), [(act, (new_id(), kind, gone)) for _ in range(many)])

    async def held(_queue: object, _kind: str, _keeping: str, *, actor_id: str | None) -> str:
        return "the-task"

    monkeypatch.setattr(merge_task, "start", held)
    at, part = ("/api/people", "people") if kind == PERSON else ("/api/sites", "sites")

    answer = client.post(f"{at}/merge", json={part: [gone], "into": kept})

    assert answer.status_code == 200, answer.text
    assert answer.json()["job_id"] == "the-task"
