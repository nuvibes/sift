# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whatever is written and in whatever order, an answer read through its keeping is the answer
read with nothing kept; a write to nothing a user is shown moves nothing of theirs; and a write
that moves what a guest is shown tells them."""

from __future__ import annotations

import random
from collections.abc import AsyncIterator
from typing import Any, cast

import pytest

# For its side effect: registering the table History is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import changes
from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    Where,
    by_user,
    index_new_assets,
)
from sift.kernel.access.catalog.people import attribute_to_person, detach_person_on
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, ChangeBus, announce, telling
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.browse.service import BrowseService
from sift.slices.browse.tests.test_kept_for_one_viewer import _file
from sift.slices.tags_ratings.service import TagService
from sift.testing.fixtures import Actors, create_user

SEEDS = (1, 2, 3, 4, 5)
WRITES = 24

_WORDED = AssetFilter(where=AllOf((Where("text_match"),)), text="zqxv")
# Asked of a file's own row, so its question is the same whichever files answer it: the total a
# continued page carries is kept on the user's mark and nothing else.
_VIDEOS = AssetFilter(where=AllOf((Where("media_type", ("video",)),)))

_KINDS = (
    *("import", "import", "share", "share", "unshare", "tag", "tag", "untag"),
    *("share tag", "rename", "an admin's", "share person", "under person", "under person"),
    *("unshare tag", "unshare person", "off person", "off person", "forget"),
)


@pytest.fixture
async def bus() -> AsyncIterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    try:
        yield listening
    finally:
        changes.listens(None)


class _Library:
    """A small library, three users, and the writes drawn from."""

    def __init__(
        self,
        db: Database,
        access: Repository,
        content: ContentStore,
        viewers: list[Viewer],
        root: str,
    ) -> None:
        self.db, self.access, self.content, self.root = db, access, content, root
        self.admin, *self.guests = viewers
        self.tags = TagService(db, access)
        self.files: list[str] = []
        self.tag_ids: list[str] = []
        self.person = ""
        self.kept = self._service()

    def _service(self) -> BrowseService:
        return BrowseService(
            self.db, Repository(self.db, cast(Any, None)), cast(Any, None), cast(Any, None)
        )

    async def begin(self) -> None:
        for at in range(8):
            self.files.append(await _file(self.db, self.root, "zqxv" if at % 2 else ""))
        for name in ("dusk", "pier"):
            self.tag_ids.append((await self.tags.create(name, made=by_user(self.admin.id))).id)
        self.person = str(await self._under_the_person(self.files[0]))
        await index_new_assets(self.db)

    async def _under_the_person(self, file: str) -> str | None:
        return await attribute_to_person(
            self.db,
            asset_id=file,
            name="Elina Sorrel",
            create_if_unknown=True,
            made=by_user(self.admin.id),
        )

    async def answers(self, service: BrowseService, viewer: Viewer) -> tuple[object, ...]:
        found: list[object] = []
        for asked in (_WORDED, AssetFilter(where=Where("tags", (self.tag_ids[0],)))):
            page = await service.page(viewer, limit=200, offset=0, asset_filter=asked)
            found.append((sorted(one.asset.id for one in page.items), page.total))
        counted = await service.facets(
            viewer, "tags", asset_filter=_WORDED, hidden_only=False, limit=20
        )
        found.append(sorted((one.value, one.count, one.label) for one in counted))
        return tuple(found)

    async def first_video(self, service: BrowseService, viewer: Viewer) -> str | None:
        """The page whose total a later one carries, and the file that later page starts after."""
        page = await service.page(viewer, limit=1, offset=0, asset_filter=_VIDEOS)
        return page.items[0].asset.id if page.items else None

    async def carried(self, service: BrowseService, viewer: Viewer, after: str | None) -> int:
        """The total of the page continued after a file: carried, where one is kept."""
        if after is None:
            return 0
        page = await service.page(viewer, limit=1, offset=0, asset_filter=_VIDEOS, after=after)
        return page.total

    async def _forget(self, file: str) -> None:
        places = await self.db.fetch_all(
            "SELECT id FROM asset_locations WHERE asset_id = ?", (file,)
        )
        await self.content.forget_locations([str(row["id"]) for row in places])
        self.files.remove(file)

    async def write(self, pick: random.Random) -> str:
        """One write, by name. Those ending `unseen` change nothing a guest is shown."""
        kind = pick.choice(_KINDS)
        file, guest = pick.choice(self.files), pick.choice(self.guests)
        tag, actor = pick.choice(self.tag_ids), Actor.user(self.admin.id)
        if kind == "import":
            self.files.append(await _file(self.db, self.root, pick.choice(("zqxv", ""))))
            await index_new_assets(self.db)
            return "unseen"
        if kind == "share":
            await self.access.grant(ObjectType.ITEM, file, guest.id, Effect.SHARE)
        elif kind == "unshare":
            await self.access.revoke(ObjectType.ITEM, file, guest.id, Effect.SHARE)
        elif kind in ("tag", "untag"):
            await self.tags.assign([file], [tag], add=kind == "tag", actor=actor)
        elif kind == "share tag":
            await self.access.grant(ObjectType.TAG, tag, guest.id, Effect.SHARE)
        elif kind == "unshare tag":
            await self.access.revoke(ObjectType.TAG, tag, guest.id, Effect.SHARE)
        elif kind == "share person":
            await self.access.grant(ObjectType.PERSON, self.person, guest.id, Effect.SHARE)
        elif kind == "unshare person":
            await self.access.revoke(ObjectType.PERSON, self.person, guest.id, Effect.SHARE)
        elif kind == "off person":
            async with telling(self.db, EVERY_ADMIN, About.LIBRARY) as connection:
                await detach_person_on(connection, asset_ids=[file], person_id=self.person)
        elif kind == "forget":
            if len(self.files) > 4:
                await self._forget(file)
        elif kind == "under person":
            await self._under_the_person(file)
        elif kind == "rename":
            await self.tags.update(self.admin, tag, f"name {pick.randrange(10_000)}")
        else:
            async with self.db.write() as connection:
                await connection.execute("UPDATE library_roots SET name = name")
                announce(EVERY_ADMIN, About.JOBS)
                announce(EVERY_ADMIN, About.SETTINGS)
            return "unseen"
        return kind


@pytest.fixture
async def library(
    access: Repository,
    content_store: ContentStore,
    actors: Actors,
    temp_db: Database,
    bus: ChangeBus,
) -> _Library:
    from sift.kernel.ids import new_id

    root = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'root', '/l', 0)",
        (root,),
    )
    other = await create_user(temp_db, Role.GUEST)
    made = _Library(temp_db, access, content_store, [actors.admin, actors.guest, other], root)
    await made.begin()
    return made


@pytest.mark.parametrize("seed", SEEDS)
async def test_a_kept_answer_is_the_answer_read_afresh(
    library: _Library, bus: ChangeBus, seed: int
) -> None:
    pick = random.Random(seed)
    viewers = [library.admin, *library.guests]
    for at in range(WRITES):
        for viewer in viewers:
            await library.answers(library.kept, viewer)
        anchors = [await library.first_video(library.kept, one) for one in viewers]
        marks = [bus.mark_for(one.id, admin=False) for one in library.guests]
        before = [await library.answers(library._service(), one) for one in library.guests]
        open_now = [bus.subscribe(one.id) for one in library.guests]

        kind = await library.write(pick)

        said = f"seed {seed}, write {at} ({kind})"
        # Read before any first page is, which would count the total again.
        for viewer, anchor in zip(viewers, anchors, strict=True):
            kept_total = await library.carried(library.kept, viewer, anchor)
            assert kept_total == await library.carried(library._service(), viewer, anchor), (
                f"{said}, {viewer.role}: a carried total is not the total"
            )
        for viewer in viewers:
            kept = await library.answers(library.kept, viewer)
            afresh = await library.answers(library._service(), viewer)
            assert kept == afresh, f"{said}, {viewer.role}"
        after = [await library.answers(library._service(), one) for one in library.guests]
        told = [bool(one.take(as_admin=False).about) for one in open_now]
        for one in open_now:
            bus.release(one)
        now = [bus.mark_for(one.id, admin=False) for one in library.guests]
        if kind == "unseen":
            assert now == marks, f"{said}: a guest's mark moved for nothing of theirs"
            assert after == before
        for at_guest, _guest in enumerate(library.guests):
            if after[at_guest] != before[at_guest]:
                assert told[at_guest], f"{said}: a guest whose answers moved was told nothing"
                assert now[at_guest] != marks[at_guest], f"{said}: their mark stood still"


@pytest.mark.parametrize("effect", [Effect.SHARE, Effect.RESTRICT])
async def test_a_grant_to_a_guest_moves_what_an_admin_is_told_of_sharing(
    library: _Library, effect: Effect
) -> None:
    """The column, a panel read with it, a column filtered by it and a carried total."""
    admin, guest = library.admin, library.guests[0]
    for file in library.files[:3]:
        await library.access.grant(ObjectType.ITEM, file, guest.id, effect)
    decided = AssetFilter(where=Where("shared" if effect is Effect.SHARE else "restricted"))

    async def told(service: BrowseService) -> tuple[object, ...]:
        plain: dict[str, Any] = {"asset_filter": AssetFilter(), "hidden_only": False, "limit": 20}
        return (
            await service.facets(admin, "sharing", **plain),
            await service.facet_columns(admin, ["sharing", "media"], **plain),
            await service.facets(admin, "media", **plain | {"asset_filter": decided}),
        )

    async def carried(service: BrowseService) -> int:
        first = await service.page(admin, limit=1, offset=0, asset_filter=decided)
        await library.access.grant(ObjectType.ITEM, library.files[5], guest.id, effect)
        after = first.items[0].asset.id
        page = await service.page(admin, limit=1, offset=0, asset_filter=decided, after=after)
        return page.total

    before = await told(library.kept)
    for change in (library.access.grant, library.access.revoke):
        await change(ObjectType.ITEM, library.files[4], guest.id, effect)
        now = await told(library.kept)
        assert now == await told(library._service())
        assert (now == before) is (change == library.access.revoke)
    assert await carried(library.kept) == 4
