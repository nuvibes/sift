# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folders as one viewer may see them: one folder, a level of the tree, its counts and covers."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence

from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.repository.folders import (
    _COPIES_UNDER,
    _COUNT_FILES_UNDER,
    _COUNT_FOLDERS_UNDER,
    _FOLDER_COVERS,
    _FOLDER_FACTS,
    _FOLDER_FILE_COUNTS,
    _NEWEST_UNDER,
)
from sift.kernel.access.repository.views import (
    Folder,
    FolderContents,
    FolderFacts,
    _is_object_id,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.content import ROOT_REL_PATH
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice

#: How many files carry each of several people by a pass's doing (a `source`, which filing by hand
#: leaves NULL) under each of several folders, as one user may see them. The pairs bind as JSON
#: `[[folder_id, person_id], ...]`; a pair with nothing to count is absent. The verdict is an
#: EXISTS, not a join: a join lets the planner walk an admin's whole verdict first, and an EXISTS
#: cannot be an outer loop, whatever the statistics say.
_FILED = """
  FROM (SELECT json_extract(pair.value, '$[0]') AS folder_id,
               json_extract(pair.value, '$[1]') AS person_id
          FROM json_each(?) pair) p
  JOIN folder_ancestry fa ON fa.ancestor_id = p.folder_id
  JOIN asset_locations al ON al.folder_id = fa.folder_id
  JOIN asset_people ap ON ap.asset_id = al.asset_id
                       AND ap.person_id = p.person_id
                       AND ap.source IS NOT NULL
 WHERE EXISTS (SELECT 1 FROM viewer_assets va
                WHERE va.user_id = ?
                  AND va.asset_id = ap.asset_id
                  AND va.concealed = 0)
"""

_FILED_COUNTS = splice(
    """
SELECT p.folder_id AS folder_id, p.person_id AS person_id, COUNT(DISTINCT ap.asset_id) AS files
{{FILED}}
 GROUP BY p.folder_id, p.person_id
""",
    FILED=_FILED,
)

#: By person alone: a file under a folder and its own subfolder is one file.
_FILED_TOTALS = splice(
    """
SELECT p.person_id AS person_id, COUNT(DISTINCT ap.asset_id) AS files
{{FILED}}
 GROUP BY p.person_id
""",
    FILED=_FILED,
)


def _folders_of(root_id: str, rel_path: str) -> list[tuple[str, str]]:
    """A path's library top and each folder down to it, the path itself included."""
    parts = [part for part in rel_path.split("/") if part]
    return [(root_id, ROOT_REL_PATH)] + [
        (root_id, "/".join(parts[:depth])) for depth in range(1, len(parts) + 1)
    ]


class FolderReads(RepositoryCore):
    """The scoped reads of folders."""

    async def get_folder(self, viewer: Viewer, folder_id: str) -> Folder | None:
        if not _is_object_id(folder_id):
            return None
        folders = await self._folders(viewer, folder_id=folder_id)
        if not folders:
            self._log_denied(viewer, folder_id)
            return None
        return folders[0]

    async def filed_counts(
        self, viewer: Viewer, pairs: Sequence[tuple[str, str]]
    ) -> dict[tuple[str, str], int]:
        """How many of a folder's files carry a person by a pass's doing, for each (folder,
        person) asked about, through the subtree and this viewer's verdict. Absent means none."""
        wanted = [
            (folder_id, person_id)
            for folder_id, person_id in dict.fromkeys(pairs)
            if _is_object_id(folder_id) and _is_object_id(person_id)
        ]
        if not wanted:
            return {}
        found: dict[tuple[str, str], int] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            rows = await self._db.fetch_all(_FILED_COUNTS, (json.dumps(chunk), viewer.id))
            for row in rows:
                found[(str(row["folder_id"]), str(row["person_id"]))] = int(row["files"])
        return found

    async def filed_totals(
        self, viewer: Viewer, pairs: Sequence[tuple[str, str]]
    ) -> dict[str, int]:
        """How many files carry each person by a pass's doing under ANY of the folders asked
        about with them, each file once: `filed_counts` runs through the subtree, so a folder's
        count and its own subfolder's share files. Absent means none."""
        folders: dict[str, list[str]] = {}
        for folder_id, person_id in dict.fromkeys(pairs):
            if _is_object_id(folder_id) and _is_object_id(person_id):
                folders.setdefault(person_id, []).append(folder_id)
        found: dict[str, int] = {}
        chunk: list[tuple[str, str]] = []
        # A person's folders stay in one statement: a total split in two would count twice.
        for at, (person_id, theirs) in enumerate(folders.items(), start=1):
            chunk += [(folder_id, person_id) for folder_id in theirs]
            if len(chunk) >= MAX_PAGE_SIZE or at == len(folders):
                rows = await self._db.fetch_all(_FILED_TOTALS, (json.dumps(chunk), viewer.id))
                found.update({str(row["person_id"]): int(row["files"]) for row in rows})
                chunk = []
        return found

    async def visible_folders_of(
        self, viewer: Viewer, folder_ids: Sequence[str]
    ) -> dict[str, Folder]:
        """Which of these folders this viewer may see, keyed by id: the batch `get_folder`, one
        read. Absent means not allowed or not there, alike."""
        wanted = [folder_id for folder_id in dict.fromkeys(folder_ids) if _is_object_id(folder_id)]
        if not wanted:
            return {}
        found: dict[str, Folder] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            for folder in await self._folders(
                viewer, folder_ids=wanted[start : start + MAX_PAGE_SIZE]
            ):
                found[folder.id] = folder
        return found

    async def folder_summaries(self, viewer: Viewer, folder_ids: Sequence[str]) -> dict[str, int]:
        """How many files this viewer may see under each of these folders, off the stored verdict;
        a folder holding nothing they may see is absent. Whether the FOLDER may be seen is
        `visible_folders_of`'s question."""
        wanted = [folder_id for folder_id in dict.fromkeys(folder_ids) if _is_object_id(folder_id)]
        found: dict[str, int] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            rows = await self._db.fetch_all(
                _FOLDER_FILE_COUNTS,
                {
                    "viewer": viewer.id,
                    "reveal": self._reveal_existence(viewer),
                    "folder_ids": json.dumps(wanted[start : start + MAX_PAGE_SIZE]),
                },
            )
            found.update((str(row["folder_id"]), int(row["files"])) for row in rows)
        return found

    async def folder_covers(self, viewer: Viewer, folder_ids: Sequence[str]) -> dict[str, str]:
        """The newest file this viewer may see under each of these folders, for the folders that
        have one. A picture for a folder on a screen; read for a screen's worth, never a list's."""
        wanted = [folder_id for folder_id in dict.fromkeys(folder_ids) if _is_object_id(folder_id)]
        found: dict[str, str] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            rows = await self._db.fetch_all(
                _FOLDER_COVERS,
                {
                    "viewer": viewer.id,
                    "reveal": self._reveal_existence(viewer),
                    "folder_ids": json.dumps(wanted[start : start + MAX_PAGE_SIZE]),
                },
            )
            found.update((str(row["folder_id"]), str(row["cover"])) for row in rows if row["cover"])
        return found

    async def can_view_folder(self, viewer: Viewer, folder_id: str) -> bool:
        return await self.get_folder(viewer, folder_id) is not None

    async def visible_folders(
        self,
        viewer: Viewer,
        *,
        root_id: str | None = None,
        parent_id: str | None = None,
        top_level: bool = False,
    ) -> list[Folder]:
        """Every folder this viewer may see, in path order, optionally filtered.

        The whole tree, one library's, one folder's children or each library's first level are one
        statement with different binds. A tree is read whole, so a leaf and an unopened folder never
        need a second rule. A folder whose parent is absent is correct (nearest wins), and a caller
        must place it, not drop it. Roots are never offered: a root's path is a fact about the
        machine. A malformed id is an empty answer; None means "do not filter by this", which is
        safe because the scoping is in the statement.
        """
        for given in (root_id, parent_id):
            if given is not None and not _is_object_id(given):
                return []
        return await self._folders(
            viewer, root_id=root_id, parent_id=parent_id, top_level=top_level
        )

    async def visible_folders_on(
        self, viewer: Viewer, places: Iterable[tuple[str, str]]
    ) -> list[Folder]:
        """The folders on these paths this viewer may see: each (root id, relative path) stands for
        its library's top and every folder down to it, so saying where a few files sit reads those
        folders and not the whole tree."""
        wanted = list(dict.fromkeys(one for place in places for one in _folders_of(*place)))
        found: list[Folder] = []
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            found += await self._folders(viewer, places=wanted[start : start + MAX_PAGE_SIZE])
        return found

    async def folder_file_count(self, viewer: Viewer, folder: Folder) -> int | None:
        """How many files sit in a folder and everything under it, each once, as its wall counts
        them: the number shown before a move. A `Folder`, so only one already given to the viewer. None for a guest: the
        physical count would leak what is restricted from them."""
        if not viewer.is_admin:
            return None

        row = await self._db.fetch_one(
            _COUNT_FILES_UNDER,
            {
                "folder_id": folder.id,
                "reveal": self._reveal_existence(viewer),
                # Leaves out what THIS admin has hidden, so it matches their own grid.
                "viewer": viewer.id,
            },
        )
        return 0 if row is None else int(row["files"])

    async def folder_contents(
        self, viewer: Viewer, folder: Folder, *, copies: bool = False
    ) -> FolderContents | None:
        """What is under a folder: how many files, how many bytes, how many folders. None for a guest.
        The same kept count `folder_file_count` reads, so a move and the properties panel agree;
        guests are refused for the reason given there. `copies` walks the folder's copies too."""
        if not viewer.is_admin:
            return None

        asked = {
            "folder_id": folder.id,
            "reveal": self._reveal_existence(viewer),
            "viewer": viewer.id,
        }
        under = await self._db.fetch_one(_COUNT_FILES_UNDER, asked)
        present = await self._db.fetch_one(_COPIES_UNDER, asked) if copies else None
        folders = await self._db.fetch_one(_COUNT_FOLDERS_UNDER, {"folder_id": folder.id})
        return FolderContents(
            files=0 if under is None else int(under["files"]),
            bytes=0 if under is None else int(under["bytes"]),
            folders=0 if folders is None else int(folders["folders"]),
            copies_on_disk=None if present is None else int(present["copies"]),
        )

    async def folder_facts(
        self, viewer: Viewer, folders: Sequence[Folder], *, newest: bool
    ) -> list[FolderFacts] | None:
        """What an order of these folders reads, each over everything under it: the kept files and
        bytes, and with `newest` when its newest file was imported. Only folders already given to
        the viewer; None for a guest, as `folder_contents`."""
        if not viewer.is_admin:
            return None
        found: list[FolderFacts] = []
        for start in range(0, len(folders), MAX_PAGE_SIZE):
            page = [folder.id for folder in folders[start : start + MAX_PAGE_SIZE]]
            params = {
                "folder_ids": json.dumps(page),
                "reveal": self._reveal_existence(viewer),
                "viewer": viewer.id,
            }
            kept = {
                str(row["folder_id"]): (int(row["files"]), int(row["bytes"]))
                for row in await self._db.fetch_all(_FOLDER_FACTS, params)
            }
            times = (
                {
                    str(row["folder_id"]): row["newest"]
                    for row in await self._db.fetch_all(_NEWEST_UNDER, params)
                }
                if newest
                else {}
            )
            for folder_id in page:
                files, size = kept.get(folder_id, (0, 0))
                at = times.get(folder_id)
                found.append(FolderFacts(folder_id, files, size, None if at is None else int(at)))
        return found
