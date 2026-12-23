# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files a run's History line keeps: by name those it gave up on and why, and the one it was
about where it was about one; by id the newest it finished, and which of them were new.

They are written into the run's own `ran` event as it ends, so "6 failed" opens to the six for as
long as the line is there; the jobs themselves are cleared away long before.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from sift.kernel.db import Connection, in_clause
from sift.kernel.ledger import NAME_NOW

#: The most files, and the most reasons without a file, one line keeps by name.
FAILED_KEPT = 100

#: The most finished files one line keeps by id, new ones and the rest together.
DONE_KEPT = 100


#: Whose Hidden each file is in. A line keeps it beside the name, since a file deleted later has
#: no row left to ask.
_HIDDEN_FOR = "SELECT asset_id, user_id FROM viewer_assets WHERE concealed = 1 AND asset_id IN (?*)"


async def _named(connection: Connection, ids: list[str]) -> dict[str, str | None]:
    """What each of these files is called now, by id; one that has gone is not in it."""
    if not ids:
        return {}
    asked, values = in_clause(NAME_NOW["asset"], ids)
    return {
        str(row["id"]): None if row["name"] is None else str(row["name"])
        for row in await connection.execute_fetchall(asked, values)
    }


async def _hidden_for(connection: Connection, ids: list[str]) -> dict[str, list[str]]:
    """The users each of these files is hidden for as the run ends, by the file's id."""
    if not ids:
        return {}
    asked, values = in_clause(_HIDDEN_FOR, ids)
    found: dict[str, list[str]] = {}
    for row in await connection.execute_fetchall(asked, values):
        found.setdefault(str(row["asset_id"]), []).append(str(row["user_id"]))
    return found


async def files_as_kept(connection: Connection, ids: list[str]) -> list[list[object]]:
    """These files as a line keeps each: its id, its name now and whose Hidden it is in."""
    names = await _named(connection, ids)
    hidden = await _hidden_for(connection, ids)
    return [[one, names.get(one), hidden.get(one, [])] for one in ids]


@dataclass
class OnlyFile:
    """The one file all of a run's finished work was about, and nothing once any was not."""

    asset_id: str | None = None
    several: bool = False

    def add(self, asset_id: str | None, units: int) -> None:
        """A job finished `units` files; one that names no file may have been about any."""
        if units < 1:
            return
        self.several |= asset_id is None or units > 1 or self.asset_id not in (None, asset_id)
        self.asset_id = asset_id

    async def kept(self, connection: Connection) -> dict[str, object]:
        """What the line keeps: the file's id, its name as the run ended and whose Hidden it
        was in."""
        if self.asset_id is None or self.several:
            return {}
        names = await _named(connection, [self.asset_id])
        hidden = await _hidden_for(connection, [self.asset_id])
        return {"only": [self.asset_id, names.get(self.asset_id), hidden.get(self.asset_id, [])]}


def _newest(kept: dict[str, None], asset_id: str) -> bool:
    """Put a file last, and whether an older one was let go for it."""
    kept.pop(asset_id, None)
    kept[asset_id] = None
    if len(kept) <= DONE_KEPT:
        return False
    del kept[next(iter(kept))]
    return True


@dataclass
class FilesDone:
    """The newest files a run finished, the newest last, those new to the library apart. Ids alone:
    who may be told of a file, and its name, are asked when the line is read."""

    new: dict[str, None] = field(default_factory=dict)
    files: dict[str, None] = field(default_factory=dict)
    more_new: bool = False
    more_files: bool = False

    def add(self, asset_id: str | None, units: int, *, new: bool) -> None:
        """A job finished `units` files, as `OnlyFile.add` hears it."""
        if units < 1:
            return
        if asset_id is None or units > 1:
            self.more_files = True
        elif new or asset_id in self.new:
            self.files.pop(asset_id, None)
            self.more_new |= _newest(self.new, asset_id)
        else:
            self.more_files |= _newest(self.files, asset_id)

    def kept(self) -> dict[str, object]:
        """What the line keeps: the new files first, then the others while there is room."""
        if not self.new and not self.files:
            return {}
        others = [*reversed(self.files)][: DONE_KEPT - len(self.new)]
        cut = len(others) < len(self.files)
        return {
            "each": {
                "new": {"ids": [*reversed(self.new)], "more": self.more_new},
                "files": {"ids": others, "more": self.more_files or cut},
            }
        }


@dataclass
class RunFailures:
    """What a run's jobs gave up on, as it goes. A try that is tried again is not one."""

    #: Each file by id, with why, the newest last.
    files: dict[str, str] = field(default_factory=dict)
    #: Why the jobs that were about no one file ended, with how many of each.
    others: Counter[str] = field(default_factory=Counter)

    def add(self, asset_id: str | None, why: str) -> None:
        if asset_id is None:
            self.others[why] += 1
            return
        self.files.pop(asset_id, None)
        self.files[asset_id] = why

    async def kept(self, connection: Connection) -> dict[str, object]:
        """What the line keeps: how many in all, the newest files by name under each reason, and
        the reasons no file was behind."""
        newest = list(self.files.items())[: -FAILED_KEPT - 1 : -1]
        ids = [one for one, _why in newest]
        names = await _named(connection, ids)
        hidden = await _hidden_for(connection, ids)
        of_each = Counter(self.files.values())
        listed: dict[str, list[list[object]]] = {}
        for asset_id, why in newest:
            listed.setdefault(why, []).append(
                [asset_id, names.get(asset_id), hidden.get(asset_id, [])]
            )
        return {
            "total": len(self.files) + self.others.total(),
            "files": [
                {"why": why, "n": of_each[why], "files": files} for why, files in listed.items()
            ],
            "others": [{"why": why, "n": n} for why, n in self.others.most_common(FAILED_KEPT)],
        }
