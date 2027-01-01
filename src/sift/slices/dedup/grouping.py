# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple

from sift.kernel.content.duplicates import Measure

DEFAULT_MAX_GROUP = 8

Rule = Literal["larger", "smaller", "higher_res", "newer", "older"]

_CHAIN: Mapping[Rule, tuple[Rule, ...]] = {
    "higher_res": ("higher_res", "larger", "newer"),
    "larger": ("larger", "higher_res", "newer"),
    "smaller": ("smaller", "higher_res", "newer"),
    "newer": ("newer", "higher_res", "larger"),
    "older": ("older", "higher_res", "larger"),
}

_KEEPS_THE_LARGER: Mapping[Rule, bool] = {
    "larger": True,
    "smaller": False,
    "higher_res": True,
    "newer": True,
    "older": False,
}


class PairRow(NamedTuple):
    id: str
    asset_a: str
    asset_b: str
    method: str
    distance: int


@dataclass(frozen=True, slots=True)
class Group:
    ids: tuple[str, ...]
    method: str
    distance: int
    pairs: tuple[str, ...] = ()
    keeper: str | None = None
    too_big: bool = False

    @property
    def needs_a_person(self) -> bool:
        return self.keeper is None


def _metric(facts: Measure, rule: Rule) -> int | None:
    if rule in ("larger", "smaller"):
        return facts.size_bytes
    if rule == "higher_res":
        return None if facts.width is None or facts.height is None else facts.width * facts.height
    return facts.added_at


def keeper_of(files: Sequence[Measure], rule: Rule) -> str | None:
    if len(files) < 2:
        return None

    running = list(files)
    for step in _CHAIN[rule]:
        scores = [(_metric(one, step), one) for one in running]
        ranked = [(value, one) for value, one in scores if value is not None]
        if len(ranked) != len(scores):
            continue
        best = (
            max(value for value, _ in ranked)
            if _KEEPS_THE_LARGER[step]
            else min(value for value, _ in ranked)
        )
        running = [one for value, one in ranked if value == best]
        if len(running) == 1:
            return running[0].asset_id
    return None


def _components(
    pairs: Iterable[PairRow],
) -> tuple[dict[tuple[str, str], list[str]], dict[tuple[str, str], list[PairRow]]]:
    parent: dict[tuple[str, str], tuple[str, str]] = {}
    filed: dict[tuple[str, str], list[PairRow]] = {}

    def find(node: tuple[str, str]) -> tuple[str, str]:
        parent.setdefault(node, node)
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    def union(one: tuple[str, str], other: tuple[str, str]) -> None:
        left, right = find(one), find(other)
        if left != right:
            parent[right] = left

    for pair in pairs:
        first, second = (pair.method, pair.asset_a), (pair.method, pair.asset_b)
        union(first, second)
        filed.setdefault(first, []).append(pair)

    members: dict[tuple[str, str], list[str]] = {}
    for node in list(parent):
        members.setdefault(find(node), []).append(node[1])

    held: dict[tuple[str, str], list[PairRow]] = {}
    for node, rows in filed.items():
        held.setdefault(find(node), []).extend(rows)
    return members, held


def group_pairs(
    pairs: Iterable[PairRow],
    *,
    facts: Mapping[str, Measure],
    rule: Rule,
    cap: int = DEFAULT_MAX_GROUP,
) -> list[Group]:
    members, held = _components(pairs)

    groups: list[Group] = []
    closest: dict[tuple[str, str], int] = {}
    for root, ids in members.items():
        method = root[0]
        ordered = tuple(sorted(set(ids)))
        rows = held.get(root, [])
        distance = max((row.distance for row in rows), default=0)
        closest[method, ordered[0]] = min((row.distance for row in rows), default=0)
        settling = tuple(sorted({row.id for row in rows}))
        if len(ordered) > cap:
            groups.append(
                Group(
                    ids=ordered,
                    method=method,
                    distance=distance,
                    pairs=settling,
                    keeper=None,
                    too_big=True,
                )
            )
            continue
        known = [facts[one] for one in ordered if one in facts]
        keeper = keeper_of(known, rule) if len(known) == len(ordered) else None
        groups.append(
            Group(ids=ordered, method=method, distance=distance, pairs=settling, keeper=keeper)
        )

    groups.sort(key=lambda one: (closest[one.method, one.ids[0]], one.too_big, one.ids[0]))
    return groups


__all__ = ["DEFAULT_MAX_GROUP", "Group", "PairRow", "Rule", "group_pairs", "keeper_of"]
