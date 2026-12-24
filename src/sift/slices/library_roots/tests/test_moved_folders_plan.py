# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folder plan of a walk: the same answer as the rules written the slow way, and off the loop."""

from __future__ import annotations

import random
import threading
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any

import pytest

from sift.slices.library_roots import moved_folders
from sift.slices.library_roots.moved_folders import FolderPlan
from sift.slices.library_roots.walking import FolderMoves, Walk, Walked

type Item = tuple[str, int | None]
type Tree = dict[str, set[Item]]

#: Few enough that made-up folders share them; the dots and spaces sort around the slash.
FOLDERS = ("a", "b", "a b", "a-b", "a.b", "v1.0", ".kept", "A\u00f1o")
FILES = ("cover.jpg", "01.jpg", "02.jpg", "clip.mp4", "set.zip", "no-dot")
SEEDS = range(1500)


# --- the rules, compared pair by pair -------------------------------------------------------------


def _above(rel_path: str) -> str:
    parent = str(PurePosixPath(rel_path).parent)
    return "" if parent == "." else parent


def _slow_overlap(recorded: set[Item], listed: set[Item]) -> int:
    return sum(
        any(
            name == other and (size is None or found is None or size == found)
            for other, found in listed
        )
        for name, size in recorded
    )


def _slow_same(recorded: set[Item], listed: set[Item]) -> bool:
    hits = _slow_overlap(recorded, listed)
    return hits * 2 > len(recorded) and hits * 2 > len(listed)


def _slow_pairs(
    vanished: Tree, appeared: Tree, known: set[str], on_disk: set[str]
) -> dict[str, str]:
    fits = [
        (was, now)
        for was in vanished
        for now in appeared
        if _slow_same(vanished[was], appeared[now])
    ]
    pairs = {
        was: now
        for was, now in fits
        if [one for one, _ in fits].count(was) == 1 and [one for _, one in fits].count(now) == 1
    }
    growing = True
    while growing:
        growing = False
        for was, now in list(pairs.items()):
            over, onto = _above(was), _above(now)
            if over not in vanished or onto not in appeared:
                continue
            if over in pairs or onto in pairs.values():
                continue
            pairs[over] = onto
            growing = True

    def bare(tree: Tree, paired: Iterable[str], among: set[str]) -> list[str]:
        return [
            one
            for one in tree
            if not tree[one]
            and one not in paired
            and not any(other.startswith(one + "/") for other in among)
        ]

    went, came = bare(vanished, set(pairs), known), bare(appeared, set(pairs.values()), on_disk)
    for was in went:
        here = [one for one in came if _above(one) == _above(was)]
        if len(here) == 1 and [_above(one) for one in went].count(_above(was)) == 1:
            pairs[was] = here[0]
    return pairs


def _slow_plan(
    recorded: Tree, disk: Tree, known: Sequence[str], unlisted: set[str], under: str
) -> FolderPlan:
    shut = {one for one in known if any(one.startswith(other + "/") for other in unlisted)}
    on_disk = set(disk) | shut
    vanished = {one: recorded[one] for one in known if one not in on_disk}
    appeared = {one: disk[one] for one in disk if one not in known and one not in unlisted}
    pairs = _slow_pairs(vanished, appeared, set(known), on_disk)
    ordered = tuple(sorted(pairs.items(), key=lambda pair: (pair[0].count("/"), pair[0])))

    paths, made = set(known), []
    for was, now in ordered:
        if was not in paths:
            continue
        above = _above(now)
        while above:
            paths.add(above)
            above = _above(above)
        if now in paths:
            continue
        paths = {
            now + one[len(was) :] if one == was or one.startswith(was + "/") else one
            for one in paths
        }
        made.append((was, now))
    settled = {
        one for one in paths if one != under and one.startswith(under + "/" if under else "")
    }
    return FolderPlan(
        pairs=ordered,
        moves=FolderMoves(tuple(made)),
        added=tuple(sorted(on_disk - settled)),
        removed=tuple(sorted(settled - on_disk, reverse=True)),
    )


# --- made-up trees --------------------------------------------------------------------------------


def _with_parents(tree: Tree) -> Tree:
    for one in list(tree):
        while one := _above(one):
            tree.setdefault(one, set())
    return tree


def _place(chance: random.Random, tree: Tree) -> str:
    over = chance.choice(["", *sorted(tree)])
    name = chance.choice(FOLDERS) + chance.choice(("", "", "2", "3"))
    return f"{over}/{name}" if over and over.count("/") < 3 else name


def _drawn(chance: random.Random) -> set[Item]:
    if chance.random() < 0.35:
        return set()
    # Mostly sizes of its own, sometimes stock files every folder holds.
    top = chance.choice((2, 40, 4000))
    return {(chance.choice(FILES), chance.randrange(top)) for _ in range(chance.randrange(1, 6))}


def _moved(tree: Tree, was: str, now: str) -> Tree:
    if now == was or now.startswith(was + "/"):
        return tree
    after: Tree = {}
    for one, files in tree.items():
        to = now + one[len(was) :] if one == was or one.startswith(was + "/") else one
        after[to] = after.get(to, set()) | files
    return after


def _rearranged(chance: random.Random, tree: Tree) -> Tree:
    disk = {one: set(files) for one, files in tree.items()}
    for _ in range(chance.randrange(0, 7)):
        if not disk:
            break
        one = chance.choice(sorted(disk))
        match chance.choice(
            ("move", "move", "move", "copy", "swap", "drop", "new", "files", "bare")
        ):
            case "move":
                disk = _moved(disk, one, _place(chance, disk))
            case "copy":
                disk[_place(chance, disk)] = set(disk[one])
            case "swap":
                other = chance.choice(sorted(disk))
                disk[one], disk[other] = disk[other], disk[one]
            case "drop":
                disk = {
                    at: files for at, files in disk.items() if not (at + "/").startswith(one + "/")
                }
            case "new":
                disk[_place(chance, disk)] = _drawn(chance)
            case "files":
                disk[one] = set(chance.sample(sorted(disk[one]), len(disk[one]) // 2)) | _drawn(
                    chance
                )
            case _:
                disk[_place(chance, disk)] = set()
    return _with_parents(disk)


class _Made:
    """One made-up library: what is recorded, what the disk holds, and the walk between them."""

    def __init__(self, seed: int) -> None:
        chance = random.Random(seed)
        self.under = chance.choice(("", "", "top", "top/in"))
        before: Tree = {}
        for _ in range(chance.randrange(0, 14)):
            before[_place(chance, before)] = _drawn(chance)
        before = _with_parents(before)
        disk = _rearranged(chance, before)
        unlisted = {one for one in disk if chance.random() < 0.03}
        disk = {
            one: set() if one in unlisted else files
            for one, files in disk.items()
            if not any(one.startswith(other + "/") for other in unlisted)
        }

        prefix = self.under + "/" if self.under else ""
        self.known = [prefix + one for one in before]
        chance.shuffle(self.known)
        self.refused: dict[str, tuple[int, int]] = {}
        self.held: dict[str, list[Any]] = {}
        self.recorded: Tree = {}
        for one, files in before.items():
            held, items = [], set[Item]()
            for name, size in sorted(files, key=str):
                if name == "set.zip":
                    held.append(_row(inside=f"{prefix}{one}/{name}"))
                    items.add((name, None))
                elif chance.random() < 0.1 and f"{prefix}{one}/{name}" not in self.refused:
                    self.refused[f"{prefix}{one}/{name}"] = (size or 0, 1)
                    items.add((name, size))
                else:
                    held.append(_row(name=name, size=size))
                    items.add((name, size))
            self.held[prefix + one], self.recorded[prefix + one] = held, items
        self.disk = {prefix + one: files for one, files in disk.items()}
        self.unlisted = {prefix + one for one in unlisted}
        inside = [(f"{one}/{name}", size) for one, files in disk.items() for name, size in files]
        self.walk = Walk(
            files=tuple(
                Walked(rel_path=at, path=Path(at), size=size or 0, mtime_ns=1)
                for at, size in [*inside, ("beside.jpg", 7)]
            ),
            directories=tuple(disk),
            unlisted=tuple(unlisted),
        )

    async def folders_in_subtree(self, _root_id: str, under: str) -> list[Any]:
        return [SimpleNamespace(id=one, rel_path=one) for one in [under, *self.known]]

    async def locations_in_folder(self, folder_id: str) -> list[Any]:
        return self.held[folder_id]

    async def rejections_of_root(self, _root_id: str) -> dict[str, tuple[int, int]]:
        return self.refused

    async def plan(self) -> FolderPlan | None:
        return await moved_folders._plan_folders(
            SimpleNamespace(library=self),
            root_id="made-up",
            root_abs=Path("made-up"),
            under=self.under,
            walk=self.walk,
            prefix=self.under + "/" if self.under else "",
            service=self,  # type: ignore[arg-type]
        )

    def expected(self) -> FolderPlan:
        return _slow_plan(self.recorded, self.disk, self.known, self.unlisted, self.under)


def _row(*, name: str = "", size: int | None = None, inside: str | None = None) -> Any:
    return SimpleNamespace(
        inside_an_archive=inside is not None,
        archive_rel_path=inside,
        filename=name,
        size_bytes=size,
    )


@pytest.fixture
def nothing_made_since(monkeypatch: pytest.MonkeyPatch) -> None:
    """The disk holds what the walk listed."""
    monkeypatch.setattr(moved_folders, "_there_now", lambda *_: set())


async def test_every_made_up_tree_gets_the_plan_the_slow_rules_give(
    nothing_made_since: None,
) -> None:
    seen: Counter[str] = Counter()
    for seed in SEEDS:
        made = _Made(seed)
        expected = made.expected()

        assert await made.plan() == expected, f"tree {seed}"

        seen["moved"] += bool(expected.moves.pairs)
        seen["carried along"] += len(expected.pairs) > len(expected.moves.pairs)
        seen["empty and paired"] += any(not made.recorded[was] for was, _ in expected.pairs)
        seen["changed depth"] += any(
            was.count("/") != now.count("/") for was, now in expected.pairs
        )
        seen["gone and new, unpaired"] += bool(expected.added and expected.removed)
    # Trees that never reached a rule would agree about it for nothing.
    assert len(seen) == 5 and min(seen.values()) >= 50, seen


async def test_only_folders_sharing_a_file_are_compared(
    nothing_made_since: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sixty renamed folders of camera files, the same names in each: sixty comparisons."""
    made = _Made(0)
    made.under, made.unlisted, made.refused = "", set(), {}
    made.known = [f"was-{one}" for one in range(60)]
    made.held = {
        f"was-{one}": [_row(name=f"{at}.jpg", size=one * 10 + at) for at in range(3)]
        for one in range(60)
    }
    made.walk = Walk(
        files=tuple(
            Walked(rel_path=f"now-{one}/{at}.jpg", path=Path(), size=one * 10 + at, mtime_ns=1)
            for one in range(60)
            for at in range(3)
        ),
        directories=tuple(f"now-{one}" for one in range(60)),
    )
    compared = 0
    overlap = moved_folders._overlap

    def counted(recorded: set[Item], listed: set[Item]) -> int:
        nonlocal compared
        compared += 1
        return overlap(recorded, listed)

    monkeypatch.setattr(moved_folders, "_overlap", counted)

    plan = await made.plan()

    assert plan is not None
    assert set(plan.pairs) == {(f"was-{one}", f"now-{one}") for one in range(60)}
    assert compared == 60


@pytest.mark.parametrize("stretch", ["_filed_by_folder", "_planned"])
async def test_the_work_a_whole_library_sizes_runs_off_the_loop(
    stretch: str, nothing_made_since: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran_on: list[int] = []
    real = getattr(moved_folders, stretch)

    def noted(*args: Any, **kwargs: Any) -> Any:
        ran_on.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(moved_folders, stretch, noted)

    await _Made(1).plan()

    assert len(ran_on) == 1 and ran_on[0] != threading.get_ident()
