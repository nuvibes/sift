# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where each copy of a file sits, and what that folder's name claims, as the folder pass reads it.

A copy whose folder is gone from the tree still has its path: it is read from that path, so a
folder whose files have all gone missing is judged as it was when they were there.
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.access import people_named
from sift.kernel.content import folder_given
from sift.kernel.db import Row
from sift.slices.suggestions.misfiled_rule import FolderClaim, account_shaped, written_inside
from sift.slices.suggestions.naming import KnownName, fold, people_in, read_chain
from sift.slices.suggestions.store import Store

Place = tuple[str, str]


@dataclass
class Places:
    """The library's folders, read once, and the claims read from them as they are asked for."""

    store: Store
    known: Sequence[KnownName]
    sites: Sequence[str]
    rejected: set[str]
    by_place: Mapping[Place, str]
    root_names: Mapping[str, str]
    #: Each person's name and aliases, by person.
    spellings: Mapping[str, Sequence[str]]
    _ids: dict[str, Place] = field(default_factory=dict)
    _claims: dict[Place, FolderClaim | None] = field(default_factory=dict)
    _named_by: dict[str, frozenset[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._ids = {folder_id: place for place, folder_id in self.by_place.items()}

    @classmethod
    async def read(
        cls, store: Store, known: Sequence[KnownName], spellings: Mapping[str, Sequence[str]]
    ) -> Places:
        return cls(
            store=store,
            known=known,
            sites=await store.site_names(),
            rejected=await store.rejected_names(),
            by_place=await store.folder_ids(),
            root_names=await folder_given.root_folder_names(store.database),
            spellings=spellings,
        )

    def place_of(self, folder_id: str) -> Place | None:
        return self._ids.get(folder_id)

    def folder_at(self, place: Place) -> str | None:
        return self.by_place.get(place)

    def nearest_folder(self, place: Place) -> str | None:
        """The folder at this place, or the nearest one above it still in the tree."""
        root_id, rel_path = place
        while True:
            found = self.by_place.get((root_id, rel_path))
            if found is not None or not rel_path:
                return found
            rel_path = posixpath.dirname(rel_path)

    def chain_of(self, place: Place) -> tuple[str, ...]:
        """The folder names from the library's own folder down to this place."""
        root_id, rel_path = place
        root = self.root_names.get(root_id, "")
        return (root, *rel_path.split("/")) if rel_path else (root,)

    async def claim_of(self, row: Row) -> FolderClaim | None:
        """What the folder holding one copy of a file claims; None where nothing can be read."""
        folder_id = row["folder_id"]
        place = self.place_of(str(folder_id)) if folder_id is not None else None
        if place is None:
            inside = row["archive_rel_path"] or row["rel_path"]
            place = (str(row["root_id"]), posixpath.dirname(str(inside)))
        return await self.claim_at(place)

    async def claim_at(self, place: Place) -> FolderClaim | None:
        if place not in self._claims:
            self._claims[place] = await self._claim(place)
        return self._claims[place]

    async def _claim(self, place: Place) -> FolderClaim | None:
        if place[0] not in self.root_names:
            return None
        chain = self.chain_of(place)
        reading = read_chain(chain, sites=self.sites, known=self.known)
        about = place
        if 0 <= reading.depth < len(chain):
            # The folder the name is about, as the pass files it (`_claiming_folder`).
            wanted = (place[0], "/".join(chain[1 : reading.depth + 1]))
            if wanted in self.by_place or place not in self.by_place:
                about, chain = wanted, chain[: reading.depth + 1]
        said = reading.name
        names = [one for one in (people_in(said, known=self.known) if said else []) if one]
        names = [one for one in names if fold(one) not in self.rejected]
        if names and all(account_shaped(one) for one in names):
            # An account name says whose it is only by spelling somebody's name inside it.
            spelled_in = frozenset(
                person_id
                for person_id, spelled in self.spellings.items()
                if any(written_inside(one, spelled) for one in names)
            )
            return FolderClaim(
                place=about,
                names=tuple(names) if spelled_in else (),
                named_by=spelled_in,
                chain=chain,
            )
        named_by: frozenset[str] = frozenset()
        for name in names:
            if name not in self._named_by:
                found = await people_named(self.store.database, name)
                self._named_by[name] = frozenset(found)
            named_by |= self._named_by[name]
        return FolderClaim(place=about, names=tuple(names), named_by=named_by, chain=chain)
