# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from sift.kernel.db_base import Connection, DatabaseError, Initializer


@dataclass(frozen=True)
class SchemaComponent:
    name: str
    version: int
    initialize: Initializer
    depends_on: tuple[str, ...] = field(default=())
    baseline: int | None = None
    leads: bool = False


_REGISTRY: dict[str, SchemaComponent] = {}

STEPS_LAST_SHIPPED_IN = "0.1.199"


def too_old_to_bring_forward(on_disk: Mapping[str, int]) -> str | None:
    for name in sorted(on_disk):
        component = _REGISTRY.get(name)
        if component is None or component.baseline is None:
            continue
        if 0 < on_disk[name] < component.baseline:
            return (
                "This library is from a version of Sift that's too old to upgrade directly. Its "
                f"{name} data is version {on_disk[name]}, and this version of Sift needs "
                f"{component.baseline} or newer. Open it once in Sift {STEPS_LAST_SHIPPED_IN},"
                " then open it here. Nothing was changed."
            )
    return None


def register_schema_initializer(
    name: str,
    version: int,
    initialize: Initializer,
    *,
    depends_on: Sequence[str] = (),
    baseline: int | None = None,
    leads: bool = False,
) -> None:
    if name in _REGISTRY:
        raise ValueError(f"schema component {name!r} is registered twice")
    if version < 1:
        raise ValueError(f"schema version for {name!r} must be 1 or greater")
    if baseline is not None and not 1 <= baseline <= version:
        raise ValueError(f"the baseline for {name!r} must be between 1 and its version")
    if leads and any(one.leads for one in _REGISTRY.values()):
        raise ValueError(f"schema component {name!r} leads, and another already does")
    _REGISTRY[name] = SchemaComponent(name, version, initialize, tuple(depends_on), baseline, leads)


def add_schema_dependency(name: str, on: str) -> None:
    component = _REGISTRY.get(name)
    if component is None:
        raise ValueError(f"schema component {name!r} is not registered")
    if on not in component.depends_on:
        _REGISTRY[name] = replace(component, depends_on=(*component.depends_on, on))


def registered_components() -> dict[str, SchemaComponent]:
    return dict(_REGISTRY)


# quirk: SQLite drops a table's triggers with the table, so a rebuild of a table loses them

Invariant = Callable[[Connection], Awaitable[None]]

_INVARIANTS: dict[str, Invariant] = {}
_RUNS_AFTER: dict[str, tuple[str, ...]] = {}


_LAST_IDS: dict[str, str] = {}


def register_last_id(name: str, statement: str) -> None:
    _LAST_IDS[name] = statement


def register_schema_invariant(name: str, apply: Invariant, *, after: Sequence[str] = ()) -> None:
    if name in _INVARIANTS:
        raise ValueError(f"schema invariant {name!r} is registered twice")
    _INVARIANTS[name] = apply
    _RUNS_AFTER[name] = tuple(after)


def invariants_in_order() -> list[str]:
    ordered: list[str] = []

    def place(name: str, waiting: tuple[str, ...]) -> None:
        if name in ordered or name not in _INVARIANTS:
            return
        if name in waiting:
            raise ValueError(f"schema invariants wait on each other: {' -> '.join(waiting)}")
        for first in sorted(_RUNS_AFTER.get(name, ())):
            place(first, (*waiting, name))
        ordered.append(name)

    for name in sorted(_INVARIANTS):
        place(name, ())
    return ordered


def registered_invariants() -> dict[str, Invariant]:
    return dict(_INVARIANTS)


def _ordered_components() -> list[SchemaComponent]:
    ordered: list[SchemaComponent] = []
    done: set[str] = set()
    visiting: list[str] = []

    def visit(name: str) -> None:
        if name in done:
            return
        if name in visiting:
            cycle = " -> ".join([*visiting[visiting.index(name) :], name])
            raise DatabaseError(f"schema components depend on each other in a cycle: {cycle}")

        component = _REGISTRY.get(name)
        if component is None:
            required_by = visiting[-1] if visiting else "?"
            raise DatabaseError(
                f"schema component {required_by!r} depends on {name!r}, which is not registered"
            )

        visiting.append(name)
        for dependency in component.depends_on:
            visit(dependency)
        visiting.pop()

        done.add(name)
        ordered.append(component)

    for name in sorted(_REGISTRY, key=lambda one: (not _REGISTRY[one].leads, one)):
        visit(name)
    return ordered


ExtensionLoader = Callable[[Connection], Awaitable[None]]

_EXTENSIONS: dict[str, ExtensionLoader] = {}


def register_connection_extension(name: str, load: ExtensionLoader) -> None:
    if name in _EXTENSIONS:
        raise ValueError(f"connection extension {name!r} is registered twice")
    _EXTENSIONS[name] = load
