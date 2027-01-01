# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from sift.kernel.access.job_lines import MOST_KEPT
from sift.kernel.content import Location
from sift.slices.delete.refusals import why_kept
from sift.slices.delete.unlinking import heard_by_sift

Mode = Literal["sift", "disk"]


@dataclass(frozen=True, slots=True)
class FolderCleared:
    files: int
    directories: int
    left_behind: bool
    assets: int = 0
    left: tuple[str, ...] = ()
    kept: Mapping[str, OSError] = field(default_factory=dict)
    added: Mapping[str, int] = field(default_factory=dict)
    changed: Mapping[str, int] = field(default_factory=dict)


WhyKept = Literal["moved", "in_use", "other"]


@dataclass(frozen=True, slots=True)
class Removal:
    removed: int
    skipped: int
    reason: str | None
    reason_many: str | None
    vault_locked: bool
    in_use: int = 0
    in_use_by_sift: bool = False
    moved: int = 0
    held: tuple[str, ...] = ()
    went: tuple[str, ...] = ()
    stayed: tuple[str, ...] = ()
    why: Mapping[str, WhyKept] = field(default_factory=dict)
    other: tuple[str, str] | None = None
    ended: tuple[str, ...] = ()
    kept: dict[str, WhyKept] = field(default_factory=dict)
    extra: int = 0
    extra_of: Mapping[str, int] = field(default_factory=dict)
    partly: Mapping[str, int] = field(default_factory=dict)


@dataclass
class _Tally:
    removed: int
    skipped: int
    reason: str | None
    many: str | None
    locked: bool
    in_use: int = 0
    by_sift: bool | None = None
    moved: int = 0
    to_forget: list[Location] = field(default_factory=list)
    held: list[str] = field(default_factory=list)
    went: list[str] = field(default_factory=list)
    stayed: list[str] = field(default_factory=list)
    why: dict[str, WhyKept] = field(default_factory=dict)
    other: tuple[str, str] | None = None
    hidden: frozenset[str] = frozenset()
    ended: list[str] = field(default_factory=list)
    kept: dict[str, WhyKept] = field(default_factory=dict)
    extra: int = 0
    extra_of: dict[str, int] = field(default_factory=dict)
    partly: dict[str, int] = field(default_factory=dict)
    waits: bool = False
    waiting: dict[str, OSError] = field(default_factory=dict)

    def in_use_heard(self, error: OSError) -> None:
        self.in_use += 1
        heard = heard_by_sift(error)
        if heard is not None:
            self.by_sift = heard and self.by_sift is not False

    def held_by(self, asset_id: str, error: OSError, *, gone: int = 0) -> None:
        if gone:
            self.partly[asset_id] = self.partly.get(asset_id, 0) + gone
        if self.waits:
            self.waiting[asset_id] = error
            return
        self.in_use_heard(error)
        self.held.append(asset_id)
        self.refused(*why_kept([error]), asset_id, "in_use")

    def waited(self) -> None:
        self.waits = False
        waiting, self.waiting = self.waiting, {}
        for asset_id, error in waiting.items():
            self.held_by(asset_id, error)

    def took(self, asset_id: str, *, extra: int = 0, named: bool = True) -> None:
        self.removed += 1
        extra += self.partly.pop(asset_id, 0)
        if extra > 0:
            self.extra += extra
            self.extra_of[asset_id] = extra
        self.ended.append(asset_id)
        if named and len(self.went) < MOST_KEPT and asset_id not in self.hidden:
            self.went.append(asset_id)

    def refused(self, reason: str, many: str, asset_id: str, why: WhyKept = "other") -> None:
        self.skipped += 1
        self.kept[asset_id] = why
        if len(self.why) < MOST_KEPT:
            self.why[asset_id] = why
        if why == "other" and self.other is None:
            self.other = reason, many
        if len(self.stayed) < MOST_KEPT and asset_id not in self.hidden:
            self.stayed.append(asset_id)
        if not self.locked and self.reason is None:
            self.reason, self.many = reason, many

    def removal(self) -> Removal:
        return Removal(
            self.removed,
            self.skipped,
            self.reason,
            self.many,
            self.locked,
            self.in_use,
            self.by_sift is True,
            self.moved,
            held=tuple(self.held),
            went=tuple(self.went),
            stayed=tuple(self.stayed),
            why=dict(self.why),
            other=self.other,
            ended=tuple(self.ended),
            kept=dict(self.kept),
            extra=self.extra,
            extra_of=dict(self.extra_of),
            partly=dict(self.partly),
        )
