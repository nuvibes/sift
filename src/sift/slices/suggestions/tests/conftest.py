# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.attribution import FolderFaces, FolderStamp, OddFilesOut
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, LibraryStore, Root
from sift.kernel.db import Connection, Database
from sift.kernel.filed_showing_others import FiledShowingOthers, FilesAnswered
from sift.kernel.ingress import Origin, verify_ingress
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.store import Store
from sift.testing.fixtures import create_user

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


SOMEBODY_KNOWN = "01HX0000000000000000000K01"
NADIA = "01HX0000000000000000000K02"
ONE_JANE = "01HX0000000000000000000J01"
ANOTHER_JANE = "01HX0000000000000000000J02"


@dataclass(frozen=True, slots=True)
class Library:
    root: Root
    path: Path


@dataclass
class FakeFaces:
    on: bool = True
    looked: dict[str, tuple[int, int]] = field(default_factory=dict)
    piles_here: dict[str, dict[str, int]] = field(default_factory=dict)
    named_here: dict[str, dict[str, int]] = field(default_factory=dict)
    dissenting: dict[str, tuple[str, ...]] = field(default_factory=dict)
    stamp: str = "0"
    named_groups: list[tuple[str, str]] = field(default_factory=list)
    unnamed: list[str] = field(default_factory=list)
    names_by: Callable[[str], str] | None = None
    shown_to: Callable[[Viewer, Sequence[str]], Awaitable[set[str]]] | None = None
    contradicts: dict[str, set[str]] = field(default_factory=dict)
    shows: dict[str, set[str]] = field(default_factory=dict)
    taught: list[tuple[tuple[str, ...], str]] = field(default_factory=list)
    untaught: list[tuple[tuple[str, ...], str]] = field(default_factory=list)
    proposed: list[tuple[str, str, str, int, int]] = field(default_factory=list)
    withdrawn: list[tuple[str, str]] = field(default_factory=list)
    others: list[FiledShowingOthers] = field(default_factory=list)
    answered: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)
    started: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list)

    async def looking(self) -> bool:
        return self.on

    async def stamps(self) -> dict[str, FolderStamp]:
        return {}

    async def faces_in(self, folder_id: str) -> FolderFaces:
        name = self.names_by(folder_id) if self.names_by else folder_id
        looked_at, with_faces = self.looked.get(name, (0, 0))
        return FolderFaces(
            looked_at=looked_at,
            with_faces=with_faces,
            piles=dict(self.piles_here.get(name, {})),
            named=dict(self.named_here.get(name, {})),
            portraits={pile: f"face-of-{pile}" for pile in self.piles_here.get(name, {})},
        )

    async def odd_files_out(
        self, viewer: Viewer, folder_ids: Sequence[str], *, limit: int, offset: int = 0
    ) -> dict[str, OddFilesOut]:
        assert self.shown_to is not None, "a test that reads the queue names its folders first"
        named = {one: self.names_by(one) if self.names_by else one for one in folder_ids}
        every = [file for name in named.values() for file in self.dissenting.get(name, ())]
        shown = await self.shown_to(viewer, every)
        found = {}
        for one, name in named.items():
            odd = sorted(set(self.dissenting.get(name, ())) & shown)
            piles = self.piles_here.get(name, {})
            found[one] = OddFilesOut(
                files=odd[offset : offset + limit],
                total=len(odd),
                looked_at=self.looked.get(name, (0, 0))[0],
                leading=max(piles, key=lambda pile: (piles[pile], pile), default=None),
                portraits={pile: f"face-of-{pile}" for pile in piles},
            )
        return found

    async def name_group(self, connection: Connection, group_id: str, person_id: str) -> int:
        return len(await self.name_group_recording(connection, group_id, person_id))

    async def name_group_recording(
        self, connection: Connection, group_id: str, person_id: str
    ) -> list[str]:
        self.named_groups.append((group_id, person_id))
        return [f"face-in-{group_id}"]

    async def unname_faces(self, connection: Connection, track_ids: Sequence[str]) -> int:
        self.unnamed.extend(track_ids)
        return len(track_ids)

    async def contradicting(self, person_id: str, asset_ids: Sequence[str]) -> set[str]:
        held = self.contradicts.get(person_id, set())
        return {asset for asset in asset_ids if asset in held}

    async def named_as(self, person_id: str, asset_ids: Sequence[str]) -> set[str]:
        return self.shows.get(person_id, set()) & set(asset_ids)

    async def teach(self, track_ids: Sequence[str], person_id: str) -> int:
        self.taught.append((tuple(track_ids), person_id))
        return len(track_ids)

    async def unteach(self, track_ids: Sequence[str], person_id: str) -> int:
        self.untaught.append((tuple(track_ids), person_id))
        return len(track_ids)

    async def propose_group(
        self, group_id: str, person_id: str, *, folder_id: str, files: int, of: int
    ) -> bool:
        self.proposed.append((group_id, person_id, folder_id, files, of))
        return True

    async def withdraw_proposals(self, folder_id: str, person_id: str) -> int:
        self.withdrawn.append((folder_id, person_id))
        return 0

    async def showing_others(self, viewer: Viewer) -> list[FiledShowingOthers]:
        return list(self.others)

    async def take_off_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]
    ) -> FilesAnswered:
        self.answered.append(("yes", person_id, tuple(sorted(asset_ids))))
        return FilesAnswered(changed=len(asset_ids), decision_id="receipt")

    async def keep_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str]
    ) -> FilesAnswered:
        self.answered.append(("no", person_id, tuple(sorted(asset_ids))))
        return FilesAnswered(changed=len(asset_ids), decision_id="receipt")

    async def start_showing_others(
        self, viewer: Viewer, person_id: str, asset_ids: Sequence[str], *, keep: bool
    ) -> None:
        self.started.append(("no" if keep else "yes", person_id, tuple(sorted(asset_ids))))


@pytest.fixture
async def library(library_store: LibraryStore, tmp_path: Path) -> Library:
    directory = tmp_path / "library"
    directory.mkdir()
    root = await library_store.create_root(name="Media", abs_path=directory)
    return Library(root=root, path=directory)


@pytest.fixture
def add_file(
    content_store: ContentStore, library_store: LibraryStore, settings: Settings
) -> Callable[..., Any]:

    async def add(library: Library, rel_path: str, source: str = "accepted.mp4") -> Ingested:
        parent = str(PurePosixPath(rel_path).parent)
        folder_id = None
        if parent != ".":
            folder_id = (await library_store.upsert_folder(library.root.id, parent)).id
        else:
            top = await library_store.root_folder(library.root.id)
            folder_id = None if top is None else top.id
        target = library.path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        body = (CORPUS / source).read_bytes() + rel_path.encode("utf-8")
        target.write_bytes(body)
        checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
        return await content_store.ingest(
            checked, root_id=library.root.id, rel_path=rel_path, folder_id=folder_id
        )

    return add


@pytest.fixture
def faces() -> FakeFaces:
    return FakeFaces()


@pytest.fixture
async def store(temp_db: Database) -> Store:
    await temp_db.initialize_schema()
    return Store(temp_db)


class FakePreferences:
    def __init__(self, **values: bool) -> None:
        self.values = values

    async def get_app(self, key: str) -> Any:
        return self.values.get(key, True)

    async def get_user(self, user_id: str, key: str) -> Any:  # pragma: no cover
        raise AssertionError("this pass runs for nobody and has no account to read for")


@pytest.fixture
def preferences() -> FakePreferences:
    return FakePreferences()


@pytest.fixture
async def service(
    store: Store, access: Repository, faces: FakeFaces, preferences: FakePreferences
) -> SuggestionService:
    return SuggestionService(store=store, access=access, faces=faces, preferences=preferences)


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
async def guest(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.GUEST)


@pytest.fixture
async def name_folders(
    temp_db: Database, faces: FakeFaces, access: Repository
) -> Callable[[], Any]:

    async def wire() -> None:
        rows = await temp_db.fetch_all("SELECT id, name FROM folders")
        by_id = {str(row["id"]): str(row["name"]) for row in rows}
        faces.names_by = lambda folder_id: by_id.get(folder_id, folder_id)
        faces.shown_to = access.visible_of

    return wire
