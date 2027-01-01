# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections import OrderedDict
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from sift.kernel.access import Viewer
from sift.kernel.changes import About, mark_of
from sift.kernel.db import Connection
from sift.kernel.log import timing_hook
from sift.kernel.vocabulary import LEDGER_QUEUE, Subject

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.access.history_runs import PersonRuns
    from sift.kernel.access.sentences_pieces import Piece as LinePiece
    from sift.kernel.ledger import Object as LedgerObject


class Band(StrEnum):
    DECISION = "decision"

    CLEANUP = "cleanup"

    LOG = "log"

    RECORD = "record"


@dataclass(frozen=True, slots=True)
class Preview:
    kind: str
    id: str
    href: str | None = None


@dataclass(frozen=True, slots=True)
class Aside:
    said: str
    link: str
    href: str


ASSET = "asset"
FACE = "face"


RESERVED_NAMES = frozenset({"decisions", LEDGER_QUEUE})


@dataclass(frozen=True, slots=True)
class Summary:
    name: str
    title: str
    decision: str
    icon: str
    count: int
    verb: str
    verb_one: str
    band: Band = Band.DECISION
    group: str | None = None
    group_title: str | None = None
    purpose: str | None = None
    advice: str | None = None
    aside: Aside | None = None
    preview: tuple[Preview, ...] = ()
    opens: str | None = None

    @property
    def pending(self) -> bool:
        return self.band is not Band.RECORD


@dataclass(frozen=True, slots=True)
class Receipt:
    id: str
    queue: str
    title: str
    detail: str
    decided_at: int
    reversible: bool = True
    preview: tuple[Preview, ...] = ()


class Recorder(Protocol):
    async def record_on(
        self,
        connection: Connection,
        *,
        queue: str,
        user_id: str | None,
        title: str,
        detail: str,
        payload: str,
        subjects: Sequence[Subject] = (),
        verb: str = "decided",
        object: LedgerObject | None = None,
        via: str | None = None,
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class Reversal:
    put_back: int
    of: int
    said: str | None = None
    along: tuple[str, ...] = ()
    pieces: tuple[LinePiece, ...] = ()


class Reverser(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def reversible(self) -> bool: ...

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]: ...

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal: ...


def payload_held(payload: str) -> dict[str, Any]:
    try:
        held: Any = json.loads(payload)
    except (TypeError, ValueError):
        return {}
    return held if isinstance(held, dict) else {}


@dataclass(frozen=True, slots=True)
class Recorded:
    id: str
    queue: str
    payload: str
    title: str
    detail: str
    decided_at: int
    user_id: str | None = None
    verb: str | None = None
    actor_kind: str | None = None
    actor_id: str | None = None
    object_kind: str | None = None
    object_id: str | None = None
    object_name: str | None = None
    count: int | None = None
    subjects: tuple[Subject, ...] = ()
    run: int = 1
    page: tuple[str, str] | None = None

    def held(self) -> dict[str, Any]:
        return payload_held(self.payload)


@dataclass(frozen=True, slots=True)
class Named:
    kind: str
    id: str
    recorded: str | None = None
    as_recorded: bool = False
    name_then: bool = False
    kind_said: bool = False
    on_site: str | None = None


@dataclass(frozen=True, slots=True)
class Doer:
    pass


DOER: Final = Doer()

Piece = str | Named | Doer


@dataclass(frozen=True, slots=True)
class Worded:
    said: tuple[Piece, ...]
    more: tuple[Piece, ...] = ()
    listed: tuple[str, tuple[str, ...]] | None = None


@runtime_checkable
class Words(Protocol):
    def worded(self, recorded: Recorded) -> Worded | None: ...


TAKEN_BACK: Final = "Undone."


@runtime_checkable
class TakenBack(Protocol):
    @property
    def taken_back(self) -> str: ...


@runtime_checkable
class SomeFinal(Protocol):
    def is_final(self, payload: str) -> bool: ...


@runtime_checkable
class Grouped(Protocol):
    @property
    def group(self) -> str | None: ...


MOVED_BY: Final = frozenset({About.LIBRARY, About.ARRIVALS, About.SETTINGS, About.MINE})

KEPT_SUMMARIES: Final = 512

AT_ONCE_WAIT: Final = 0.25

SURVEY_TASK: Final = "workbench.survey"

UNMARKED: Final = ""


@runtime_checkable
class Moves(Protocol):
    @property
    def moved_by(self) -> frozenset[About] | None: ...


@runtime_checkable
class Stills(Protocol):
    @property
    def draws_stills(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class Card:
    name: str
    title: str


class Queue(Reverser, Protocol):
    @property
    def title(self) -> str: ...

    @property
    def band(self) -> Band: ...

    @property
    def group(self) -> str | None: ...

    @property
    def group_title(self) -> str | None: ...

    @property
    def purpose(self) -> str | None: ...

    async def available(self) -> bool: ...

    async def survey(self, viewer: Viewer) -> Summary: ...


@dataclass(frozen=True, slots=True)
class Held:
    queue: Queue
    summary: Summary | None
    settled: bool


@dataclass
class Workbench:
    queues: list[Queue] = field(default_factory=list)

    reversers: list[Reverser] = field(default_factory=list)

    person_runs: PersonRuns | None = None

    _kept: OrderedDict[tuple[str, Viewer], tuple[str, Summary]] = field(
        default_factory=OrderedDict, init=False, repr=False
    )
    _asking: dict[str, tuple[Viewer, str, asyncio.Future[Summary]]] = field(
        default_factory=dict, init=False, repr=False
    )
    _behind: dict[tuple[str, Viewer, str], asyncio.Future[Summary]] = field(
        default_factory=dict, init=False, repr=False
    )

    def register(self, queue: Queue) -> None:
        if any(existing.name == queue.name for existing in self.queues):
            raise ValueError(f"a queue named {queue.name!r} is already registered")
        if queue.name in RESERVED_NAMES:
            raise ValueError(
                f"{queue.name!r} is reserved: a screen already lives at /organize/{queue.name}"
            )
        self.queues.append(queue)
        self.register_reverser(queue)

    def register_reverser(self, reverser: Reverser) -> None:
        if any(existing.name == reverser.name for existing in self.reversers):
            raise ValueError(f"{reverser.name!r} already knows how to take its decisions back")
        self.reversers.append(reverser)

    def reverser(self, name: str) -> Reverser | None:
        return next((one for one in self.reversers if one.name == name), None)

    def is_final(self, name: str, payload: str) -> bool:
        found = self.reverser(name)
        if found is None:
            return False
        return not found.reversible or (isinstance(found, SomeFinal) and found.is_final(payload))

    def recorded_under(self, group: str | None) -> list[str]:
        if group is None:
            return []
        return [
            one.name for one in self.reversers if isinstance(one, Grouped) and one.group == group
        ]

    def card_of(self, name: str) -> Card | None:
        found: object = self.reverser(name)
        group = found.group if isinstance(found, Grouped) else None
        if group is None:
            queue = next((one for one in self.queues if one.name == name), None)
            return None if queue is None else Card(queue.name, queue.title)
        members = [one for one in self.queues if one.group == group]
        lead = next((one for one in members if one.band is not Band.RECORD), None)
        if lead is None:
            return None
        title = lead.group_title if len(self.recorded_under(group)) > 1 else None
        return Card(lead.name, title or lead.title)

    async def available(self, only: Collection[str] | None = None) -> list[Queue]:
        asked = [one for one in self.queues if only is None or one.name in only]
        behind = await asyncio.gather(*(one.available() for one in asked))
        return [one for one, has in zip(asked, behind, strict=True) if has]

    async def board(self, viewer: Viewer, only: Collection[str] | None = None) -> list[Summary]:
        return list(
            await asyncio.gather(
                *(self._summary(one, viewer) for one in await self.available(only))
            )
        )

    async def at_once(
        self, viewer: Viewer, only: Collection[str] | None = None, *, wait: float = AT_ONCE_WAIT
    ) -> list[Held]:
        queues = await self.available(only)
        asked = [self._asked(one, viewer) for one in queues]
        running = [one for one in asked if isinstance(one, asyncio.Future)]
        if running:
            await asyncio.wait(running, timeout=wait)
        out: list[Held] = []
        for queue, got in zip(queues, asked, strict=True):
            if isinstance(got, Summary):
                out.append(Held(queue, got, settled=True))
            elif got.done() and not got.cancelled() and got.exception() is None:
                out.append(Held(queue, got.result(), settled=True))
            else:
                last = self._kept.get((queue.name, viewer))
                out.append(Held(queue, None if last is None else last[1], settled=False))
        return out

    async def kept(self, viewer: Viewer) -> list[Summary] | None:
        last = [self._kept.get((one.name, viewer)) for one in await self.available()]
        return [one[1] for one in last if one is not None] if all(last) else None

    async def _summary(self, queue: Queue, viewer: Viewer) -> Summary:
        asked = self._asked(queue, viewer)
        return asked if isinstance(asked, Summary) else await asyncio.shield(asked)

    def _asked(self, queue: Queue, viewer: Viewer) -> Summary | asyncio.Future[Summary]:
        moved_by = queue.moved_by if isinstance(queue, Moves) else MOVED_BY
        pictures = isinstance(queue, Stills) and queue.draws_stills
        found = None if moved_by is None else mark_of(moved_by, pictures=pictures)
        key = (queue.name, viewer)
        mark = UNMARKED if found is None else found
        held = self._kept.get(key)
        if held is not None and held[0] == mark != UNMARKED:
            self._kept.move_to_end(key)
            return held[1]
        running = self._asking.get(queue.name)
        if running is None:
            begun = asyncio.create_task(self._surveyed(queue, viewer), name=SURVEY_TASK)
            self._asking[queue.name] = (viewer, mark, begun)
            begun.add_done_callback(lambda done: self._landed(key, mark, done))
            return begun
        who, at, asking = running
        if who == viewer and at == mark != UNMARKED:
            return asking
        behind = (queue.name, viewer, mark)
        waiting = self._behind.get(behind)
        if waiting is None or waiting.done():
            waiting = asyncio.create_task(
                self._after(asking, queue, viewer, behind), name=SURVEY_TASK
            )
            self._behind[behind] = waiting
        return waiting

    async def _after(
        self,
        running: asyncio.Future[Summary],
        queue: Queue,
        viewer: Viewer,
        behind: tuple[str, Viewer, str],
    ) -> Summary:
        await asyncio.wait([running])
        self._behind.pop(behind, None)
        return await self._summary(queue, viewer)

    def _landed(self, key: tuple[str, Viewer], mark: str, done: asyncio.Future[Summary]) -> None:
        running = self._asking.get(key[0])
        if running is not None and running[2] is done:
            del self._asking[key[0]]
        if done.cancelled() or done.exception() is not None:
            return
        self._kept[key] = (mark, done.result())
        self._kept.move_to_end(key)
        while len(self._kept) > KEPT_SUMMARIES:
            self._kept.popitem(last=False)

    @staticmethod
    async def _surveyed(queue: Queue, viewer: Viewer) -> Summary:
        with timing_hook("workbench.survey", queue=queue.name, level="debug", slow_ms=250.0):
            surveyed = await queue.survey(viewer)
        return replace(
            surveyed,
            title=queue.title,
            band=queue.band,
            group=queue.group,
            group_title=queue.group_title,
            purpose=queue.purpose,
        )
