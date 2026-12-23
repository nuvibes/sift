# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap's own files are read for their digest from the data folder, which can share a library
folder's disk: a disk that stops answering ends the read."""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.swap import ingest, transfer
from sift.slices.swap.tests.test_received_costs import _Conn, _Side


@pytest.fixture
def staged(tmp_path: Path) -> Path:
    path = tmp_path / "staging" / "a.part"
    path.parent.mkdir()
    path.write_bytes(b"a staged file")
    return path


@pytest.fixture
def disks(monkeypatch: pytest.MonkeyPatch, staged: Path) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, staging=staged.parent)
    yield silent
    silent.release()


def _state(staged: Path, *, once: bool) -> Any:
    size = staged.stat().st_size
    return SimpleNamespace(path=staged, size=size, once=once, count=1, digest="0")


def _received(staged: Path) -> Any:
    return SimpleNamespace(key="a", checked=False, staged=staged, digest="0")


_WHOLE_OF: Any = _Side._whole_of
_AS_OFFERED: Any = ingest._refuse_unless_as_offered

ASKS: dict[str, Callable[[Path], Any]] = {
    "received": lambda path: _WHOLE_OF(None, None, 0, _state(path, once=False)),
    "received by pieces": lambda path: _WHOLE_OF(
        None, _Conn([{"file": 0, "pieces": "0"}]), 0, _state(path, once=True)
    ),
    "landing": lambda path: _AS_OFFERED(
        SimpleNamespace(wanted={"a"}, short_id="s"), _received(path)
    ),
    "sending": lambda path: transfer.with_digest(transfer.Prepared(path, 13)),
}


@pytest.mark.parametrize("ask", ASKS)
async def test_a_digest_that_goes_unanswered_is_given_up(
    disks: SilentDisk, staged: Path, ask: str
) -> None:
    disks.hangs(Path, "open", about=staged)
    disks.hangs(io, "FileIO", about=staged)
    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await ASKS[ask](staged)
    assert stopped.value.storage == "staging"
    await disks.answers()
