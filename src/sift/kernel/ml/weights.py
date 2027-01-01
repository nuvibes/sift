# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import functools
import shutil
import zipfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from blake3 import blake3

from sift.kernel.config import Settings
from sift.kernel.fetch import (
    CHUNK,
    FetchFailed,
    Progress,
    SessionFactory,
    Untrusted,
    fetch_resumable,
)
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.jobs import JobQueue

log = get_logger(__name__)

_CHUNK = CHUNK


class WeightError(Exception):
    pass


@functools.cache
def refused_for_good() -> type[WeightError]:
    from sift.kernel.jobs.queue_rows import JobFailedPermanently

    return type("WeightRefused", (WeightError, JobFailedPermanently), {"__module__": __name__})


async def try_parked_again(queue: JobQueue, *, waiting_for: Sequence[str] = ()) -> list[str]:
    from sift.kernel.jobs import registered_product_carriers

    released: list[str] = []
    for words in waiting_for:
        released += await queue.unblock(waiting_for=words)
    if waiting_for:
        return released
    for job_type in sorted(registered_product_carriers()):
        released += await queue.unblock(job_type=job_type)
    return released


@dataclass(frozen=True, slots=True)
class Weight:
    id: str
    role: str
    family: str
    revision: str
    url: str
    digest: str
    size_bytes: int
    archive_member: str | None
    licence: str
    archive_bytes: int = 0
    dimension: int = 0
    suffix: str = ".onnx"
    declared: str = ""
    corrected: str = ""
    fixed_sizes: tuple[str, ...] = ()
    group_rows: int = 0
    pad_from: int = 0
    file_of: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "fixed_sizes", tuple(self.fixed_sizes))


__all__ = [
    "CHUNK",
    "FetchFailed",
    "Progress",
    "SessionFactory",
    "Weight",
    "WeightError",
    "WeightStore",
    "digest_of",
]


def digest_of(path: Path) -> str:
    hasher = blake3()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


class WeightStore:
    def __init__(self, settings: Settings, namespace: str) -> None:
        self._settings = settings
        self._namespace = namespace

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def namespace(self) -> str:
        return self._namespace

    def directory(self) -> Path:
        return self._settings.models_dir / self._namespace

    def path_of(self, weight: Weight) -> Path:
        return self.directory() / f"{weight.file_of or weight.id}{weight.suffix}"

    def installed(self, weight: Weight) -> bool:
        return self.path_of(weight).is_file()

    def verify(self, weight: Weight) -> None:
        path = self.path_of(weight)
        if not path.is_file():
            raise WeightError(f"the {weight.role} model hasn't been downloaded yet")
        actual = digest_of(path)
        if actual != weight.digest:
            raise WeightError(
                f"the {weight.role} model on your disk isn't the correct one. Delete {path.name}"
                " and download it again."
            )

    async def install_from_file(self, weight: Weight, source: Path) -> None:
        if not await asyncio.to_thread(source.is_file):
            raise WeightError(f"there's no file at {source}")
        await asyncio.to_thread(self._install_local, weight, source)
        log.info("ml.weight.installed", namespace=self._namespace, weight=weight.id, source="file")

    async def fetch(
        self,
        weight: Weight,
        *,
        session_factory: SessionFactory | None = None,
        progress: Progress | None = None,
        fresh: bool = False,
    ) -> None:
        destination = self.path_of(weight)
        await asyncio.to_thread(destination.parent.mkdir, parents=True, exist_ok=True)
        partial = destination.with_suffix(".part")
        if fresh:
            await asyncio.to_thread(partial.unlink, True)

        try:
            finished = await fetch_resumable(
                weight.url,
                partial,
                what=f"{weight.role} model",
                progress=progress,
                session_factory=session_factory,
            )
        except FetchFailed as exc:
            said = (
                f"{exc.sentence} You can also copy the file to the computer running Sift yourself."
            )
            kind = refused_for_good() if isinstance(exc, Untrusted) else WeightError
            raise kind(f"{said} {exc.words}" if exc.words else said) from exc
        if not finished:
            return

        try:
            await asyncio.to_thread(self._install_local, weight, partial)
        except WeightError as exc:
            await asyncio.to_thread(partial.unlink, True)
            raise WeightError(
                f"The {weight.role} model's download was damaged, so Sift deleted it. Try again."
            ) from exc
        await asyncio.to_thread(partial.unlink, True)
        log.info(
            "ml.weight.installed", namespace=self._namespace, weight=weight.id, source="download"
        )

    def _install_local(self, weight: Weight, source: Path) -> None:
        destination = self.path_of(weight)
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged = destination.with_suffix(".staged")
        if weight.archive_member and zipfile.is_zipfile(source):
            try:
                _extract(source, weight, staged)
            except (zipfile.BadZipFile, zlib.error):
                staged.unlink(missing_ok=True)
                raise WeightError(
                    f"that .zip file is damaged, so Sift can't use it as the {weight.role} model."
                ) from None
        else:
            shutil.copyfile(source, staged)

        actual = digest_of(staged)
        if actual != weight.digest:
            staged.unlink(missing_ok=True)
            raise WeightError(f"that file isn't the correct {weight.role} model, or it's damaged.")
        staged.replace(destination)


def _extract(archive: Path, weight: Weight, destination: Path) -> None:
    member_name = weight.archive_member or ""
    with zipfile.ZipFile(archive) as bundle:
        try:
            info = bundle.getinfo(member_name)
        except KeyError:
            raise WeightError(
                f"that .zip file doesn't contain {weight.archive_member}, so it isn't the correct "
                f"{weight.role} model."
            ) from None
        with bundle.open(info) as member, destination.open("wb") as out:
            shutil.copyfileobj(member, out, _CHUNK)
