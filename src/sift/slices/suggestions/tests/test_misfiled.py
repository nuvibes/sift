# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking back the names a folder pass gave files under a folder named for somebody else.

A name goes only where that person has no face on the file and none elsewhere in its archive, and
no copy of the file sits where the name is right. A folder that names the same person in another
spelling is left alone. Each folder taken back is one History line with an Undo, its standing
answer is dropped and refused, and a second run finds nothing.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Repository, Viewer, add_alias_on, attribute_assets_on
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces import Store as FaceStore
from sift.slices.suggestions import misfiled as misfiled_module
from sift.slices.suggestions.misfiled import FolderToPutRight, MisfiledNames
from sift.slices.suggestions.misfiled_places import Places
from sift.slices.suggestions.misfiled_rule import (
    FolderClaim,
    account_shaped,
    misfiled,
    same_person_written,
    squashed,
    weigh,
    written_inside,
)
from sift.slices.suggestions.queue import FiledQueue
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.store import Store
from sift.slices.suggestions.tests.conftest import FakeFaces, FakePreferences, Library
from sift.slices.workbench.store import Store as DecisionStore
from sift.testing.writes import Writes

pytestmark = pytest.mark.integration

ROOT = "01HX0000000000000000000R01"
HERS = "01HX0000000000000000000P01"


def claim(
    *chain: str, names: tuple[str, ...] = (), named_by: frozenset[str] = frozenset()
) -> FolderClaim:
    return FolderClaim(
        place=(ROOT, "/".join(chain[1:])), names=names, named_by=named_by, chain=chain
    )


class TestTheRule:
    def test_a_folder_named_for_somebody_else_misfiles_her(self) -> None:
        here = claim("Media", "Orla Fennimore", names=("Orla Fennimore",))
        assert misfiled(here, HERS, ("Nadia Vance",))

    def test_a_folder_named_for_her_or_naming_nobody_does_not(self) -> None:
        hers = claim("Media", "Nadia Vance", names=("Nadia Vance",), named_by=frozenset({HERS}))
        assert not misfiled(hers, HERS, ("Nadia Vance",))
        assert not misfiled(claim("Media", "2019"), HERS, ("Nadia Vance",))

    def test_the_folders_left_alone_as_the_same_person_written_differently(self) -> None:
        """A pair filed under one member's folder (a family name in hers), a shorter form of her
        name, and her name written inside the folder's."""
        pair = claim("Media", "Linnea Kastellan", names=("Linnea Kastellan",))
        assert not misfiled(pair, HERS, ("Wren Kastellan",))
        shorter = claim("Media", "Orla", "Extras", names=("Extras",))
        assert not misfiled(shorter, HERS, ("Orla Venn",))
        inside = claim("Media", "The QuillMossCut", names=("The QuillMossCut",))
        assert not misfiled(inside, HERS, ("Ada Example", "quillmoss"))

    def test_a_shared_given_name_is_somebody_else(self) -> None:
        """The folder's family name is her given name: two people, not one."""
        given = claim("Media", "Juno Pell", names=("Juno Pell",))
        assert misfiled(given, HERS, ("Pell Arden",))
        # Nor is a shared particle, or a folder that only begins like her.
        assert misfiled(claim("Media", "Ava Lin", names=("Ava Lin",)), HERS, ("Al Lin",))
        assert misfiled(
            claim("Media", "Orla Fennimore", names=("Orla Fennimore",)), HERS, ("Orla",)
        )

    def test_the_pieces_of_the_rule(self) -> None:
        assert squashed("orla_fennimore") == squashed("Orla Fennimore") == "orlafennimore"
        assert account_shaped("harlowquin") and not account_shaped("Harlow Quin")
        assert not same_person_written(("Al Lin",), ("", "Ava Lin"))
        assert same_person_written(("Nadia Vance",), ("Media", "nadiavance2"))
        assert written_inside("babenadiavance", ("Nadia Vance",))
        assert not written_inside("nadia", ("Nadia Vance", "Nadia"))

    def test_a_name_is_kept_for_the_first_reason_in_order(self) -> None:
        """Her face on the file, then her face in its archive, then a copy where it is right."""
        weighed = weigh(
            ["a", "b", "c", "d", "e"],
            with_face={"a"},
            archives_of={"b": {(ROOT, "x.zip")}, "c": {(ROOT, "y.zip")}},
            archives_with_face={(ROOT, "x.zip")},
            right_copy={"a", "b", "d"},
        )
        assert weighed.remove == ("c", "e")
        assert (weighed.face_on_file, weighed.face_in_archive, weighed.right_copy) == (1, 1, 1)


# --- a library ------------------------------------------------------------------------------------

_ON = "SELECT person_id FROM asset_people WHERE asset_id = ?"


async def person(db: Database, name: str) -> str:
    person_id = new_id()
    await db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person_id, name)
    )
    return person_id


async def on(db: Database, asset_id: str) -> set[str]:
    return {str(row["person_id"]) for row in await db.fetch_all(_ON, (asset_id,))}


async def face(db: Database, asset_id: str, person_id: str, attribution: str = "matched") -> None:
    await db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, created_at,"
        " person_id, attribution) VALUES (?, ?, 0, 0, 1, 1.0, 0, ?, ?)",
        (new_id(), asset_id, person_id, attribution),
    )


async def filed_by_folder(db: Database, asset_ids: list[str], person_id: str) -> None:
    async with db.write() as connection:
        await attribute_assets_on(
            connection, asset_ids=asset_ids, person_id=person_id, source="folder"
        )


class World:
    """One folder named for somebody else filed under Nadia Vance, and the cases around it."""

    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.nadia = self.pair = self.folder = ""


@pytest.fixture
async def world(
    temp_db: Database, store: Store, library: Library, add_file: Callable[..., Any]
) -> World:
    made = World()
    made.nadia = await person(temp_db, "Nadia Vance")
    made.pair = await person(temp_db, "Wren Kastellan")
    for key, rel_path in {
        "plain": "Orla Fennimore/plain.jpg",
        "her_face": "Orla Fennimore/her_face.jpg",
        "zip_face": "Orla Fennimore/set.jpg",
        "zip_plain": "Orla Fennimore/set_two.jpg",
        "copied": "Orla Fennimore/copied.jpg",
        "pair": "Linnea Kastellan/pair.jpg",
    }.items():
        made.files[key] = (await add_file(library, rel_path)).asset.id
    # Two members of one archive, sitting in the folder that holds it, as a scan records them.
    for key, member in (("zip_face", "01.jpg"), ("zip_plain", "02.jpg")):
        await temp_db.execute(
            "UPDATE asset_locations SET rel_path = ?, archive_rel_path = ? WHERE asset_id = ?",
            (f"Orla Fennimore/set.zip/{member}", "Orla Fennimore/set.zip", made.files[key]),
        )
    # A second copy of one file in her own folder, where the name is right.
    folder = await temp_db.fetch_one("SELECT id FROM folders WHERE rel_path = 'Orla Fennimore'")
    assert folder is not None
    made.folder = str(folder["id"])
    own = await store.database.fetch_one("SELECT id FROM folders WHERE rel_path = ''")
    await add_file(library, "Nadia Vance/elsewhere.jpg")
    await temp_db.execute(
        "UPDATE asset_locations SET asset_id = ? WHERE rel_path = 'Nadia Vance/elsewhere.jpg'",
        (made.files["copied"],),
    )
    assert own is not None
    await filed_by_folder(temp_db, [made.files[k] for k in made.files if k != "pair"], made.nadia)
    await filed_by_folder(temp_db, [made.files["pair"]], made.pair)
    await face(temp_db, made.files["her_face"], made.nadia, "confirmed")
    await face(temp_db, made.files["zip_face"], made.nadia, "suggested")
    async with temp_db.write() as connection:
        await store.remember_folder_person_on(
            connection, folder_id=made.folder, person_id=made.nadia
        )
        await add_alias_on(connection, person_id=made.pair, alias="the Kastellans")
    return made


class _NoCards:
    def __init__(self) -> None:
        self.withdrawn: list[tuple[str, str]] = []

    async def withdraw_proposals(self, folder_id: str, person_id: str) -> int:
        self.withdrawn.append((folder_id, person_id))
        return 0


@pytest.fixture
def cards() -> _NoCards:
    return _NoCards()


@pytest.fixture
async def misfiled_names(
    store: Store, temp_db: Database, admin: Viewer, cards: _NoCards
) -> MisfiledNames:
    return MisfiledNames(store, proposals=cards, recorder=DecisionStore(temp_db), user_id=admin.id)


def _noted(lines: list[str]) -> Callable[[str], None]:
    return lines.append


async def _lines(db: Database) -> list[dict[str, Any]]:
    rows = await db.fetch_all(
        "SELECT title, payload FROM workbench_decisions WHERE queue = 'filed' ORDER BY decided_at"
    )
    return [{"title": str(row["title"]), **json.loads(str(row["payload"]))} for row in rows]


class TestTakingThemBack:
    async def test_the_plan_takes_off_only_what_nothing_keeps(
        self, misfiled_names: MisfiledNames, world: World
    ) -> None:
        planned = await misfiled_names.plan()
        assert [(one.place, one.person) for one in planned] == [("Orla Fennimore", "Nadia Vance")]
        [one] = planned
        assert one.remove == (world.files["plain"],)
        assert (one.face_on_file, one.face_in_archive, one.kept_elsewhere) == (2, 1, 1)
        assert one.standing and not one.resuming and one.folder_id == world.folder

    async def test_a_run_takes_them_off_refuses_the_folder_and_writes_one_line(
        self,
        misfiled_names: MisfiledNames,
        world: World,
        temp_db: Database,
        store: Store,
        cards: _NoCards,
    ) -> None:
        said: list[str] = []
        done = await misfiled_names.put_right(await misfiled_names.plan(), said=_noted(said))
        assert (done.folders, done.removed) == (1, 1)
        assert world.nadia not in await on(temp_db, world.files["plain"])
        for kept in ("her_face", "zip_face", "zip_plain", "copied"):
            assert world.nadia in await on(temp_db, world.files[kept]), kept
        assert world.pair in await on(temp_db, world.files["pair"])
        assert (world.folder, world.nadia) in await store.folder_refusals()
        assert not await store.folder_person_stands(world.folder, world.nadia)
        [line] = await _lines(temp_db)
        assert line["title"] == "Removed 1 file in the folder Orla Fennimore from Nadia Vance"
        assert (line["kind"], line["assets"], line["linked"], line["refused"]) == (
            "taken_back",
            [world.files["plain"]],
            True,
            True,
        )
        assert cards.withdrawn == [(world.folder, world.nadia)]
        indexed = await temp_db.fetch_one(
            "SELECT people FROM assets_fts WHERE asset_id = ?", (world.files["plain"],)
        )
        assert indexed is not None and "Nadia" not in str(indexed["people"] or "")
        assert said and "1 removed" in said[0]

    async def test_a_second_run_finds_nothing(
        self, misfiled_names: MisfiledNames, world: World
    ) -> None:
        await misfiled_names.put_right(await misfiled_names.plan(), said=_noted([]))
        again = await misfiled_names.plan()
        assert not [one for one in again if one.acts]

    async def test_the_next_folder_pass_puts_nothing_back(
        self,
        misfiled_names: MisfiledNames,
        world: World,
        temp_db: Database,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        name_folders: Callable[[], Any],
    ) -> None:
        await misfiled_names.put_right(await misfiled_names.plan(), said=_noted([]))
        await name_folders()
        # Her recognized faces are still most of the folder: only the refusal holds it.
        faces.looked = {"Orla Fennimore": (5, 5)}
        faces.named_here = {"Orla Fennimore": {world.nadia: 5}}
        service = SuggestionService(
            store=store, access=access, faces=faces, preferences=FakePreferences()
        )
        await temp_db.execute("DELETE FROM folder_passes")
        await service.rebuild()
        assert world.nadia not in await on(temp_db, world.files["plain"])
        assert not await store.folder_person_stands(world.folder, world.nadia)

    async def test_a_face_named_afterwards_puts_the_name_back(
        self, misfiled_names: MisfiledNames, world: World, temp_db: Database, settings: Any
    ) -> None:
        await misfiled_names.put_right(await misfiled_names.plan(), said=_noted([]))
        await face(temp_db, world.files["plain"], world.nadia, "confirmed")
        await FaceStore(temp_db, data_dir=settings.data_dir).reconcile_people_of(
            [world.files["plain"]]
        )
        assert world.nadia in await on(temp_db, world.files["plain"])

    async def test_the_undo_on_its_line_puts_the_names_back(
        self,
        misfiled_names: MisfiledNames,
        world: World,
        temp_db: Database,
        store: Store,
        service: SuggestionService,
        admin: Viewer,
    ) -> None:
        await misfiled_names.put_right(await misfiled_names.plan(), said=_noted([]))
        row = await temp_db.fetch_one(
            "SELECT id, payload FROM workbench_decisions WHERE queue = 'filed'"
        )
        assert row is not None
        assert await FiledQueue(service).reverse(admin, str(row["id"]), str(row["payload"]))
        assert world.nadia in await on(temp_db, world.files["plain"])
        assert await store.folder_person_stands(world.folder, world.nadia)


class TestCutShort:
    async def test_a_run_cut_short_is_finished_by_the_next_with_one_line(
        self,
        misfiled_names: MisfiledNames,
        temp_db: Database,
        store: Store,
        library: Library,
        add_file: Callable[..., Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(misfiled_module, "PRESS_FIRST_PAGE", 1)
        monkeypatch.setattr(misfiled_module, "PRESS_MOST_PAGE", 1)
        nadia = await person(temp_db, "Nadia Vance")
        files = [(await add_file(library, f"Orla Fennimore/{n}.jpg")).asset.id for n in range(3)]
        await filed_by_folder(temp_db, files, nadia)
        writes = Writes(temp_db, monkeypatch)
        # The line and its answer, one page, then the cut.
        writes.fail_at = 3
        with pytest.raises(RuntimeError):
            await misfiled_names.put_right(await misfiled_names.plan(), said=_noted([]))
        still = [one for one in files if nadia in await on(temp_db, one)]
        assert len(still) == 2
        [resumed] = await misfiled_names.plan()
        assert resumed.resuming and len(resumed.remove) == 2
        writes.fail_at = 0
        await misfiled_names.put_right([resumed], said=_noted([]))
        assert not any([nadia in await on(temp_db, one) for one in files])
        [line] = await _lines(temp_db)
        assert sorted(line["assets"]) == sorted(files)


class TestGoneFolders:
    async def test_a_folder_gone_with_its_files_is_judged_by_its_path(
        self,
        misfiled_names: MisfiledNames,
        temp_db: Database,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        nadia = await person(temp_db, "Nadia Vance")
        gone = (await add_file(library, "Orla Fennimore/gone.jpg")).asset.id
        await filed_by_folder(temp_db, [gone], nadia)
        await temp_db.execute(
            "UPDATE asset_locations SET status = 'missing', folder_id = NULL WHERE asset_id = ?",
            (gone,),
        )
        await temp_db.execute("DELETE FROM folders WHERE rel_path = 'Orla Fennimore'")
        [planned] = await misfiled_names.plan()
        assert planned.folder_id is None and planned.held_under is not None
        await misfiled_names.put_right([planned], said=_noted([]))
        assert nadia not in await on(temp_db, gone)
        [line] = await _lines(temp_db)
        assert line["folder_id"] == planned.held_under and not line["refused"]


def test_a_folder_to_put_right_acts_only_with_something_to_do() -> None:
    quiet = FolderToPutRight(
        folder_id="f",
        place="p",
        shown="p",
        held_under="f",
        person_id=HERS,
        person="Nadia Vance",
        remove=(),
        face_on_file=1,
        face_in_archive=0,
        kept_elsewhere=0,
        standing=False,
        resuming=False,
    )
    assert not quiet.acts


class TestReadingPlaces:
    async def test_a_place_is_read_as_the_pass_reads_its_folder(self, store: Store) -> None:
        places = Places(
            store=store,
            known=(),
            sites=(),
            rejected=set(),
            by_place={(ROOT, "Orla Fennimore/2019"): "f", (ROOT, "2019"): "g"},
            root_names={ROOT: "Media"},
            spellings={HERS: ("Nadia Vance", "nadiav")},
        )
        # A library with no folder of its own has no path to read.
        assert await places.claim_at(("elsewhere", "Orla Fennimore")) is None
        # The name's folder is gone, so the folder that is there stands for it.
        kept = await places.claim_at((ROOT, "Orla Fennimore/2019"))
        assert kept is not None and kept.place == (ROOT, "Orla Fennimore/2019")
        assert kept.names == ("Orla Fennimore",)
        again = await places.claim_at((ROOT, "Orla Fennimore/2020"))
        assert again is not None and again.place == (ROOT, "Orla Fennimore")
        nameless = await places.claim_at((ROOT, "2019"))
        assert nameless is not None and not nameless.names

    async def test_an_account_name_names_only_who_is_written_inside_it(self, store: Store) -> None:
        places = Places(
            store=store,
            known=(),
            sites=(),
            rejected=set(),
            by_place={},
            root_names={ROOT: "Media"},
            spellings={HERS: ("Nadia Vance",)},
        )
        hers = await places.claim_at((ROOT, "babenadiavance"))
        assert hers is not None and hers.names and hers.named_by == {HERS}
        nobody = await places.claim_at((ROOT, "harlowquin"))
        assert nobody is not None and not nobody.names and not nobody.named_by


async def test_without_a_recorder_nothing_is_written_to_history(
    store: Store, temp_db: Database, world: World, cards: _NoCards
) -> None:
    quiet = MisfiledNames(store, proposals=cards, recorder=None, user_id="u")
    done = await quiet.put_right(await quiet.plan(), said=_noted([]))
    assert done.removed == 1 and not await _lines(temp_db)


async def test_a_standing_answer_that_is_right_stays(
    misfiled_names: MisfiledNames, world: World, temp_db: Database, store: Store
) -> None:
    pair = await temp_db.fetch_one("SELECT id FROM folders WHERE rel_path = 'Linnea Kastellan'")
    assert pair is not None
    async with temp_db.write() as connection:
        await store.remember_folder_person_on(
            connection, folder_id=str(pair["id"]), person_id=world.pair
        )
    await misfiled_names.put_right(await misfiled_names.plan(), said=_noted([]))
    assert await store.folder_person_stands(str(pair["id"]), world.pair)


@pytest.mark.parametrize("by", ["Added", "Sift added"])
async def test_a_file_in_two_such_folders_is_taken_back_under_the_one_that_filed_it(
    by: str,
    misfiled_names: MisfiledNames,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
) -> None:
    nadia = await person(temp_db, "Nadia Vance")
    one = (await add_file(library, "Orla Fennimore/x.jpg")).asset.id
    await add_file(library, "Juno Pell/x2.jpg")
    await temp_db.execute(
        "UPDATE asset_locations SET asset_id = ? WHERE rel_path = 'Juno Pell/x2.jpg'", (one,)
    )
    await filed_by_folder(temp_db, [one], nadia)
    [planned] = await misfiled_names.plan()
    # With no filing record, the first of the two by name.
    assert planned.place == "Juno Pell"
    await temp_db.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at)"
        " VALUES (?, 'filed', ? || ' 1 file in the folder Orla Fennimore to Nadia Vance', '', ?, 1)",
        (new_id(), by, json.dumps({"kind": "silent", "person_id": nadia, "assets": [one]})),
    )
    await temp_db.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at)"
        " VALUES (?, 'filed', 'something else', '', '[]', 2)",
        (new_id(),),
    )
    [planned] = await misfiled_names.plan()
    assert planned.place == "Orla Fennimore" and planned.remove == (one,)
