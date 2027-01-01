# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.content import LibraryStore, Root
from sift.kernel.ingress import NoDestination

NOTHING_CHOSEN = (
    "Choose a folder for this file, or set a default in Settings > Downloads >"
    " Default download folder."
)

FOLDER_GONE = "That folder isn't in your library anymore. Choose another folder."


@dataclass(frozen=True, slots=True)
class Destination:
    root: Root
    folder_id: str
    rel_dir: str


async def resolve_destination(library: LibraryStore, dest_folder_id: str | None) -> Destination:
    if dest_folder_id is None:
        raise NoDestination(NOTHING_CHOSEN)
    folder = await library.get_folder(dest_folder_id)
    if folder is None:
        raise NoDestination(FOLDER_GONE)
    root = await library.get_root(folder.root_id)
    if root is None:
        raise NoDestination(FOLDER_GONE)
    return Destination(root=root, folder_id=folder.id, rel_dir=folder.rel_path)


__all__ = ["FOLDER_GONE", "NOTHING_CHOSEN", "Destination", "resolve_destination"]
