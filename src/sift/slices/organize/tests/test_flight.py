# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several small files of one move in flight at once: how many, in what order, which go alone, and
what a target's room and a failure do to the rest. The files here are waits, not copies."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

import pytest

from sift.slices.organize import flight
from sift.slices.organize.flight import Flight, Held, Pace
from sift.testing.eventually import until
from sift.testing.together import Together

pytestmark = pytest.mark.anyio

#: The size from which a file goes alone, written out rather than read from the module.
SIXTY_FOUR_MB = 64 * 1024 * 1024


class _Files:
    """Files that each take a moment, and who was in flight as each started."""

    def __init__(self, together: int = 1) -> None:
        self.together = Together(together)
        self.flying: set[str] = set()
        self.started: list[str] = []
        self.finished: list[str] = []
        self.beside: dict[str, set[str]] = {}

    def work(
        self,
        name: str,
        *,
        until_begun: str | None = None,
        fails: BaseException | None = None,
    ) -> Callable[[], Coroutine[Any, Any, None]]:
        """One file's move, which `until_begun` holds until the file named has begun."""

        async def run() -> None:
            self.beside[name] = set(self.flying)
            self.started.append(name)
            self.flying.add(name)
            try:
                async with self.together.on_the_loop():
                    if until_begun is not None:
                        await until(lambda: until_begun in self.started, f"{until_begun} begun")
                if fails is not None:
                    raise fails
                self.finished.append(name)
            finally:
                self.flying.discard(name)

        return run


async def _room_enough(wanted: int) -> str | None:
    return None


async def _fly(width: int, files: _Files, sizes: dict[str, int | None]) -> None:
    async with Flight(_at(width)) as flying:
        for name, size in sizes.items():
            await flying.start(files.work(name), size=size, key=name, room=_room_enough)


async def test_small_files_fly_together_up_to_the_width_and_start_in_order() -> None:
    files = _Files(together=4)
    names = [f"f{number}" for number in range(7)]

    await _fly(4, files, dict.fromkeys(names, 10))

    assert files.started == names
    assert sorted(files.finished) == sorted(names)
    assert files.together.most == 4
    assert files.beside["f3"] == {"f0", "f1", "f2"}


async def test_a_width_of_one_is_one_file_at_a_time() -> None:
    files = _Files()

    await _fly(1, files, dict.fromkeys(["a", "b", "c"], 10))

    assert files.together.most == 1 and files.started == ["a", "b", "c"]


async def test_a_file_of_64_mb_goes_alone_and_one_byte_less_does_not() -> None:
    files = _Files()
    sizes: dict[str, int | None] = {
        "small": 10,
        "large": SIXTY_FOUR_MB,
        "after": 10,
        "just_under": SIXTY_FOUR_MB - 1,
        "unknown": None,
        "last": 10,
    }

    async with Flight(_at(4)) as flying:
        for name, size in sizes.items():
            beside = "just_under" if name == "after" else None
            work = files.work(name, until_begun=beside)
            await flying.start(work, size=size, key=name, room=_room_enough)

    assert files.started == list(sizes)
    assert files.beside["large"] == set()
    assert files.beside["after"] == set()
    assert files.beside["just_under"] == {"after"}
    assert files.beside["unknown"] == set() and files.beside["last"] == set()


async def test_the_room_asked_for_counts_every_file_in_flight() -> None:
    files = _Files(together=2)
    asked: list[int] = []

    async def room_for_25(wanted: int) -> str | None:
        asked.append(wanted)
        return None if wanted <= 25 else "full"

    async with Flight(_at(4)) as flying:
        for name in ("a", "b", "c", "d"):
            await flying.start(files.work(name), size=10, key=name, room=room_for_25)

    assert files.together.most == 2
    assert sorted(files.finished) == ["a", "b", "c", "d"]
    assert asked[:3] == [10, 20, 30]


async def test_a_target_without_room_for_one_file_alone_is_held() -> None:
    async def full(wanted: int) -> str | None:
        return "The folder to move to is full."

    with pytest.raises(Held, match="is full"):
        async with Flight(_at(4)) as flying:
            await flying.start(_Files().work("a"), size=10, key="a", room=full)


async def test_two_files_bound_for_one_name_never_fly_together() -> None:
    files = _Files()

    async with Flight(_at(4)) as flying:
        for name in ("a", "b"):
            await flying.start(files.work(name), size=10, key="same", room=_room_enough)

    assert files.beside["b"] == set()


class _Broke(Exception):
    pass


async def test_a_failed_file_starts_no_other_and_those_in_flight_finish() -> None:
    files = _Files()
    let_go = asyncio.Event()

    async def slow() -> None:
        await let_go.wait()
        files.finished.append("slow")

    with pytest.raises(_Broke):
        async with Flight(_at(4)) as flying:
            await flying.start(
                files.work("fails", fails=_Broke()), size=1, key="1", room=_room_enough
            )
            await flying.start(slow, size=1, key="2", room=_room_enough)
            await until(lambda: "fails" in files.started and not files.flying, "the failure")
            await asyncio.sleep(0)
            asyncio.get_running_loop().call_soon(let_go.set)
            await flying.start(files.work("never"), size=1, key="3", room=_room_enough)

    assert files.finished == ["slow"]
    assert "never" not in files.started


async def test_a_failure_found_on_the_way_out_is_raised() -> None:
    files = _Files()

    with pytest.raises(_Broke):
        async with Flight(_at(4)) as flying:
            await flying.start(
                files.work("fails", fails=_Broke()), size=1, key="1", room=_room_enough
            )


async def test_a_stop_waits_for_every_file_in_flight_and_keeps_its_own_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = _Files()
    said: list[str] = []
    monkeypatch.setattr(flight.log, "warning", lambda event, **fields: said.append(event))

    with pytest.raises(KeyError):
        async with Flight(_at(4)) as flying:
            await flying.start(files.work("a", until_begun="b"), size=1, key="a", room=_room_enough)
            await flying.start(files.work("b", fails=_Broke()), size=1, key="b", room=_room_enough)
            raise KeyError("stopped")

    assert files.finished == ["a"] and not files.flying
    assert said == ["organize.flight_failure_after_stop"]


async def test_a_file_whose_task_was_cancelled_is_not_a_failure() -> None:
    files = _Files()

    async with Flight(_at(2)) as flying:

        async def cancelled() -> None:
            raise asyncio.CancelledError

        await flying.start(cancelled, size=1, key="c", room=_room_enough)
        await flying.start(files.work("next"), size=1, key="n", room=_room_enough)

    assert files.finished == ["next"]


def _at(width: int) -> Pace:
    """A pace held at `width`: no window here is long enough to change it."""
    return Pace(cap=width, width=width)
