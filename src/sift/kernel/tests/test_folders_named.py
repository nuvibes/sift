# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folders a Folder column search names (`asset_facets.folders_named`)."""

from __future__ import annotations

from sift.kernel.access import Folder, Role, Viewer
from sift.kernel.access.repository.asset_facets import folders_named

ROOT = "01HX0000000000000000000701"


def _folder(folder_id: str, name: str, *, concealed: bool = False) -> Folder:
    return Folder(
        id=folder_id,
        root_id=ROOT,
        parent_id=None,
        rel_path=name,
        name=name,
        vault=concealed,
        concealed=concealed,
    )


FOLDERS = [
    _folder("a", "Bunnies"),
    _folder("b", "Bunnies"),
    _folder("c", "Hutch"),
    _folder("e", "bunnies"),
    _folder("d", "Burrow", concealed=True),
]


def test_a_name_is_matched_without_regard_to_case_and_keeps_every_folder_of_it() -> None:
    """Two spellings of one name are one row, as `in:` finds both."""
    viewer = Viewer(id="admin", role=Role.ADMIN)
    assert folders_named(FOLDERS, " BUNN ", viewer) == {"Bunnies": ["a", "b", "e"]}
    assert folders_named(FOLDERS, "x", viewer) == {}


def test_a_hidden_folder_is_named_only_with_hidden_open() -> None:
    shut = Viewer(id="admin", role=Role.ADMIN)
    opened = Viewer(id="admin", role=Role.ADMIN, show_hidden=True)
    assert folders_named(FOLDERS, "burr", shut) == {}
    assert folders_named(FOLDERS, "burr", opened) == {"Burrow": ["d"]}
