# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from enum import StrEnum
from typing import Protocol, runtime_checkable

from sift.kernel.ledger import Actor
from sift.kernel.records import Kind, Subject, field, fields_of


class Strategy(StrEnum):
    IGNORE = "ignore"
    MERGE = "merge"
    OVERWRITE = "overwrite"


DEFAULT_STRATEGY = Strategy.MERGE

LIST_KINDS = frozenset({Kind.NAMES, Kind.LINKS, Kind.TAGS, Kind.ACCOUNTS})


class Outcome(StrEnum):
    WRITE = "write"
    KEEP = "keep"
    CONFLICT = "conflict"


@dataclass(frozen=True, slots=True)
class Decision:
    key: str
    outcome: Outcome
    mine: object = None
    theirs: object = None
    value: object = None


@dataclass(frozen=True, slots=True)
class Plan:
    subject: Subject
    local_id: str
    source_id: str
    decisions: tuple[Decision, ...] = ()

    @property
    def writes(self) -> dict[str, object]:
        return {one.key: one.value for one in self.decisions if one.outcome is Outcome.WRITE}

    @property
    def conflicts(self) -> tuple[Decision, ...]:
        return tuple(one for one in self.decisions if one.outcome is Outcome.CONFLICT)


def _empty(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple)):
        return len(value) == 0
    return False


def _as_list(value: object) -> list[object]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [one for one in value if not _empty(one)]
    return [value]


def _key_of(one: object) -> object:
    if isinstance(one, str):
        return one.strip().casefold()
    if isinstance(one, Mapping):
        return tuple(sorted((str(k), str(v)) for k, v in one.items()))
    return one


def _same(mine: object, theirs: object) -> bool:
    if isinstance(mine, str) and isinstance(theirs, str):
        return mine.strip().casefold() == theirs.strip().casefold()
    return bool(mine == theirs)


def keep_both(mine: object, theirs: object) -> list[object]:
    held = _as_list(mine)
    seen = {_key_of(one) for one in held}
    out = list(held)
    for one in _as_list(theirs):
        if _key_of(one) not in seen:
            seen.add(_key_of(one))
            out.append(one)
    return out


def decide(
    *,
    key: str,
    mine: object,
    theirs: object,
    strategy: Strategy,
    is_list: bool,
) -> Decision:
    if strategy is Strategy.IGNORE or _empty(theirs):
        return Decision(key=key, outcome=Outcome.KEEP, mine=mine, theirs=theirs)

    if is_list:
        merged = keep_both(mine, theirs) if strategy is Strategy.MERGE else _as_list(theirs)
        if [_key_of(one) for one in merged] == [_key_of(one) for one in _as_list(mine)]:
            return Decision(key=key, outcome=Outcome.KEEP, mine=mine, theirs=theirs)
        return Decision(key=key, outcome=Outcome.WRITE, mine=mine, theirs=theirs, value=merged)

    if _empty(mine):
        return Decision(key=key, outcome=Outcome.WRITE, mine=mine, theirs=theirs, value=theirs)
    if _same(mine, theirs):
        return Decision(key=key, outcome=Outcome.KEEP, mine=mine, theirs=theirs)
    if strategy is Strategy.OVERWRITE:
        return Decision(key=key, outcome=Outcome.WRITE, mine=mine, theirs=theirs, value=theirs)
    return Decision(key=key, outcome=Outcome.CONFLICT, mine=mine, theirs=theirs)


def plan(
    *,
    subject: Subject,
    local_id: str,
    source_id: str,
    mine: Mapping[str, object],
    theirs: Mapping[str, object],
    strategies: Mapping[str, Strategy],
) -> Plan:
    decisions: list[Decision] = []
    for declared in fields_of(subject):
        if not declared.imported:
            continue
        decisions.append(
            decide(
                key=declared.key,
                mine=mine.get(declared.key),
                theirs=theirs.get(declared.key),
                strategy=strategies.get(declared.key, DEFAULT_STRATEGY),
                is_list=declared.kind in LIST_KINDS,
            )
        )
    return Plan(subject=subject, local_id=local_id, source_id=source_id, decisions=tuple(decisions))


@dataclass(frozen=True)
class Missing:
    name: str
    kind: str


Creating = bool | frozenset[tuple[str, str]]


def may_create(creating: Creating, kind: str, name: str) -> bool:
    if isinstance(creating, bool):
        return creating
    return (kind, name) in creating


class Naming(Protocol):
    async def person_named(self, name: str, *, creating: bool) -> str | None: ...

    async def site_named(
        self, name: str, *, creating: bool, address: str | None = None
    ) -> str | None: ...

    async def tag_named(self, name: str, *, creating: bool) -> str | None: ...

    async def mark_pmv_creator(self, person_id: str) -> None: ...

    async def mark_created_by_box(self, kind: str, local_id: str, source_id: str) -> None: ...


class Filing(Protocol):
    async def people_on(self, asset_id: str) -> tuple[str, ...]: ...

    async def tags_on(self, asset_id: str) -> tuple[str, ...]: ...

    async def site_of(self, asset_id: str) -> str | None: ...

    async def attribute(
        self, asset_id: str, person_id: str, *, source: str, box_id: str | None = None
    ) -> None: ...

    async def attach_tag(
        self, asset_id: str, tag_id: str, *, source: str, box_id: str | None = None
    ) -> None: ...

    async def file_under_site(
        self, asset_id: str, site: str, *, source: str, box_id: str | None = None
    ) -> None: ...

    async def accounts_on(self, asset_id: str) -> tuple[Mapping[str, str], ...]: ...

    async def file_under_username(
        self,
        asset_id: str,
        *,
        site: str,
        handle: str,
        url: str | None,
        source: str,
        person_id: str | None = None,
        box_id: str | None = None,
    ) -> bool: ...


class Writer(Protocol):
    @property
    def subject(self) -> Subject: ...

    async def current(self, local_id: str) -> Mapping[str, object]: ...

    async def missing(self, values: Mapping[str, object]) -> tuple[Missing, ...]: ...

    async def write(
        self, local_id: str, values: Mapping[str, object], *, creating: Creating, actor: Actor
    ) -> Mapping[str, int]: ...


@runtime_checkable
class ReadsMany(Protocol):
    async def current_many(
        self, local_ids: Sequence[str]
    ) -> Mapping[str, Mapping[str, object]]: ...


@dataclass
class Enricher:
    writers: dict[Subject, Writer] = dataclass_field(default_factory=dict)

    def register(self, writer: Writer) -> None:
        if writer.subject in self.writers:
            raise ValueError(f"a writer for {writer.subject.value} is already registered")
        self.writers[writer.subject] = writer

    def can_write(self, subject: Subject) -> bool:
        return subject in self.writers

    async def plan_for(
        self,
        *,
        subject: Subject,
        local_id: str,
        source_id: str,
        offered: Mapping[str, object],
        strategies: Mapping[str, Strategy],
    ) -> Plan | None:
        writer = self.writers.get(subject)
        if writer is None:
            return None
        return plan(
            subject=subject,
            local_id=local_id,
            source_id=source_id,
            mine=await writer.current(local_id),
            theirs=offered,
            strategies=strategies,
        )

    async def currents(
        self, subject: Subject, local_ids: Sequence[str]
    ) -> Mapping[str, Mapping[str, object]]:
        writer = self.writers.get(subject)
        if writer is None or not local_ids:
            return {}
        held: dict[str, Mapping[str, object]] = {}
        if isinstance(writer, ReadsMany):
            held.update(await writer.current_many(local_ids))
        for one in local_ids:
            if one not in held:
                held[one] = await writer.current(one)
        return held

    def plan_against(
        self,
        *,
        subject: Subject,
        local_id: str,
        source_id: str,
        mine: Mapping[str, object],
        offered: Mapping[str, object],
        strategies: Mapping[str, Strategy],
    ) -> Plan | None:
        if subject not in self.writers:
            return None
        return plan(
            subject=subject,
            local_id=local_id,
            source_id=source_id,
            mine=mine,
            theirs=offered,
            strategies=strategies,
        )

    async def missing_for(self, decided: Plan) -> tuple[Missing, ...]:
        writer = self.writers.get(decided.subject)
        if writer is None:
            return ()
        return await writer.missing(decided.writes)

    async def apply(
        self,
        decided: Plan,
        *,
        only: Sequence[str] | None = None,
        creating: Creating = False,
        actor: Actor | None = None,
    ) -> Mapping[str, int]:
        writer = self.writers.get(decided.subject)
        if writer is None:
            return {}
        values = decided.writes
        if only is not None:
            wanted = set(only)
            values = {key: value for key, value in values.items() if key in wanted}
        if not values:
            return {}
        return await writer.write(
            decided.local_id,
            values,
            creating=creating,
            actor=actor or Actor.box(decided.source_id),
        )

    async def write_one(
        self, subject: Subject, local_id: str, key: str, value: object, *, actor: Actor
    ) -> bool:
        writer = self.writers.get(subject)
        if writer is None:
            return False
        return key in await writer.write(local_id, {key: value}, creating=False, actor=actor)


def strategy_key(subject: Subject, key: str) -> str:
    return f"enrich.{subject.value}.{key}"


def enrichable(subject: Subject) -> tuple[str, ...]:
    return tuple(one.key for one in fields_of(subject) if one.imported)


def declared_field_kind(subject: Subject, key: str) -> Kind | None:
    found = field(subject, key)
    return found.kind if found is not None else None
