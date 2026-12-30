# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file opened to be watched: one open is its check, its size and its bytes, and it is refused
wherever the resolved path is."""

from __future__ import annotations

import asyncio
import os
import stat
import sys
import threading
import zipfile
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

import sift.slices.workbench.schema  # noqa: F401  (a write records an event in its table)
from sift.kernel import lanes, uncached
from sift.kernel.archives import ArchiveRefused
from sift.kernel.content import identity_paths, identity_places, opened
from sift.kernel.content.identity import ContentStore
from sift.kernel.content.identity_paths import _confine_to_root
from sift.kernel.content.mounts import Storage
from sift.kernel.content.opened import OpenedFile, open_in_root, open_path, open_to_watch
from sift.kernel.tests.content_helpers import FIXTURES, checked, place
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.fixtures import LibraryRoot
from sift.testing.tools import WINDOWS_ONLY, junction


@pytest.fixture(autouse=True)
def _roots_forgotten() -> None:
    identity_paths._resolved_root.cache_clear()


def _storage(monkeypatch: pytest.MonkeyPatch, *, remote: bool) -> None:
    monkeypatch.setattr(
        identity_paths, "storage_of", lambda _path: Storage(key="\\\\nas\\x\\", remote=remote)
    )


def _tree(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A library folder holding one of everything a recorded path can lead to, by name."""
    root, outside = tmp_path / "root", tmp_path / "outside"
    (root / "a").mkdir(parents=True)
    outside.mkdir()
    (root / "a" / "clip.mp4").write_bytes(b"inside")
    (outside / "secret.mp4").write_bytes(b"outside")
    cases = {"a plain file": "a/clip.mp4", "no such file": "a/gone.mp4", "a folder": "a"}
    if sys.platform == "win32":
        junction(root / "leads-out", outside)
        junction(root / "leads-in", root / "a")
        cases["a junction itself"] = "leads-out"
        cases["a file past a junction that leads out"] = "leads-out/secret.mp4"
        cases["a file past a junction that stays in"] = "leads-in/clip.mp4"
    try:
        os.symlink(outside / "secret.mp4", root / "link-out.mp4")
        os.symlink(root / "a" / "clip.mp4", root / "link-in.mp4")
        os.symlink(root / "loop.mp4", root / "loop.mp4")
    except OSError:
        return root, cases  # Windows gives symlinks only to some accounts.
    cases["a link that leads out"] = "link-out.mp4"
    cases["a link that stays in"] = "link-in.mp4"
    cases["a link to itself"] = "loop.mp4"
    return root, cases


def _verdict(asked: Callable[[], tuple[Path, bytes]]) -> tuple[str, object]:
    try:
        return "read", asked()
    except ValueError:
        return "refused", None
    except OSError:
        return "nothing there", None


@pytest.mark.parametrize("remote", [True, False], ids=["share", "local"])
def test_every_path_is_judged_as_resolving_it_first_judges_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, remote: bool
) -> None:
    _storage(monkeypatch, remote=remote)
    root, cases = _tree(tmp_path)

    def resolved_first(candidate: Path) -> tuple[Path, bytes]:
        path = _confine_to_root(candidate, root, "loc")
        return path, path.read_bytes()

    def opened_once(candidate: Path) -> tuple[Path, bytes]:
        held = open_in_root(candidate, root, "loc")
        try:
            return held.path, held.read(0, held.stat.st_size)
        finally:
            held.close()

    before = {name: _verdict(partial(resolved_first, root / rel)) for name, rel in cases.items()}
    after = {name: _verdict(partial(opened_once, root / rel)) for name, rel in cases.items()}

    assert after == before
    assert before["a plain file"][0] == "read"
    if sys.platform == "win32":
        assert after["a junction itself"][0] == "refused"
        if not remote:
            assert after["a file past a junction that leads out"][0] == "refused"
    if "a link that leads out" in cases:
        assert after["a link that leads out"][0] == "refused"


def test_a_plain_file_on_a_share_is_asked_for_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _storage(monkeypatch, remote=True)
    root, _ = _tree(tmp_path)
    open_in_root(root / "a" / "clip.mp4", root, "loc").close()  # the root's own resolve, once
    asked: list[str] = []
    itself = opened._descriptor_of_itself

    def noted(path: Path) -> int:
        asked.append("open")
        return itself(path)

    def refused(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("asked the share again")

    monkeypatch.setattr(opened, "_descriptor_of_itself", noted)
    with monkeypatch.context() as share:
        # Elsewhere than on Windows the one open is `os.open` itself.
        for name in ("lstat", "stat", "open")[: 3 if sys.platform == "win32" else 2]:
            share.setattr(os, name, refused)
        held = open_in_root(root / "a" / "clip.mp4", root, "loc")
        got = (held.stat.st_size, held.read(2, 3))
        held.close()

    assert got == (6, b"sid")
    assert asked == ["open"]


def test_a_reparse_point_is_let_go_and_judged_by_the_ordinary_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mark every reparse point carries is stood in for by one every new file has."""
    _storage(monkeypatch, remote=True)
    root, _ = _tree(tmp_path)
    clip = root / "a" / "clip.mp4"
    monkeypatch.setattr(opened, "_REPARSE_POINT", 0xFFFFFFFF)
    monkeypatch.setattr(os, "fstat", lambda _fd, _real=os.fstat: _Marked(_real(_fd)))
    closed: list[Path] = []
    close = OpenedFile.close

    def noted(self: OpenedFile) -> None:
        closed.append(self.path)
        close(self)

    monkeypatch.setattr(OpenedFile, "close", noted)
    judged: list[Path] = []

    def refuses(candidate: Path, _root: Path, location_id: str) -> Path:
        judged.append(candidate)
        raise ValueError(location_id)

    monkeypatch.setattr(opened, "_confine_to_root", refuses)

    with pytest.raises(ValueError, match="loc"):
        open_in_root(clip, root, "loc")
    assert judged == closed == [clip]


class _Marked:
    """A stat result whose file attributes say reparse point."""

    st_file_attributes = 0x400

    def __init__(self, found: os.stat_result) -> None:
        self.st_mode = found.st_mode
        self.st_size = found.st_size


@WINDOWS_ONLY
def test_a_file_on_a_share_is_opened_without_following_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FILE_FLAG_OPEN_REPARSE_POINT, said to the system: without it a link opens what it leads to,
    which looks like a plain file."""
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    real = uncached.kernel32()
    flags: list[int] = []

    class Spied:
        @staticmethod
        def CreateFileW(*args: Any) -> Any:
            flags.append(args[5])
            return real.CreateFileW(*args)

    monkeypatch.setattr(opened, "kernel32", lambda: Spied)
    held = opened._itself(clip)
    assert held is not None
    held.close()
    assert flags == [0x00200000]


@pytest.mark.integration
@pytest.mark.parametrize(
    "recorded", ["../outside/secret.mp4", "D:/secret.mp4", "\\\\nas\\other\\secret.mp4", "/etc/x"]
)
async def test_a_path_that_leaves_its_folder_is_refused_before_anything_is_opened(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Any,
    monkeypatch: pytest.MonkeyPatch,
    recorded: str,
) -> None:
    target = place("accepted.jpg", library_root, "one.jpg")
    ingested = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="one.jpg"
    )
    asked: list[object] = []
    monkeypatch.setattr(identity_places, "open_in_root", lambda *args: asked.append(args))

    with pytest.raises(ValueError):
        await content_store.open_to_watch(replace(ingested.location, rel_path=recorded))
    assert asked == []


async def test_a_file_that_opens_after_nobody_waits_is_closed_off_the_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    begun, go, closed = threading.Event(), threading.Event(), threading.Event()
    closed_on: list[threading.Thread] = []

    def slowly() -> OpenedFile:
        begun.set()
        go.wait(EVENTUALLY_SECONDS)
        return open_path(clip)

    close = OpenedFile.close

    def noted(self: OpenedFile) -> None:
        close(self)
        closed_on.append(threading.current_thread())
        closed.set()

    monkeypatch.setattr(OpenedFile, "close", noted)
    waiting = asyncio.create_task(open_to_watch(clip, slowly))
    assert await asyncio.to_thread(begun.wait, EVENTUALLY_SECONDS)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    go.set()
    assert await asyncio.to_thread(closed.wait, EVENTUALLY_SECONDS)
    assert closed_on[0] is not threading.current_thread()


async def test_a_file_that_would_not_open_after_nobody_waits_is_let_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    begun, go, settled = threading.Event(), threading.Event(), asyncio.Event()
    raised: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, said: raised.append(said))

    def gone_meanwhile() -> OpenedFile:
        begun.set()
        go.wait(EVENTUALLY_SECONDS)
        raise FileNotFoundError

    unclaimed = opened._unclaimed

    def noted(done: asyncio.Future[OpenedFile]) -> None:
        settled.set()
        unclaimed(done)

    monkeypatch.setattr(opened, "_unclaimed", noted)
    waiting = asyncio.create_task(open_to_watch(tmp_path / "clip.mp4", gone_meanwhile))
    assert await asyncio.to_thread(begun.wait, EVENTUALLY_SECONDS)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    go.set()
    await asyncio.wait_for(settled.wait(), EVENTUALLY_SECONDS)
    assert raised == []


def test_what_is_no_file_is_nothing_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    monkeypatch.setattr(stat, "S_ISREG", lambda _mode: False)
    with pytest.raises(FileNotFoundError):
        open_path(clip)


def _hidden_once(copy: Path) -> Callable[[str], bool]:
    """`os.path.isfile` that has not seen `copy` the first time it is asked."""
    asked: list[Path] = []
    look = os.path.isfile

    def looked(path: str) -> bool:
        if Path(path) == copy and not asked:
            asked.append(copy)
            return False
        return look(path)

    return looked


@pytest.mark.integration
async def test_a_picture_somebody_waits_for_is_pulled_past_a_full_lane_and_the_caches_upkeep(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every place of the archive's storage held by a pass, and the cache being held to its budget:
    the picture is answered behind neither. A pass's own pull still waits its turn."""
    picture = (FIXTURES / "accepted.jpg").read_bytes()
    with zipfile.ZipFile(library_root.path / "shoot.zip", "w") as writing:
        writing.writestr("001.jpg", picture)
    scratch = tmp_path / "001.jpg"
    scratch.write_bytes(picture)
    ingested = await content_store.ingest(
        checked(scratch, settings),
        root_id=library_root.id,
        rel_path="shoot.zip/001.jpg",
        archive_rel_path="shoot.zip",
        member_path="001.jpg",
    )
    upkeep = asyncio.Event()

    async def held_up(*_args: object) -> None:
        await upkeep.wait()
        raise RuntimeError("the cache's disk went")

    monkeypatch.setattr(content_store, "_keep", held_up)
    held = lanes.StorageLanes(seek_penalty=lambda _storage: True)
    lanes.install(held)
    try:
        lane = held.lane_for(library_root.path / "shoot.zip")
        full, let_go = asyncio.Event(), asyncio.Event()

        async def holds() -> None:
            async with lanes.reading(library_root.path / "x"):
                if lane.active == lane.limit:
                    full.set()
                await let_go.wait()

        # Each place in a task of its own, as a read inside a held place asks for none.
        holding = [asyncio.create_task(holds()) for _ in range(lane.limit)]
        await asyncio.wait_for(full.wait(), EVENTUALLY_SECONDS)
        passing = asyncio.create_task(content_store._materialised(ingested.location))
        shown = await asyncio.wait_for(
            content_store.open_to_watch(ingested.location), EVENTUALLY_SECONDS
        )
        assert shown.read(0, len(picture)) == picture
        assert not passing.done() and lane.active == lane.limit
        # A pass is reading the copy, so nothing can be put in its place: that copy is shown.
        monkeypatch.setattr(os.path, "isfile", _hidden_once(shown.path))
        again = await content_store.open_to_watch(ingested.location)
        assert again.path == shown.path
        again.close()
        shown.close()
        passing.cancel()
        let_go.set()
        await asyncio.gather(*holding)
        assert identity_places._UPKEEP
        upkeep.set()
        await asyncio.wait(set(identity_places._UPKEEP))
        await asyncio.sleep(0)
        assert not identity_places._UPKEEP
    finally:
        lanes.install(None)


async def test_a_recorded_file_is_opened_at_its_own_path(
    content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    target = place("accepted.jpg", library_root, "one.jpg")
    ingested = await content_store.ingest(
        checked(target, settings), root_id=library_root.id, rel_path="one.jpg"
    )

    shown = await content_store.open_to_watch(ingested.location)
    try:
        assert shown.read(0, 1 << 20) == target.read_bytes()
    finally:
        shown.close()


async def test_a_picture_is_shown_from_its_archive_and_one_not_in_it_is_refused(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    picture = (FIXTURES / "accepted.jpg").read_bytes()
    with zipfile.ZipFile(library_root.path / "shoot.zip", "w") as writing:
        writing.writestr("001.jpg", picture)
    scratch = tmp_path / "001.jpg"
    scratch.write_bytes(picture)
    ingested = await content_store.ingest(
        checked(scratch, settings),
        root_id=library_root.id,
        rel_path="shoot.zip/001.jpg",
        archive_rel_path="shoot.zip",
        member_path="001.jpg",
    )

    with pytest.raises(ArchiveRefused):
        await content_store.open_to_watch(replace(ingested.location, member_path="002.jpg"))

    kept, settled = identity_places._kept, asyncio.Event()

    def noted(task: asyncio.Task[None]) -> None:
        kept(task)
        settled.set()

    monkeypatch.setattr(identity_places, "_kept", noted)
    with capture_logs() as logs:
        shown = await content_store.open_to_watch(ingested.location)
        assert shown.read(0, len(picture)) == picture
        shown.close()
        await asyncio.wait_for(settled.wait(), EVENTUALLY_SECONDS)
    assert "content.cache_not_kept" not in [one["event"] for one in logs]
