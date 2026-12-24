# SPDX-License-Identifier: AGPL-3.0-or-later
"""A group of guests is written out as each member's own grants: the rules of that writing, and
that the grants and the stored verdict equal the ones made by direct grants alone."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

# Imported for the tables the stored counts are kept over, as every install has them.
import sift.slices.faces.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import changes
from sift.kernel.access import Effect, Named, ObjectType, Recording, Repository, Role, groups
from sift.kernel.access.history_entity import _grant_events
from sift.kernel.access.repository.guest_groups import GroupNameTaken, folded
from sift.kernel.access.sentences_feed import _template
from sift.kernel.access.sentences_file import shared_with
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.access.sentences_pieces import thing as named
from sift.kernel.changes import About
from sift.kernel.content import ContentStore, rehoming
from sift.kernel.content.transfers import FolderChange, FolderStep
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, build_world, create_user

pytestmark = [pytest.mark.unit]

SHARE, RESTRICT = Effect.SHARE, Effect.RESTRICT

_GRANTS = (
    "SELECT object_type, object_id, subject_user_id, effect FROM acl_grants ORDER BY 1, 2, 3, 4"
)
_VERDICT = (
    "SELECT user_id, asset_id, concealed FROM viewer_assets ORDER BY 1, 2",
    "SELECT user_id, kind, object_id, permitted, concealed FROM viewer_entity_counts"
    " WHERE permitted + concealed > 0 ORDER BY 1, 2, 3",
    "SELECT user_id, permitted, concealed FROM viewer_stats WHERE permitted + concealed > 0"
    " ORDER BY 1",
)


async def _rows(db: Database, sql: str) -> list[tuple[object, ...]]:
    return [tuple(row) for row in await db.fetch_all(sql)]


async def _held(db: Database, user: str) -> set[tuple[str, str | None, str]]:
    """What one user holds: each grant row as its kind, object and effect."""
    return {
        (str(kind), None if thing is None else str(thing), str(effect))
        for kind, thing, who, effect in await _rows(db, _GRANTS)
        if who == user
    }


async def _listed(db: Database) -> int:
    """How many grant rows stand only because a group gives them."""
    return len(await _rows(db, "SELECT grant_id FROM acl_grants_by_group"))


async def _sees(access: Repository, user: str, *files: str) -> set[str]:
    viewer = await access.load_viewer(user)
    assert viewer is not None
    return set(await access.visible_of(viewer, files))


@pytest.fixture
async def guests(temp_db: Database, actors: Actors) -> tuple[str, str, str]:
    others = [await create_user(temp_db, Role.GUEST) for _ in range(2)]
    return (actors.guest.id, others[0].id, others[1].id)


async def test_a_group_given_a_thing_gives_it_to_every_guest_in_it(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, outside = guests
    group = await access.create_group("Friends")
    assert await access.add_to_group(group.id, [first, second]) == [first, second]
    reached = await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    assert reached == sorted([first, second])
    for one in (first, second):
        assert await _held(temp_db, one) == {("tag", world.tag, "share")}
        assert await _sees(access, one, world.solo, world.loose) == {world.solo}
    assert await _held(temp_db, outside) == set()
    assert await _sees(access, outside, world.solo) == set()
    assert await _listed(temp_db) == 2
    # Given twice is given once.
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    assert len(await _rows(temp_db, _GRANTS)) == 2


async def test_a_guest_added_to_a_group_is_given_everything_it_holds(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, late, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.give_group(group.id, ObjectType.PERSON, world.person, SHARE)
    await access.give_group(group.id, ObjectType.FOLDER, world.leaf, RESTRICT)
    assert await access.add_to_group(group.id, [late, late]) == [late]
    assert await _held(temp_db, late) == await _held(temp_db, first)
    assert len(await _held(temp_db, late)) == 3
    # Already in it: nothing is added and nothing is written twice.
    assert await access.add_to_group(group.id, [late]) == []
    assert len(await _rows(temp_db, _GRANTS)) == 6


async def test_a_share_taken_back_or_narrowed_is_told_as_taken_and_a_widening_is_not(
    access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, _outside = guests
    bus = changes.ChangeBus()
    changes.listens(bus)
    sockets = {one: bus.subscribe(one) for one in guests}

    def told() -> tuple[set[str], set[str]]:
        """Who was told of a change, and who of something taken."""
        heard = {one: socket.take(as_admin=False).about for one, socket in sockets.items()}

        def of(word: About) -> set[str]:
            return {one for one, about in heard.items() if word in about}

        return of(About.LIBRARY), of(About.TAKEN)

    tag = (ObjectType.TAG, world.tag)
    both = {first, second}
    try:
        for effect, widens in ((SHARE, True), (RESTRICT, False)):
            await access.grant(*tag, first, effect)
            assert told() == ({first}, set() if widens else {first})
            await access.revoke(*tag, first, effect)
            assert told() == ({first}, {first} if widens else set())
        group = await access.create_group("Friends")
        await access.add_to_group(group.id, [first, second])
        for effect, widens in ((SHARE, True), (RESTRICT, False)):
            await access.give_group(group.id, *tag, effect)
            assert told() == (both, set() if widens else both)
            await access.take_from_group(group.id, *tag, effect)
            assert told() == (both, both if widens else set())
        await access.take_out_of_group(group.id, [second])
        assert told() == ({second}, {second})
        await access.add_to_group(group.id, [second])
        assert told() == ({second}, set())
        # What a group holds back is taken from whoever joins it.
        await access.give_group(group.id, *tag, RESTRICT)
        await access.take_out_of_group(group.id, [second])
        told()
        await access.add_to_group(group.id, [second])
        assert told() == ({second}, {second})
        await access.remove_group(group.id)
        assert told() == (both, both)
        await access.grant(*tag, first, SHARE)
        told()
        await access.forget_object(*tag)
        assert told() == ({first}, {first})
    finally:
        changes.listens(None)


async def test_a_guest_taken_out_loses_what_only_the_group_gave_in_that_write(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first, second])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.give_group(group.id, ObjectType.PERSON, world.person, SHARE)
    assert await _sees(access, first, world.solo) == {world.solo}
    assert await access.take_out_of_group(group.id, [first]) == [first]
    # No row with no reason is left, and the very next read shows nothing of it.
    assert await _held(temp_db, first) == set()
    assert await _sees(access, first, world.solo, world.twin, world.loose) == set()
    assert len(await _held(temp_db, second)) == 2
    assert await access.take_out_of_group(group.id, [first]) == []


async def test_a_guest_taken_out_keeps_what_they_were_given_directly_or_by_another_group(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, _, _ = guests
    group = await access.create_group("Friends")
    other = await access.create_group("Family")
    await access.add_to_group(group.id, [first])
    await access.add_to_group(other.id, [first])
    # The tag directly as well, the person by the other group as well, the collection by one only.
    await access.grant(ObjectType.TAG, world.tag, first, SHARE)
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.give_group(group.id, ObjectType.PERSON, world.person, SHARE)
    await access.give_group(other.id, ObjectType.PERSON, world.person, SHARE)
    await access.give_group(group.id, ObjectType.COLLECTION, world.collection, SHARE)
    await access.take_out_of_group(group.id, [first])
    assert await _held(temp_db, first) == {
        ("tag", world.tag, "share"),
        ("person", world.person, "share"),
    }
    await access.take_out_of_group(other.id, [first])
    assert await _held(temp_db, first) == {("tag", world.tag, "share")}


async def test_a_thing_taken_back_from_a_group_goes_from_each_guest_with_no_other_reason(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first, second])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.grant(ObjectType.TAG, world.tag, second, SHARE)
    assert await access.take_from_group(group.id, ObjectType.TAG, world.tag, SHARE) == sorted(
        [first, second]
    )
    assert await _held(temp_db, first) == set()
    assert await _held(temp_db, second) == {("tag", world.tag, "share")}
    assert await access.groups_on(ObjectType.TAG, world.tag) == []


async def test_removing_a_group_takes_back_everything_it_was_given(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first, second])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.give_group(group.id, ObjectType.GLOBAL, None, RESTRICT)
    await access.grant(ObjectType.PERSON, world.person, first, SHARE)
    lost = await access.lost_with_group(group.id)
    assert (lost.guests, lost.things) == (2, 1)
    assert await access.remove_group(group.id) == sorted([first, second])
    assert await _held(temp_db, first) == {("person", world.person, "share")}
    assert await _held(temp_db, second) == set()
    assert await _listed(temp_db) == 0
    assert await access.guest_groups() == []
    assert await access.remove_group(group.id) is None
    assert await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE) is None


async def test_what_a_removal_takes_counts_only_what_would_be_lost(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, third = guests
    group = await access.create_group("Friends")
    other = await access.create_group("Family")
    await access.add_to_group(group.id, [first, second, third])
    await access.add_to_group(other.id, [third])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.give_group(group.id, ObjectType.PERSON, world.person, SHARE)
    await access.give_group(other.id, ObjectType.TAG, world.tag, SHARE)
    await access.give_group(other.id, ObjectType.PERSON, world.person, SHARE)
    await access.grant(ObjectType.TAG, world.tag, second, SHARE)
    # The first loses both, the second the person alone, the third nothing.
    lost = await access.lost_with_group(group.id)
    assert (lost.guests, lost.things) == (2, 2)
    one = await access.lost_with_group(group.id, second)
    assert (one.guests, one.things) == (1, 1)
    none = await access.lost_with_group(group.id, third)
    assert (none.guests, none.things) == (0, 0)


async def test_removing_a_guest_removes_their_memberships_and_grants(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first, second])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await temp_db.execute("DELETE FROM users WHERE id = ?", (first,))
    assert [one.user_id for one in await access.group_members(group.id)] == [second]
    assert await _held(temp_db, first) == set()
    assert await _listed(temp_db) == 1


async def test_a_direct_unshare_of_a_thing_a_group_gives_does_not_hide_it(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, _, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first])
    await access.grant(ObjectType.TAG, world.tag, first, SHARE)
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    (reason,) = await access.reasons_on(ObjectType.TAG, world.tag)
    assert reason.direct and [name for _, name in reason.groups] == ["Friends"]
    await access.revoke(ObjectType.TAG, world.tag, first, SHARE)
    assert await _sees(access, first, world.solo) == {world.solo}
    (reason,) = await access.reasons_on(ObjectType.TAG, world.tag)
    assert not reason.direct and [name for _, name in reason.groups] == ["Friends"]
    # Shared directly again it is theirs again, and outlives the group.
    await access.grant(ObjectType.TAG, world.tag, first, SHARE)
    await access.remove_group(group.id)
    assert await _held(temp_db, first) == {("tag", world.tag, "share")}
    # And a direct unshare with no group behind it removes the row, as it always did.
    await access.revoke(ObjectType.TAG, world.tag, first, SHARE)
    assert await _held(temp_db, first) == set()


async def test_an_admin_is_never_a_member(
    temp_db: Database, access: Repository, actors: Actors, guests: tuple[str, str, str]
) -> None:
    group = await access.create_group("Friends")
    assert await access.add_to_group(group.id, [actors.admin.id, "nobody", guests[0]]) == [
        guests[0]
    ]
    assert [one.user_id for one in await access.group_members(group.id)] == [guests[0]]
    assert await access.add_to_group("no-such-group", [guests[1]]) == []


async def test_a_thing_that_goes_is_taken_from_every_group(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, late, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.give_group(group.id, ObjectType.ITEM, world.loose, SHARE)
    await access.forget_object(ObjectType.TAG, world.tag)
    await access.forget_items([world.loose])
    assert await _held(temp_db, first) == set()
    # A guest who joins later is not given a thing that is gone.
    await access.add_to_group(group.id, [late])
    assert await _held(temp_db, late) == set()
    (listed,) = await access.guest_groups()
    assert (listed.members, listed.things) == (2, 0)


async def test_a_groups_name_is_unique_whatever_its_case(access: Repository) -> None:
    made = await access.create_group("  Close   Friends ")
    assert made.name == "Close Friends"
    assert folded(" CLOSE  friends") == "close friends"
    with pytest.raises(GroupNameTaken):
        await access.create_group("close friends")
    other = await access.create_group("Family")
    with pytest.raises(GroupNameTaken):
        await access.rename_group(other.id, "CLOSE FRIENDS")
    assert await access.rename_group(other.id, "Relatives")
    assert not await access.rename_group("no-such-group", "Anything")
    assert [one.name for one in await access.guest_groups()] == ["Close Friends", "Relatives"]
    assert [one.name for one in await access.guest_groups(other.id)] == ["Relatives"]


class _Recorded:
    """A connection that notes the order its statements ran in."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection
        self.ran: list[str] = []

    async def execute(self, sql: str, *args: object) -> object:
        self.ran.append(" ".join(sql.split())[:24])
        return await self._connection.execute(sql, *args)

    async def execute_fetchall(self, sql: str, *args: object) -> object:
        self.ran.append(" ".join(sql.split())[:24])
        return await self._connection.execute_fetchall(sql, *args)


async def test_every_start_removes_a_grant_with_no_reason_before_it_adds_a_missing_one(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first, second])
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE)
    await access.grant(ObjectType.PERSON, world.person, second, SHARE)
    right = await _rows(temp_db, _GRANTS)
    seen = [await _rows(temp_db, sql) for sql in _VERDICT]
    # A membership lost behind the rules leaves a row no group gives, a grant row lost leaves a
    # group's promise unkept, and a grant nothing lists is somebody's own and stays.
    await temp_db.execute(
        "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_type = 'tag'", (first,)
    )
    stray = new_id()
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'collection', ?, ?, 'share', 0)",
        (stray, world.collection, second),
    )
    await temp_db.execute("INSERT INTO acl_grants_by_group (grant_id) VALUES (?)", (stray,))
    async with temp_db.write() as connection:
        recorded = _Recorded(connection)
        await groups.keep_true(recorded)  # type: ignore[arg-type]
    assert await _rows(temp_db, _GRANTS) == right
    assert [await _rows(temp_db, sql) for sql in _VERDICT] == seen
    writes = [one for one in recorded.ran if one.startswith(("DELETE", "INSERT"))]
    assert writes[0].startswith("DELETE FROM acl_grants")
    assert all(one.startswith("INSERT") for one in writes[1:]) and len(writes) == 3
    # Nothing wrong, nothing written.
    async with temp_db.write() as connection:
        again = _Recorded(connection)
        await groups.keep_true(again)  # type: ignore[arg-type]
    assert [one for one in again.ran if one.startswith("INSERT")] == []
    assert await _rows(temp_db, _GRANTS) == right


async def test_the_invariant_waits_for_its_tables(tmp_path: Path) -> None:
    bare = Database(tmp_path / "bare.sqlite3")
    await bare.connect()
    try:
        async with bare.write() as connection:
            await groups.keep_true(connection)
    finally:
        await bare.close()


_KINDS = (
    (ObjectType.GLOBAL, None),
    (ObjectType.ROOT, "root"),
    (ObjectType.FOLDER, "top"),
    (ObjectType.FOLDER, "leaf"),
    (ObjectType.ITEM, "solo"),
    (ObjectType.ITEM, "loose"),
    (ObjectType.TAG, "tag"),
    (ObjectType.PERSON, "person"),
    (ObjectType.COLLECTION, "collection"),
    (ObjectType.PHOTO_SET, "photo_set"),
    (ObjectType.SITE, "site"),
    (ObjectType.SONG, "song"),
)

Key = tuple[ObjectType, str | None, str, Effect]


class _Intent:
    """What was asked for, kept apart from either database: direct grants, and groups."""

    def __init__(self) -> None:
        self.direct: set[Key] = set()
        self.members: dict[str, set[str]] = {}
        self.given: dict[str, set[tuple[ObjectType, str | None, Effect]]] = {}

    def wanted(self) -> set[Key]:
        """The direct grants, and each group grant as one direct grant per current member."""
        by_group = {
            (kind, thing, user, effect)
            for group, users in self.members.items()
            for user in users
            for kind, thing, effect in self.given[group]
        }
        return self.direct | by_group


async def _user(db: Database, user_id: str) -> None:
    await db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at, disabled)"
        " VALUES (?, ?, 'x', 'guest', 0, 0)",
        (user_id, f"guest-{user_id}"),
    )


async def _replay(twin: Repository, db: Database, intent: _Intent, standing: set[Key]) -> None:
    """Bring the twin to the same intent with direct grants and nothing else."""
    wanted = intent.wanted()
    for kind, thing, user, effect in sorted(standing - wanted, key=repr):
        await twin.revoke(kind, thing, user, effect)
    for kind, thing, user, effect in sorted(wanted - standing, key=repr):
        await twin.grant(kind, thing, user, effect)
    standing.clear()
    standing.update(wanted)
    assert await _rows(db, "SELECT COUNT(*) FROM acl_groups") == [(0,)]


@pytest.mark.parametrize("seed", [11, 23, 37, 41, 59, 73])
async def test_groups_leave_exactly_what_direct_grants_alone_would(
    seed: int,
    temp_db: Database,
    access: Repository,
    content_store: ContentStore,
    tmp_path: Path,
) -> None:
    """Random groups, members, grants and removals: after every write the grants and the stored
    verdict are the ones the same intent written as direct grants alone leaves."""
    other = Database(tmp_path / "twin.sqlite3")
    await other.connect()
    try:
        await other.initialize_schema()
        twin = Repository(other, content_store)
        built = World(**{name: new_id() for name in World.__slots__})
        await build_world(temp_db, built)
        await build_world(other, built)
        things = [
            (kind, None if name is None else str(getattr(built, name))) for kind, name in _KINDS
        ]
        rng = random.Random(seed)
        intent, standing, users, writes = _Intent(), set[Key](), list[str](), 0
        for _ in range(4):
            users.append(new_id())
            await _user(temp_db, users[-1])
            await _user(other, users[-1])
        for _step in range(70):
            await _one_step(rng, access, temp_db, other, intent, users, things)
            await _replay(twin, other, intent, standing)
            writes += 1
            assert await _rows(temp_db, _GRANTS) == await _rows(other, _GRANTS)
            for sql in _VERDICT:
                assert await _rows(temp_db, sql) == await _rows(other, sql), sql
        assert writes == 70
    finally:
        await other.close()


async def _one_step(
    rng: random.Random,
    access: Repository,
    db: Database,
    other: Database,
    intent: _Intent,
    users: list[str],
    things: list[tuple[ObjectType, str | None]],
) -> None:
    """One random write to the database with groups, and the same change to the intent."""
    act = rng.choice(
        (
            "group",
            "join",
            "join",
            "leave",
            "give",
            "give",
            "take",
            "direct",
            "undirect",
            "ungroup",
            "guest gone",
        )
    )
    kind, thing = rng.choice(things)
    effect = rng.choice((SHARE, SHARE, RESTRICT))
    user = rng.choice(users)
    known = sorted(intent.members)
    group = rng.choice(known) if known else None
    if act == "group" or group is None:
        made = await access.create_group(f"Group {new_id()}")
        intent.members[made.id], intent.given[made.id] = set(), set()
    elif act == "join":
        await access.add_to_group(group, [user])
        intent.members[group].add(user)
    elif act == "leave":
        await access.take_out_of_group(group, [user])
        intent.members[group].discard(user)
    elif act == "give":
        await access.give_group(group, kind, thing, effect)
        intent.given[group].add((kind, thing, effect))
    elif act == "take":
        await access.take_from_group(group, kind, thing, effect)
        intent.given[group].discard((kind, thing, effect))
    elif act == "direct":
        await access.grant(kind, thing, user, effect)
        intent.direct.add((kind, thing, user, effect))
    elif act == "undirect":
        await access.revoke(kind, thing, user, effect)
        intent.direct.discard((kind, thing, user, effect))
    elif act == "ungroup":
        await access.remove_group(group)
        del intent.members[group], intent.given[group]
    else:
        for database in (db, other):
            await database.execute("DELETE FROM users WHERE id = ?", (user,))
        intent.direct = {one for one in intent.direct if one[2] != user}
        for members in intent.members.values():
            members.discard(user)
        users.remove(user)
        users.append(new_id())
        await _user(db, users[-1])
        await _user(other, users[-1])


async def test_a_folder_made_its_own_library_folder_keeps_why_each_guest_reached_it(
    temp_db: Database, access: Repository, world: World, guests: tuple[str, str, str]
) -> None:
    first, second, _ = guests
    group = await access.create_group("Friends")
    await access.add_to_group(group.id, [first, second])
    await access.give_group(group.id, ObjectType.FOLDER, world.top, SHARE)
    await access.grant(ObjectType.ROOT, world.root, second, SHARE)
    change = FolderChange(
        id=new_id(),
        folder_id=world.leaf,
        from_root_id=world.root,
        from_rel_path="top/mid/leaf",
        to_root_id=new_id(),
        to_abs_path="C:/disk/leaf",
        step=FolderStep.INTENT,
    )
    async with temp_db.write() as connection:
        await rehoming._give_what_reached_it(connection, change, now=5)
    given = ("folder", world.leaf, "share")
    assert given in await _held(temp_db, first) and given in await _held(temp_db, second)
    assert [one.name for one in await access.groups_on(ObjectType.FOLDER, world.leaf)] == [
        "Friends"
    ]
    # The group's alone for the first guest, the second's own as well: only the first loses it.
    await access.take_out_of_group(group.id, [first, second])
    assert await _held(temp_db, first) == set()
    assert given in await _held(temp_db, second)


def _named(kind: str, thing: str, name: str | None = None) -> Named:
    return Named(kind, thing, name)


async def test_a_share_with_a_group_is_one_line_however_many_guests_it_holds(
    temp_db: Database,
    access: Repository,
    world: World,
    actors: Actors,
    guests: tuple[str, str, str],
) -> None:
    first, second, third = guests
    group = await access.create_group("Friends")
    to = _named("guest_group", group.id, group.name)

    def joined(added: list[str]) -> Recording:
        return Recording(
            user_id=actors.admin.id,
            verb="added",
            subjects=tuple(_named("login", one) for one in added),
            object=to,
        )

    await access.add_to_group(group.id, [first, second], said=joined)
    shared = Recording(
        user_id=actors.admin.id, verb="shared", subjects=(_named("tag", world.tag),), object=to
    )
    await access.give_group(group.id, ObjectType.TAG, world.tag, SHARE, said=lambda _: shared)
    await access.grant(ObjectType.TAG, world.tag, third, SHARE)
    written = await _rows(
        temp_db, "SELECT verb, object_kind FROM workbench_decisions ORDER BY decided_at, id"
    )
    assert sorted(written) == [("added", "guest_group"), ("shared", "guest_group")]
    # The tag's own thread: the group once, and the guest it was shared with themselves.
    lines = [
        text_of(one.pieces)
        for one in await _grant_events(temp_db, actors.admin, named("tag", world.tag, "poolside"))
    ]
    assert len(lines) == 2
    assert sum("the group Friends" in one for one in lines) == 1
    assert sum("with guest " in one for one in lines) == 1
    assert "You shared the tag poolside with the group Friends" in lines
    # Nobody added, nothing said.
    await access.add_to_group(
        group.id, [first], said=lambda added: joined(added) if added else None
    )
    assert len(await _rows(temp_db, "SELECT id FROM workbench_decisions")) == 2


def test_the_feed_says_each_act_on_a_group_in_its_own_words() -> None:
    said = {
        ("shared", "guest_group", "tag", True): "{by} shared {the subjects} with {the object}",
        ("unshared", "guest_group", "tag", True): (
            "{by} stopped sharing {the subjects} with {the object}"
        ),
        ("added", "guest_group", "login", True): "{by} added {the subjects} to {the object}",
        (
            "removed",
            "login",
            "guest_group",
            True,
        ): "{by} removed {the object} from {the subjects}",
        ("removed", None, "guest_group", False): "{by} removed {the subjects}",
        ("added", None, "guest_group", False): "{by} created {the subjects}",
        # The kind is said by `sentences_things`, so a guest is a guest and two groups are "2".
        ("shared", "login", "tag", True): "{by} shared {the subjects} with {the object}",
    }
    for (verb, object_kind, first_kind, has_object), line in said.items():
        assert _template(verb, object_kind, first_kind, has_object) == line
    assert text_of(shared_with(None, "Friends", "the tag poolside", share=False, group=True)) == (
        "The tag poolside was kept private from the group Friends"
    )


async def test_creating_a_group_is_a_line_in_history_and_a_taken_name_writes_none(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    made = await access.create_group_by(actors.admin.id, "Friends")
    written = await _rows(
        temp_db, "SELECT verb, object_kind, user_id FROM workbench_decisions ORDER BY id"
    )
    assert written == [("added", None, actors.admin.id)]
    named = await _rows(temp_db, "SELECT kind, subject_id, name FROM workbench_decision_subjects")
    assert named == [("guest_group", made.id, "Friends")]

    with pytest.raises(GroupNameTaken):
        await access.create_group_by(actors.admin.id, "friends")
    assert len(await _rows(temp_db, "SELECT id FROM workbench_decisions")) == 1
