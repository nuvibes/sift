# SPDX-License-Identifier: AGPL-3.0-or-later
"""A made library is built once a run and each test opens a copy of it.

Building one of 24,000 files takes longer than most tests that use it, and a build is the same for
the same size and seed. The first ask builds it under the run's temporary folder, where every
worker looks; every ask copies it. Nobody waits for anybody: two workers that both find none both
build, each to a name of its own, and a file is at its kept name only once whole.

What builds one is imported by the first ask: it brings the whole application with it, and every
test run loads this module.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import pytest

if TYPE_CHECKING:
    from sift.testing.fixture_library import FixtureLibrary

KEPT = "built-libraries"


class Built(Protocol):
    async def __call__(
        self,
        files: int,
        seed: int,
        into: Path,
        viewer_rows: float = 1.0,
        one_root: float = 0.0,
    ) -> FixtureLibrary: ...


def kept_as(files: int, seed: int, viewer_rows: float = 1.0, one_root: float = 0.0) -> str:
    """The name a build is kept under: what it was asked for, and the text of what builds it."""
    from sift.testing import fixture_library as made

    by = hashlib.sha256(Path(made.__file__).read_bytes()).hexdigest()[:12]
    return f"{files}-{seed}-{viewer_rows}-{one_root}-{by}"


def _put(own: Path, kept: Path) -> None:
    """In place under its kept name, whole. Where another build is there it is as whole, and this one
    goes: a file replaced while another worker opens it is refused to that worker by Windows."""
    try:
        if kept.exists():
            raise FileExistsError(kept)
        # Refused on Windows where another got there first; elsewhere it replaces, and nobody minds.
        own.rename(kept)
    except OSError:
        if not kept.exists():
            raise
        own.unlink(missing_ok=True)


def _said(lib: FixtureLibrary) -> str:
    return json.dumps({**dataclasses.asdict(lib), "path": ""})


def _read(said: str, path: Path) -> FixtureLibrary:
    from sift.testing.fixture_library import FixtureLibrary

    held: dict[str, Any] = {
        name: tuple(value) if isinstance(value, list) else value
        for name, value in json.loads(said).items()
    }
    held["path"] = path
    return FixtureLibrary(**held)


def _facts_of(own: Path) -> Path:
    return own.with_name(own.name + ".json")


def _keep(lib: FixtureLibrary, own: Path, file: Path, facts: Path) -> None:
    """A build at its kept name. The facts first: a file there always has them beside it."""
    _facts_of(own).write_text(_said(lib), encoding="utf-8", newline="\n")
    _put(_facts_of(own), facts)
    _put(own, file)


def _drop(own: Path) -> None:
    own.unlink(missing_ok=True)
    _facts_of(own).unlink(missing_ok=True)


def _once_there[T](read: Callable[[], T]) -> T:
    """What `read` answers, asked again while the file is still being given its name, which Windows
    refuses a reader in."""
    until = time.monotonic() + 5
    while True:
        try:
            return read()
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.01)


def _copy(file: Path, facts: Path, into: Path) -> FixtureLibrary:
    into.parent.mkdir(parents=True, exist_ok=True)
    _once_there(lambda: shutil.copyfile(file, into))
    return _read(_once_there(lambda: facts.read_text(encoding="utf-8")), into)


async def copy_of_built(
    kept: Path,
    files: int,
    seed: int,
    into: Path,
    viewer_rows: float = 1.0,
    one_root: float = 0.0,
) -> FixtureLibrary:
    """A library of `files` files at `into`, the caller's own to write to: a copy of the one kept
    in `kept`, built now if none is. Built by the code as imported: a test that changes what a
    build makes calls `fixture_library` itself."""
    from sift.testing import fixture_library as made

    name = await asyncio.to_thread(kept_as, files, seed, viewer_rows, one_root)
    file, facts = kept / f"{name}.sqlite3", kept / f"{name}.json"
    if not await asyncio.to_thread(file.exists):
        own = kept / f"{name}.{uuid.uuid4().hex}"
        try:
            lib = await made.fixture_library(files, seed, own, viewer_rows, one_root)
            await asyncio.to_thread(_keep, lib, own, file, facts)
        except BaseException:
            await asyncio.to_thread(_drop, own)
            raise
    return await asyncio.to_thread(_copy, file, facts, into)


def kept_folder(config: pytest.Config, base: Path) -> Path:
    """Where the run keeps its builds: beside every worker's own folder, not in one of them."""
    shared = base.parent if hasattr(config, "workerinput") else base
    folder = shared / KEPT
    folder.mkdir(exist_ok=True)
    return folder


@pytest.fixture
def built_library(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Built:
    """`await built_library(files, seed, into)`: `fixture_library`, built once a run."""
    kept = kept_folder(request.config, tmp_path_factory.getbasetemp())

    async def built(
        files: int, seed: int, into: Path, viewer_rows: float = 1.0, one_root: float = 0.0
    ) -> FixtureLibrary:
        return await copy_of_built(kept, files, seed, into, viewer_rows, one_root)

    return built
