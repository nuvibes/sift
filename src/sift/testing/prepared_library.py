# SPDX-License-Identifier: AGPL-3.0-or-later
"""An ordinary test's application starts on a library already made, instead of an empty folder.

Making the schema is most of a start's time, and the same for every test. Each test process makes
one library with the running code's own schema steps, keeps it in memory, and writes it into a
test's empty data folder as the application opens it. The start also hashes passwords at the floor
cost and is told of no graphics cards, which on Windows are the ones this machine has. What one
start can do for every later one of its process is done once (`once_a_process`), and nothing is
looked for that only an older library is owed (`owes_nothing`).

A test about any of these is marked `starts_empty`, and gets a real first start.
"""

from __future__ import annotations

import asyncio
import functools
import os
import sys
import tempfile
from collections.abc import Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI

from sift.kernel import hardware
from sift.kernel.config import Settings
from sift.kernel.db import (
    DATABASE_FILENAME,
    Database,
    Invariant,
    SchemaComponent,
    registered_components,
    registered_invariants,
)
from sift.testing import once_a_process, owes_nothing

if TYPE_CHECKING:
    from sift.wiring.built import Storage

STARTS_EMPTY = "starts_empty"


@dataclass(frozen=True, slots=True)
class MadeOf:
    """What a library is made of: every registered component, its steps, and every invariant."""

    components: dict[str, SchemaComponent]
    invariants: dict[str, Invariant]


def registered_now() -> MadeOf:
    return MadeOf(registered_components(), registered_invariants())


@dataclass(frozen=True, slots=True)
class PreparedLibrary:
    """A library's file as it stood once closed, and what made it."""

    file: bytes
    made_of: MadeOf
    process: int


async def _made_at(path: Path) -> None:
    database = Database(path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        await database.after_boot_settled()
    finally:
        await database.close()


def make_library() -> PreparedLibrary:
    """Make a library from nothing with the schema steps registered now."""
    made_of = registered_now()
    with tempfile.TemporaryDirectory(prefix="sift-prepared-") as folder:
        path = Path(folder) / DATABASE_FILENAME
        asyncio.run(_made_at(path))
        # A log left beside the file would hold rows a copy of the file alone does not.
        left = sorted(one.name for one in Path(folder).iterdir())
        if left != [DATABASE_FILENAME]:
            raise RuntimeError(f"the prepared library was not closed whole: {left}")
        return PreparedLibrary(path.read_bytes(), made_of, os.getpid())


@dataclass(slots=True)
class _State:
    #: Whether the test running now starts on the prepared library.
    ordinary: bool = False
    library: PreparedLibrary | None = None
    installed: bool = False
    #: The file last put in a data folder, not opened yet: nothing in it is due.
    given_at: Path | None = None
    #: The data folders whose last start was the first on the library put there.
    new: set[Path] = field(default_factory=set)


_STATE = _State()


def prepared_library() -> PreparedLibrary | None:
    """The library this process gives its ordinary tests, or None before it has made one."""
    return _STATE.library


def just_given(path: Path) -> bool:
    """Whether this file is the prepared library, never opened since it was put there."""
    given, _STATE.given_at = _STATE.given_at == path, None
    return given


def _give(data_dir: Path) -> None:
    """Put the prepared library in an empty data folder. A folder with a library of its own is left
    alone, and so is one a test means to start with other components than the library is made of."""
    library = _STATE.library
    path = data_dir / DATABASE_FILENAME
    _STATE.new.discard(data_dir)
    if not _STATE.ordinary or library is None or path.exists():
        return
    if library.made_of != registered_now():
        return
    path.write_bytes(library.file)
    _STATE.given_at = path
    _STATE.new.add(data_dir)


def _install() -> None:
    """Put the answers in front of the application's start, for the life of the process."""
    from sift.slices import auth
    from sift.wiring import lifespan
    from sift.wiring.storage import build_storage

    @functools.wraps(build_storage)
    async def on_a_prepared_library(
        app: FastAPI, settings: Settings, report: hardware.HardwareReport, teardown: AsyncExitStack
    ) -> Storage:
        await asyncio.to_thread(_give, settings.data_dir)
        return await build_storage(app, settings, report, teardown)

    params_for = auth.resolve_argon2_params

    @functools.wraps(params_for)
    def at_the_floor(total_ram_bytes: int | None) -> auth.Argon2Params:
        return params_for(None if _STATE.ordinary else total_ram_bytes)

    # `probe` and `reprobe` both list the cards through it, so a test's machine has none to show.
    listed = hardware.windows_display_adapters

    @functools.wraps(listed)
    async def no_adapters(adapters: Sequence[hardware.Adapter] = ()) -> list[hardware.Card]:
        return [] if _STATE.ordinary else await listed(adapters)

    patch = pytest.MonkeyPatch()
    patch.setattr(lifespan, "build_storage", on_a_prepared_library)
    patch.setattr(auth, "resolve_argon2_params", at_the_floor)
    patch.setattr(hardware, "windows_display_adapters", no_adapters)
    once_a_process.install(patch, lambda: _STATE.ordinary)
    owes_nothing.install(patch, _STATE.new.__contains__)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Decide how this test's application starts, before any fixture of it has run: a fixture may
    start one for its whole module, and may stand in for a step the library is made with."""
    _STATE.ordinary = item.get_closest_marker(STARTS_EMPTY) is None
    # Without the application loaded there is nothing to start, and a unit test starts nothing.
    if "sift.main" not in sys.modules or item.get_closest_marker("unit") is not None:
        return
    if not _STATE.installed:
        _install()
        _STATE.installed = True
    if _STATE.ordinary and (_STATE.library is None or _STATE.library.made_of != registered_now()):
        _STATE.library = make_library()
