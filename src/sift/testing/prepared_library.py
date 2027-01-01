# SPDX-License-Identifier: AGPL-3.0-or-later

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
    components: dict[str, SchemaComponent]
    invariants: dict[str, Invariant]


def registered_now() -> MadeOf:
    return MadeOf(registered_components(), registered_invariants())


@dataclass(frozen=True, slots=True)
class PreparedLibrary:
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
    made_of = registered_now()
    with tempfile.TemporaryDirectory(prefix="sift-prepared-") as folder:
        path = Path(folder) / DATABASE_FILENAME
        asyncio.run(_made_at(path))
        left = sorted(one.name for one in Path(folder).iterdir())
        if left != [DATABASE_FILENAME]:
            raise RuntimeError(f"the prepared library was not closed whole: {left}")
        return PreparedLibrary(path.read_bytes(), made_of, os.getpid())


@dataclass(slots=True)
class _State:
    ordinary: bool = False
    library: PreparedLibrary | None = None
    installed: bool = False
    given_at: Path | None = None
    new: set[Path] = field(default_factory=set)


_STATE = _State()


def prepared_library() -> PreparedLibrary | None:
    return _STATE.library


def still_as_given(path: Path) -> bool:
    return _STATE.given_at == path


def just_given(path: Path) -> bool:
    given, _STATE.given_at = still_as_given(path), None
    return given


def _give(data_dir: Path) -> None:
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
    _STATE.ordinary = item.get_closest_marker(STARTS_EMPTY) is None
    if "sift.main" not in sys.modules or item.get_closest_marker("unit") is not None:
        return
    if not _STATE.installed:
        _install()
        _STATE.installed = True
    if _STATE.ordinary and (_STATE.library is None or _STATE.library.made_of != registered_now()):
        _STATE.library = make_library()
