# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a folder's files go once Sift has finished with them: one rule per folder.

A rule on a library folder or on any folder inside one names a folder to move its files to, on any
disk. The nearest rule above a file is the one that moves it, and the folders between the ruled
folder and the file are kept at the target: `ruled/a/b/x` lands at `target/a/b/x`. A rule moves
files as they finish, or only when somebody presses for it.

A target is never inside a folder with a rule, so a moved file is never moved again by a rule and
two rules cannot hand files back and forth.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from pathlib import Path

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import LibraryStore
from sift.kernel.db import Connection, Database, Row, register_schema_initializer
from sift.kernel.ids import new_id
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.long_paths import real_path, system_path
from sift.kernel.migrations import column_exists
from sift.kernel.paths import PathEscape, confine
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.slices.organize.asking import ask

COMPONENT = "move_rules"
VERSION = 2

_CREATE = """
CREATE TABLE IF NOT EXISTS move_rules (
  id               TEXT PRIMARY KEY,
  folder_id        TEXT NOT NULL UNIQUE,
  target_folder_id TEXT NOT NULL,
  timing           TEXT NOT NULL CHECK(timing IN ('finished', 'pressed')),
  -- What the last run of the rule said: why it is waiting, or what it left where it was.
  said             TEXT,
  -- How many times in a row the target could not take files, for the wait before the next try.
  waits            INTEGER NOT NULL DEFAULT 0,
  -- Until when the rule waits for its target; 0 when it is not waiting.
  wait_until       INTEGER NOT NULL DEFAULT 0,
  -- Whether each copy is read back whole and compared before its original is removed.
  checked          INTEGER NOT NULL DEFAULT 1,
  created_at       INTEGER NOT NULL,
  updated_at       INTEGER NOT NULL
)
"""


_ADD_CHECKED = "ALTER TABLE move_rules ADD COLUMN checked INTEGER NOT NULL DEFAULT 1"


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE)
    # Every rule made before the choice keeps the whole check.
    if 0 < on_disk < 2 and not await column_exists(connection, "move_rules", "checked"):
        await connection.execute(_ADD_CHECKED)


register_schema_initializer(COMPONENT, VERSION, initialize, baseline=1)


class Timing(StrEnum):
    """When a rule moves its files."""

    #: As each file finishes: nothing is lacking and nothing is waiting to be done to it.
    FINISHED = "finished"
    #: Only when somebody presses Move finished files now.
    PRESSED = "pressed"


@dataclass(frozen=True, slots=True)
class Rule:
    """One folder's rule, and what its last run said."""

    id: str
    folder_id: str
    target_folder_id: str
    timing: Timing
    said: str | None = None
    #: When it was last set, or a run of it last said something.
    said_at: int = 0
    waits: int = 0
    wait_until: int = 0
    #: Each copy read back whole and compared; off, only its size and both ends are.
    checked: bool = True


@dataclass(frozen=True, slots=True)
class Spot:
    """A folder as a library folder and the path inside it; the library folder's own is ''."""

    root_id: str
    rel_path: str

    def holds(self, root_id: str, rel_path: str) -> bool:
        """Whether this path is this folder or anything inside it."""
        return root_id == self.root_id and (
            not self.rel_path
            or rel_path == self.rel_path
            or rel_path.startswith(self.rel_path + "/")
        )

    def below(self, rel_path: str) -> str:
        """The part of a path inside this folder: what is kept at the target."""
        return rel_path[len(self.rel_path) + 1 :] if self.rel_path else rel_path


@dataclass(frozen=True, slots=True)
class Placed:
    """A rule with both of its folders where they are now."""

    rule: Rule
    source: Spot
    target: Spot

    def destination(self, rel_path: str) -> str:
        """Where a file of the ruled folder lands, the folders below the ruled one kept."""
        rest = self.source.below(rel_path)
        return f"{self.target.rel_path}/{rest}" if self.target.rel_path else rest


class RuleRefused(ValueError):
    """A rule that cannot be kept, and the sentence that says why."""


INSIDE_ITSELF = (
    "The destination folder is inside the origin folder, so the files would move"
    " twice. Choose another folder."
)
INSIDE_A_RULE = (
    "Another rule moves files out of that folder, so the files would move twice."
    " Choose another folder."
)
HOLDS_A_TARGET = (
    "Another rule moves files into this folder, so the files would move twice. Choose"
    " another folder."
)
NO_FOLDER = "Sift can't find that folder."
NOT_IN_THE_LIBRARY = "That folder isn't in your library. Add it as a library folder first."


def _rule(row: Row) -> Rule:
    return Rule(
        id=str(row["id"]),
        folder_id=str(row["folder_id"]),
        target_folder_id=str(row["target_folder_id"]),
        timing=Timing(str(row["timing"])),
        said=row["said"],
        said_at=int(row["updated_at"]),
        waits=int(row["waits"]),
        wait_until=int(row["wait_until"]),
        checked=bool(row["checked"]),
    )


_ALL = "SELECT * FROM move_rules ORDER BY id"
_ONE = "SELECT * FROM move_rules WHERE id = ?"
_PUT = """
INSERT INTO move_rules (id, folder_id, target_folder_id, timing, said, waits, wait_until,
                        checked, created_at, updated_at)
VALUES (?, ?, ?, ?, NULL, 0, 0, ?, ?, ?)
ON CONFLICT(folder_id) DO UPDATE SET
  target_folder_id = excluded.target_folder_id,
  timing = excluded.timing,
  checked = excluded.checked,
  said = NULL, waits = 0, wait_until = 0,
  updated_at = excluded.updated_at
RETURNING *
"""
_GIVE = """
INSERT INTO move_rules (id, folder_id, target_folder_id, timing, said, waits, wait_until,
                        checked, created_at, updated_at)
VALUES (?, ?, ?, ?, NULL, 0, 0, ?, ?, ?)
ON CONFLICT(folder_id) DO NOTHING
"""
_REMOVE = "DELETE FROM move_rules WHERE id = ? RETURNING id"
_SAY = "UPDATE move_rules SET said = ?, waits = ?, wait_until = ?, updated_at = ? WHERE id = ?"


class RuleStore:
    """The rules, a handful at most, read whole."""

    def __init__(self, database: Database, library: LibraryStore) -> None:
        self._db = database
        self._library = library

    async def all(self) -> list[Rule]:
        return [_rule(row) for row in await self._db.fetch_all(_ALL)]

    async def get(self, rule_id: str) -> Rule | None:
        row = await self._db.fetch_one(_ONE, (rule_id,))
        return None if row is None else _rule(row)

    async def spot(self, folder_id: str) -> Spot | None:
        folder = await self._library.get_folder(folder_id)
        return None if folder is None else Spot(folder.root_id, folder.rel_path)

    async def folder_at(self, path: str) -> str:
        """The folder row for a folder on the disk inside a library folder."""
        spot = await self.spot_at(path)
        if spot is None:
            raise RuleRefused(NOT_IN_THE_LIBRARY)
        if spot.rel_path:
            return (await self._library.upsert_folder(spot.root_id, spot.rel_path)).id
        top = await self._library.root_folder(spot.root_id)
        if top is None:  # pragma: no cover - a library folder is made with its own row
            raise RuleRefused(NOT_IN_THE_LIBRARY)
        return top.id

    async def spot_at(self, path: str) -> Spot | None:
        """Where a folder on the disk is in the library, None outside it, writing nothing; library
        folders never overlap, so at most one holds it."""
        candidate = Path(path)
        silent = False
        if await self._is_a_folder(candidate):
            for root in await self._library.roots():
                base = Path(root.abs_path)
                try:
                    inside = await ask(base, partial(confine, base, candidate))
                    resolved = await ask(base, partial(real_path, base))
                except PathEscape:
                    continue
                except StoppedAnswering:
                    silent = True  # another library folder may still hold it
                    continue
                rel_path = inside.relative_to(resolved).as_posix()
                return Spot(root.id, "" if rel_path == "." else rel_path)
        if silent:
            raise RuleRefused(NOT_ANSWERING)
        return None

    async def _is_a_folder(self, candidate: Path) -> bool:
        try:
            return await ask(candidate, partial(os.path.isdir, system_path(candidate)))
        except StoppedAnswering as stopped:
            raise RuleRefused(NOT_ANSWERING) from stopped

    async def placed(self, rule: Rule) -> Placed | None:
        """The rule with its two folders, or None while either has left the library."""
        source = await self.spot(rule.folder_id)
        target = await self.spot(rule.target_folder_id)
        if source is None or target is None:
            return None
        return Placed(rule, source, target)

    async def every_placed(self) -> list[Placed]:
        return [one for rule in await self.all() if (one := await self.placed(rule)) is not None]

    async def put(
        self,
        folder_id: str,
        target_folder_id: str,
        timing: Timing,
        *,
        now: int,
        checked: bool = True,
    ) -> Rule:
        """Give a folder its rule, or change the one it has, refused where files would move twice."""
        source = await self.spot(folder_id)
        target = await self.spot(target_folder_id)
        if source is None or target is None:
            raise RuleRefused(NO_FOLDER)
        if source.holds(target.root_id, target.rel_path):
            raise RuleRefused(INSIDE_ITSELF)
        for other in await self.every_placed():
            if other.rule.folder_id == folder_id:
                continue
            if other.source.holds(target.root_id, target.rel_path):
                raise RuleRefused(INSIDE_A_RULE)
            if source.holds(other.target.root_id, other.target.rel_path):
                raise RuleRefused(HOLDS_A_TARGET)
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _PUT,
                    (new_id(), folder_id, target_folder_id, timing.value, checked, now, now),
                )
            )
        return _rule(rows[0])

    async def reaching(self, folder_id: str, *, now: int) -> tuple[str, tuple[object, ...]] | None:
        """For a folder about to become a library folder of its own: the rule from above that
        moves its files today, as a statement giving the folder that rule, its target the folder
        they land in now, or None. Written in the change's own write."""
        spot = await self.spot(folder_id)
        every = await self.every_placed()
        if spot is None or any(one.rule.folder_id == folder_id for one in every):
            return None
        ruling = nearest(every, spot.root_id, spot.rel_path)
        if ruling is None:
            return None
        landing = ruling.destination(spot.rel_path)
        target = await self._library.upsert_folder(ruling.target.root_id, landing)
        rule = ruling.rule
        return _GIVE, (new_id(), folder_id, target.id, rule.timing.value, rule.checked, now, now)

    async def remove(self, rule_id: str) -> bool:
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            return bool(list(await connection.execute_fetchall(_REMOVE, (rule_id,))))

    async def say(
        self, rule_id: str, said: str | None, *, waits: int = 0, wait_until: int = 0, now: int
    ) -> None:
        """What the rule's last run came to: waiting until a time, or done with a sentence."""
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            await connection.execute(_SAY, (said, waits, wait_until, now, rule_id))


def nearest(rules: list[Placed], root_id: str, rel_path: str) -> Placed | None:
    """The rule that moves the file at this path: the one on the deepest folder holding it."""
    holding = [one for one in rules if one.source.holds(root_id, rel_path)]
    return max(holding, key=lambda one: len(one.source.rel_path), default=None)
