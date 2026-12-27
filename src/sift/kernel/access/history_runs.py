# SPDX-License-Identifier: AGPL-3.0-or-later
"""One run's recognitions of one person, as one line on the person's History."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from sift.kernel.access import sentences as say
from sift.kernel.access.history_events import PRESS_FILES_PAGE
from sift.kernel.access.history_faces import face_sures
from sift.kernel.access.history_line import Actor, Detail, Event, Link, Undo
from sift.kernel.access.history_receipts import files_of_decisions
from sift.kernel.access.sentences import SIFT, Piece
from sift.kernel.access.sentences_things import files_listed
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row

if TYPE_CHECKING:  # pragma: no cover (the registry type, for the annotation only)
    from sift.kernel.workbench import Workbench

#: The door a run's Undo goes through: every match of the person the run made, each by its own.
UNDO_RUN: Final = "recognized_run"


@dataclass(frozen=True, slots=True)
class Run:
    """The matches one run made of one person, newest first, all standing or all taken back."""

    rows: tuple[Row, ...]

    @property
    def newest(self) -> str:
        return str(self.rows[0]["id"])

    @property
    def ids(self) -> list[str]:
        return [str(row["id"]) for row in self.rows]

    @property
    def files(self) -> list[str]:
        return list(dict.fromkeys(str(row["asset_id"]) for row in self.rows))


class PersonRuns(Protocol):
    """Where the runs are read: the record's own slice, handed over on the board."""

    async def of_person(self, database: Database, viewer: Viewer, person_id: str) -> list[Run]:
        """The runs that matched this person on more than one file."""
        ...

    async def of_event(self, database: Database, viewer: Viewer, event_id: str) -> list[str]:
        """The standing matches a folded line stands for, by one of them, newest first."""
        ...


async def run_names(database: Database, runs: Sequence[Run]) -> dict[str, list[str]]:
    """Every file's name each folded line stands for, by the line's receipt: what a search of the
    person's History looks through beyond the files a line lists. One read for the page."""
    if not runs:
        return {}
    named = await files_of_decisions(database, [row for run in runs for row in run.rows])
    return {
        run.newest: [
            file.name if isinstance(file, Link) else str(file)
            for file in (named.get(str(row["id"])) for row in run.rows)
            if file is not None
        ]
        for run in runs
    }


async def run_files(
    database: Database, runs: Sequence[Run], event_id: str, *, offset: int
) -> tuple[list[Link], int]:
    """A page of the files a folded line counts, and how many it counts; nothing for an act that
    is no run's among these."""
    found = [one for one in runs if event_id in one.ids]
    if not found:
        return [], 0
    (run,) = found
    return await _listed(database, run, offset=offset), len(run.files)


async def _listed(database: Database, run: Run, *, offset: int = 0) -> list[Link]:
    """One page of a run's files, newest first, a file that has gone by the name it had."""
    wanted = run.files[offset : offset + PRESS_FILES_PAGE]
    first = {str(row["asset_id"]): row for row in reversed(run.rows)}
    named = await files_of_decisions(database, [first[one] for one in wanted])
    links: list[Link] = []
    for asset_id in wanted:
        file = named.get(str(first[asset_id]["id"]))
        if isinstance(file, Link):
            links.append(file)
        else:
            links.append(
                Link(kind="asset", id=asset_id, name=file or say.A_GONE["asset"], gone=True)
            )
    return links


def _offered(run: Run, viewer: Viewer, final: frozenset[str], bench: Workbench | None) -> bool:
    """Whether every match of the run can still be taken back by this viewer."""
    if not viewer.is_admin:
        return False
    for row in run.rows:
        queue = str(row["queue"])
        if row["reversed_at"] is not None or queue in final:
            return False
        if bench is not None and bench.is_final(queue, str(row["payload"] or "")):
            return False
    return True


async def run_lines(
    database: Database,
    viewer: Viewer,
    runs: Sequence[Run],
    own: Piece,
    *,
    final: frozenset[str],
    bench: Workbench | None,
) -> list[Event]:
    """Each run as its one line, and the line that says it was taken back where it was."""
    person_id = own.id or ""
    sures = await face_sures(database, [(file, person_id) for run in runs for file in run.files])
    events: list[Event] = []
    for run in runs:
        files = run.files
        links = tuple(await _listed(database, run))
        line = say.recognized_in_files(
            own,
            Piece(say.files(len(files))),
            [sure for file in files for sure in sures.get((file, person_id), ())],
        )
        taken_back = run.rows[0]["reversed_at"] is not None
        events.append(
            Event(
                at=int(run.rows[0]["decided_at"]),
                since=int(run.rows[-1]["decided_at"]),
                actor=Actor.SIFT,
                actor_name=SIFT,
                kind="decided",
                pieces=line,
                undo=Undo(kind=UNDO_RUN, id=run.newest)
                if _offered(run, viewer, final, bench)
                else None,
                reversed=taken_back,
                receipt=run.newest,
                detail=(
                    Detail(kind="asset", words=files_listed(len(links), len(files)), links=links),
                ),
                via="faces",
                press=(run.newest, len(files)),
            )
        )
        if taken_back:
            events.append(
                Event(
                    at=max(int(row["reversed_at"]) for row in run.rows),
                    actor=Actor.SOMEBODY,
                    actor_name=None,
                    kind="undone",
                    pieces=say.undone(line),
                )
            )
    return events
