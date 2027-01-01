# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence
from pathlib import Path

from sift.kernel.db import Database
from sift.kernel.threads import waits_on_storage


def _write_pictures(written: Sequence[tuple[Path, bytes]]) -> None:
    for path, picture in written:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(picture)


def _remove_pictures(paths: Iterable[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def _read_pictures(paths: Sequence[Path]) -> list[bytes]:
    return [path.read_bytes() for path in paths if path.is_file()]


def _digest(crop: bytes) -> str:
    from sift.slices.faces.crop import digest

    return digest(crop)


class PicturesStore:
    def __init__(self, database: Database, *, data_dir: Path) -> None:
        self._db = database
        self._root = data_dir / "faces"

    @property
    def database(self) -> Database:
        return self._db

    @property
    def root(self) -> Path:
        return self._root

    @property
    def detected_root(self) -> Path:
        return self._root / "detected"

    @property
    def reference_root(self) -> Path:
        return self._root / "references"

    @property
    def cover_root(self) -> Path:
        return self._root / "covers"

    def cover_path(self, track_id: str) -> Path:
        return self.crop_path(self.cover_root, track_id)

    def crop_path(self, root: Path, crop_id: str) -> Path:
        return root / crop_id[:2] / f"{crop_id}.jpg"

    def relative(self, root: Path, crop_id: str) -> str:
        return self.crop_path(root, crop_id).relative_to(self._root).as_posix()

    def resolve(self, stored: str) -> Path:
        candidate = (self._root / stored).resolve()
        root = self._root.resolve()
        if candidate != root and root not in candidate.parents:
            raise ValueError("a stored face picture is not inside the face directory")
        return candidate

    @waits_on_storage
    def _resolve_all(self, stored: Iterable[str]) -> list[Path]:
        return [self.resolve(path) for path in stored if path]

    async def read_pictures(self, stored: Sequence[str]) -> list[bytes | None]:

        def read() -> list[bytes | None]:
            out: list[bytes | None] = []
            for one in stored:
                path = self.resolve(one) if one else None
                out.append(path.read_bytes() if path is not None and path.is_file() else None)
            return out

        return await asyncio.to_thread(read)

    async def picture_bytes(self, stored: object) -> bytes | None:
        if not stored:
            return None
        path = str(stored)
        held = await asyncio.to_thread(lambda: _read_pictures([self.resolve(path)]))
        return held[0] if held else None

    async def reference_picture(self, reference_id: str) -> bytes | None:
        row = await self._db.fetch_one(
            "SELECT crop_path FROM face_references WHERE id = ?", (reference_id,)
        )
        return await self.picture_bytes(None if row is None else row["crop_path"])
