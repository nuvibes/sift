# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from sift.kernel.log import get_logger
from sift.kernel.ml.store import LIBRARY_MODELS
from sift.kernel.threads import in_turn
from sift.kernel.tidy import (
    Leftovers,
    Resources,
    in_thread_files,
    register_tidying,
    remove_files,
    size_of,
)
from sift.slices.faces.store import Store
from sift.slices.faces.store_pack_removal import HELD_PICTURES

log = get_logger(__name__)

_NAMED_PICTURES = (
    "SELECT crop_path FROM face_detections",
    "SELECT crop_path FROM face_references WHERE crop_path IS NOT NULL",
    "SELECT crop_path FROM pack_entry_faces WHERE crop_path IS NOT NULL",
    HELD_PICTURES,
)

_LIVE_TRACKS = "SELECT id FROM face_tracks"


def _one_spelling(value: str) -> str:
    return value.replace("\\", "/")


class LeftoverFacePictures:
    name = "leftover-face-pictures"
    costly = True
    title = "Face pictures from earlier scans"
    noun = "picture"
    nouns = "pictures"
    detail = (
        "Delete old face pictures that Sift doesn't use anymore, left over from files you"
        " scanned again or removed."
    )
    lost = "This doesn't affect the faces you can see in Sift or any reference pictures."

    def __init__(self, resources: Resources) -> None:
        self._db = resources.database
        self._store = Store(resources.database, data_dir=resources.settings.data_dir)
        self._models = self._store.root / LIBRARY_MODELS

    async def _orphans(self) -> list[Path]:
        named: set[str] = set()
        live: list[str] = []
        async with self._db.sweep("leftover face pictures") as connection:
            for query in _NAMED_PICTURES:
                for row in await connection.execute_fetchall(query, ()):
                    named.add(_one_spelling(str(row["crop_path"])))
            live = [str(row["id"]) for row in await connection.execute_fetchall(_LIVE_TRACKS, ())]

        files = await in_thread_files(self._store.root)
        return await in_turn(self._unnamed, files, named, live)

    def _unnamed(self, files: list[Path], named: set[str], live: list[str]) -> list[Path]:
        root = self._store.root
        covers = {self._store.cover_path(one) for one in live}
        models = str(self._models) + os.sep
        return [
            path
            for path in files
            if not str(path).startswith(models)
            and path not in covers
            and _one_spelling(path.relative_to(root).as_posix()) not in named
        ]

    async def survey(self) -> Leftovers:
        orphans = await self._orphans()
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=len(orphans),
            frees_bytes=await asyncio.to_thread(size_of, orphans),
        )

    async def run(self) -> int:
        removed = await asyncio.to_thread(remove_files, await self._orphans())
        log.info("faces.tidy.leftover_pictures", removed=removed)
        return removed


def register() -> None:
    register_tidying(LeftoverFacePictures.name, LeftoverFacePictures)
