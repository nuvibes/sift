# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file the disk keeps because another program has it open: the log names that program."""

from __future__ import annotations

import errno
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel import file_holders
from sift.kernel.access import Viewer
from sift.kernel.file_holders import Holder
from sift.slices.delete import service, unlinking
from sift.slices.delete.service import Deleter

from .conftest import Library

pytestmark = pytest.mark.integration

_FFMPEG = [Holder(4321, "ffmpeg.exe", ours=True)]


def _held() -> OSError:
    error = PermissionError(errno.EACCES, "The process cannot access the file")
    error.winerror = 32  # type: ignore[attr-defined,unused-ignore]
    return error


class _Asked:
    """`who_holds` answering `_FFMPEG`, with the files it was asked about."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.paths: list[Path] = []

        async def who_holds(path: Path, **_: Any) -> list[Holder]:
            self.paths.append(path)
            return _FFMPEG

        monkeypatch.setattr(file_holders, "who_holds", who_holds)


def _refusing(monkeypatch: pytest.MonkeyPatch, names: set[str], error: OSError) -> None:
    real = service._unlink

    def delete(target: Path) -> None:
        if target.name in names:
            raise error
        real(target)

    monkeypatch.setattr(service, "_unlink", delete)


def _kept(logs: list[MutableMapping[str, Any]]) -> list[MutableMapping[str, Any]]:
    return [entry for entry in logs if entry["event"] == "delete.kept_on_disk"]


async def test_a_held_file_in_a_selection_names_its_holder(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held = await add_file(managed, "held.mp4")
    asked = _Asked(monkeypatch)
    _refusing(monkeypatch, {"held.mp4"}, _held())

    with capture_logs() as logs:
        done = await deleter.remove_many([held.asset.id], mode="disk", actor=admin)

    assert done.in_use == 1
    [line] = _kept(logs)
    assert line["holders"] == "ffmpeg.exe 4321 (Sift)"
    assert [one.name for one in asked.paths] == ["held.mp4"]


async def test_a_held_file_removed_alone_names_its_holder(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held = await add_file(managed, "held.mp4")
    _Asked(monkeypatch)
    _refusing(monkeypatch, {"held.mp4"}, _held())

    with capture_logs() as logs, pytest.raises(PermissionError):
        await deleter.remove(held.asset.id, mode="disk", actor=admin)

    [line] = _kept(logs)
    assert line["holders"] == "ffmpeg.exe 4321 (Sift)"
    assert line["asset_id"] == held.asset.id


async def test_a_refusal_that_is_not_a_held_file_asks_nobody(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept = await add_file(managed, "kept.mp4")
    asked = _Asked(monkeypatch)
    _refusing(monkeypatch, {"kept.mp4"}, OSError(errno.EIO, "input/output error"))

    with capture_logs() as logs:
        await deleter.remove_many([kept.asset.id], mode="disk", actor=admin)

    [line] = _kept(logs)
    assert "holders" not in line
    assert asked.paths == []


async def test_a_page_of_held_files_asks_about_only_the_first_few(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names = {f"clip{index}.mp4" for index in range(unlinking.HOLDERS_ASKED + 2)}
    files = [await add_file(managed, name) for name in sorted(names)]
    asked = _Asked(monkeypatch)
    _refusing(monkeypatch, names, _held())

    with capture_logs() as logs:
        await deleter.remove_many(
            list(dict.fromkeys(one.asset.id for one in files)), mode="disk", actor=admin
        )

    lines = _kept(logs)
    assert len(lines) == len(names)
    assert len(asked.paths) == unlinking.HOLDERS_ASKED
    assert sum(line["holders"] == "not asked" for line in lines) == 2
