# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files a run's History line keeps: by name those it gave up on and why, and the one it was
about where it was about one; by id the newest it finished, which of them were new, and how many
of all it finished each admin is not shown while Hidden is locked.

They are written into the run's own `ran` event as it ends, so "6 failed" opens to the six for as
long as the line is there; the jobs themselves are cleared away long before.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from typing import Any

from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.db import Connection, Row, in_clause
from sift.kernel.ledger import NAME_NOW
from sift.kernel.sql_splice import splice

#: The most files, and the most reasons without a file, one line keeps by name.
FAILED_KEPT = 100

#: The most finished files one line keeps by id, new ones and the rest together.
DONE_KEPT = 100

#: How many files one statement asks about.
ASKED_TOGETHER = 5_000

#: A read on the pool's readers, never on the writer.
Read = Callable[[str, Any], Awaitable[Sequence[Row]]]

#: How often a run finished one file, and how many of those times it was new to the library.
Units = tuple[int, int]

#: Whose lines these are: a guest is refused the record.
_ADMINS = "SELECT id FROM users WHERE role = 'admin'"

#: Which of a list of files a User is not shown. One that is gone is among them: nothing says
#: whether it was in Hidden.
_NOT_SHOWN = splice(
    "SELECT link.asset_id FROM (SELECT value AS asset_id FROM json_each(:ids)) link"
    " WHERE NOT {{SEEN}}",
    SEEN=FILE_SEEN_BY_VIEWER,
)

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


async def _not_shown(read: Read, files: Collection[str]) -> dict[str, set[str]]:
    """By admin, those of these files they are not shown while their Hidden is locked."""
    if not files:
        return {}
    ids = list(files)
    found: dict[str, set[str]] = {}
    for admin in await read(_ADMINS, ()):
        who = str(admin["id"])
        shut = seen_by(Viewer(id=who, role=Role.ADMIN))
        for at in range(0, len(ids), ASKED_TOGETHER):
            asked = {"ids": json.dumps(ids[at : at + ASKED_TOGETHER])}
            rows = await read(_NOT_SHOWN, asked | shut)
            found.setdefault(who, set()).update(str(row["asset_id"]) for row in rows)
    return {who: them for who, them in found.items() if them}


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


def _with(
    counts: Mapping[str, Units], found: Mapping[str, Set[str]], files: Iterable[tuple[str, Units]]
) -> dict[str, Units]:
    """These counts by admin, and with them the files each is not shown."""
    after = dict(counts)
    for one, (n, new) in files:
        for who, them in found.items():
            if one in them:
                before = after.get(who, (0, 0))
                after[who] = (before[0] + n, before[1] + new)
    return after


@dataclass
class FilesDone:
    """The newest files a run finished, the newest last, those new to the library apart. Ids alone:
    who may be told of a file, and its name, are asked when the line is read. Of the files let go,
    how many each admin was not shown, so the line's count can leave those out."""

    new: dict[str, Units] = field(default_factory=dict)
    files: dict[str, Units] = field(default_factory=dict)
    more_new: bool = False
    more_files: bool = False
    #: Files finished by work that did not name them.
    unnamed: int = 0
    #: Files let go and not asked about yet, and what the answers have come to.
    let_go: list[tuple[str, Units]] = field(default_factory=list)
    past: dict[str, Units] = field(default_factory=dict)
    #: What the line keeps of all that, once the run has ended.
    hidden: dict[str, object] | None = None

    def add(self, asset_id: str | None, units: int, *, new: bool) -> None:
        """A job finished `units` files, as `OnlyFile.add` hears it."""
        if units < 1:
            return
        if asset_id is None or units > 1:
            self.more_files = True
            self.unnamed += units
            return
        is_new = new or asset_id in self.new
        # In one of the two at most.
        before, other = self.new.pop(asset_id, (0, 0)), self.files.pop(asset_id, (0, 0))
        counted = (before[0] + other[0] + 1, before[1] + other[1] + new)
        if is_new:
            self.more_new |= self._newest(self.new, asset_id, counted)
        else:
            self.more_files |= self._newest(self.files, asset_id, counted)

    def _newest(self, kept: dict[str, Units], asset_id: str, counted: Units) -> bool:
        """Put a file last, and whether an older one was let go for it."""
        kept[asset_id] = counted
        if len(kept) <= DONE_KEPT:
            return False
        oldest = next(iter(kept))
        self.let_go.append((oldest, kept.pop(oldest)))
        return True

    def _others(self) -> tuple[list[str], list[str]]:
        """The files that were not new, the newest first: those there is room for, and the rest."""
        others, room = [*reversed(self.files)], DONE_KEPT - len(self.new)
        return others[:room], others[room:]

    async def ask(self, read: Read) -> None:
        """Count the files let go since the last time that each admin is not shown now."""
        asked = list(self.let_go)
        found = await _not_shown(read, {one for one, _counted in asked})
        self.past = _with(self.past, found, asked)
        # More may have been let go meanwhile.
        del self.let_go[: len(asked)]

    async def ended(self, read: Read) -> None:
        """What each admin is not shown of all it finished, as the run ends."""
        await self.ask(read)
        others, cut = self._others()
        kept = [*reversed(self.new), *others]
        found = await _not_shown(read, [*kept, *cut])
        past = _with(self.past, found, [(one, self.files[one]) for one in cut])
        counted = self.files | self.new
        self.hidden = {
            "unnamed": self.unnamed,
            # A second job about a file, or a try that was tried again.
            "again": {one: counted[one] for one in kept if counted[one] != (1, one in self.new)},
            "users": {
                who: [
                    *past.get(who, (0, 0)),
                    [at for at, one in enumerate(kept) if one in found.get(who, ())],
                ]
                for who in sorted({*past, *found})
            },
        }

    def kept(self) -> dict[str, object]:
        """What the line keeps: the new files first, then the others while there is room; and by
        admin the files and new files past them they were not shown, and which of the kept."""
        if not self.new and not self.files:
            return {}
        others, cut = self._others()
        return {
            "each": {
                "new": {"ids": [*reversed(self.new)], "more": self.more_new},
                "files": {"ids": others, "more": self.more_files or bool(cut)},
            },
            **({} if self.hidden is None else {"hidden": self.hidden}),
        }


@dataclass
class RunFailures:
    """What a run's jobs gave up on, as it goes. A try that is tried again is not one."""

    #: Each file by id, with why, the newest last.
    files: dict[str, str] = field(default_factory=dict)
    #: Why the jobs that were about no one file ended, with how many of each.
    others: Counter[str] = field(default_factory=Counter)
    #: By admin and reason, the files past those kept by name that they are not shown.
    past: dict[str, Counter[str]] | None = None

    def add(self, asset_id: str | None, why: str) -> None:
        if asset_id is None:
            self.others[why] += 1
            return
        self.files.pop(asset_id, None)
        self.files[asset_id] = why

    async def ended(self, read: Read) -> None:
        """What each admin is not shown of the failures kept by number alone."""
        older = list(self.files)[:-FAILED_KEPT]
        found = await _not_shown(read, older)
        self.past = {
            who: Counter(self.files[one] for one in older if one in them)
            for who, them in found.items()
        }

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
            **({"past": self.past} if self.past is not None and len(self.files) > len(ids) else {}),
        }
