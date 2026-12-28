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
from sift.slices.delete import refusals, service, unlinking
from sift.slices.delete.service import Deleter

from .conftest import Library

pytestmark = pytest.mark.integration

_FFMPEG = [Holder(4321, "ffmpeg.exe", ours=True)]


def _held() -> OSError:
    error = PermissionError(errno.EACCES, "The process cannot access the file")
    error.winerror = 32  # type: ignore[attr-defined,unused-ignore]
    return error


class _Asked:
    """`who_holds` answering `holders`, with the files it was asked about."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.paths: list[Path] = []
        self.holders = _FFMPEG

        async def who_holds(path: Path, **_: Any) -> list[Holder]:
            self.paths.append(path)
            return self.holders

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


_PLAYER = Holder(77, "player.exe", ours=False)


@pytest.mark.parametrize(
    ("holders", "one", "many"),
    [
        (_FFMPEG, refusals.IN_USE_BY_SIFT, refusals.IN_USE_BY_SIFT_MANY),
        ([*_FFMPEG, _PLAYER], refusals.IN_USE, refusals.IN_USE_MANY),
        ([], refusals.IN_USE, refusals.IN_USE_MANY),
    ],
)
async def test_the_refusal_blames_another_program_only_where_sift_is_not_what_holds_it(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
    holders: list[Holder],
    one: str,
    many: str,
) -> None:
    held = await add_file(managed, "held.mp4")
    asked = _Asked(monkeypatch)
    asked.holders = holders
    _refusing(monkeypatch, {"held.mp4"}, _held())

    done = await deleter.remove_many([held.asset.id], mode="disk", actor=admin)

    assert (done.reason, done.reason_many, done.in_use) == (one, many, 1)
    assert done.in_use_by_sift is (one == refusals.IN_USE_BY_SIFT)


async def test_one_file_of_several_that_another_program_holds_keeps_the_count_on_it() -> None:
    ours, theirs, unknown = _held(), _held(), _held()
    ours.__dict__["held_by_sift"], theirs.__dict__["held_by_sift"] = True, False
    tally = service._Tally(0, 0, None, None, False)

    said = []
    for error in (unknown, ours, unknown, theirs, ours):
        tally.in_use_heard(error)
        said.append(tally.removal().in_use_by_sift)

    assert said == [False, True, True, False, False]


async def test_files_of_a_folder_held_by_sift_and_by_another_program_blame_the_other() -> None:
    ours, theirs, unknown = _held(), _held(), _held()
    ours.__dict__["held_by_sift"], theirs.__dict__["held_by_sift"] = True, False

    assert refusals.why_kept([ours, unknown])[1] == refusals.IN_USE_BY_SIFT_MANY
    assert refusals.why_kept([ours, theirs])[1] == refusals.IN_USE_MANY
    assert refusals.why_kept([ours, OSError(errno.EIO, "")])[1] == refusals.NOT_DELETED_MANY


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
