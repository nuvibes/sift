# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a delete came to: the count kept while a selection is worked through, and its answer."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from sift.kernel.access.job_lines import MOST_KEPT
from sift.kernel.content import Location
from sift.slices.delete.refusals import why_kept
from sift.slices.delete.unlinking import heard_by_sift

#: How a delete is meant to be carried out. The safe one is written first and is the default
#: everywhere a default is offered.
Mode = Literal["sift", "disk"]


@dataclass(frozen=True, slots=True)
class FolderCleared:
    """What a folder delete did; `left_behind` when files Sift does not index keep it standing."""

    #: Copies whose bytes were removed; a file with a copy elsewhere stays a file Sift knows about.
    files: int
    #: Directories removed from the disk, the folder itself included.
    directories: int
    left_behind: bool
    #: The files those were copies of.
    assets: int = 0
    #: The files not reached, where the caller stopped the delete between pages, by id.
    left: tuple[str, ...] = ()
    #: What kept each file the disk did not let go, by the file's id.
    kept: Mapping[str, OSError] = field(default_factory=dict)
    #: The files put in the folder after its delete was asked for, which stay, each with how many
    #: of its copies did.
    added: Mapping[str, int] = field(default_factory=dict)
    #: The files that are not on the disk as Sift recorded them, which stay, in the same form.
    changed: Mapping[str, int] = field(default_factory=dict)


#: Why a file stayed, as a screen groups them.
WhyKept = Literal["moved", "in_use", "other"]


@dataclass(frozen=True, slots=True)
class Removal:
    """What a delete over a selection came to."""

    removed: int
    skipped: int
    #: Why the first skip happened, worded for ONE file. See `kernel.reach.BulkWriteDone.reason`.
    reason: str | None
    #: The same reason worded for more than one; a per-file refusal names no count, so it is reused.
    reason_many: str | None
    vault_locked: bool
    #: Files left because another process had one open (by id in `held`); counted in `skipped` too.
    in_use: int = 0
    #: Whether Sift itself, or a tool it started, is what has them open, as far as is known.
    in_use_by_sift: bool = False
    #: Files left because they were not where Sift last saw them; counted in `skipped` too.
    moved: int = 0
    held: tuple[str, ...] = ()
    #: The files that went and those that stayed, by id, as far as a row may name them.
    went: tuple[str, ...] = ()
    stayed: tuple[str, ...] = ()
    #: Each file reached and kept, by id, with why: for the answer to whoever pressed, no row.
    why: Mapping[str, WhyKept] = field(default_factory=dict)
    #: The first reason that is neither moved nor in use, for one file and for more than one.
    other: tuple[str, str] | None = None
    #: Every file that went, by id, and every one that stayed with why: what a row's counts are
    #: told apart by, as `held_of` reads them.
    ended: tuple[str, ...] = ()
    kept: dict[str, WhyKept] = field(default_factory=dict)
    #: The copies the disk lost beyond the first of each file that went: how many over the whole
    #: delete, and of which of `ended`, by id.
    extra: int = 0
    extra_of: Mapping[str, int] = field(default_factory=dict)
    #: The copies gone of files that have one still open, by id, counted once the file goes.
    partly: Mapping[str, int] = field(default_factory=dict)


@dataclass
class _Tally:
    """What a delete over a selection has come to so far."""

    removed: int
    skipped: int
    reason: str | None
    many: str | None
    locked: bool
    in_use: int = 0
    #: As `Removal.in_use_by_sift`; None until a holder is known.
    by_sift: bool | None = None
    moved: int = 0
    to_forget: list[Location] = field(default_factory=list)
    #: The files `in_use` counts in this stretch, by id, for a caller that tries them again.
    held: list[str] = field(default_factory=list)
    went: list[str] = field(default_factory=list)
    stayed: list[str] = field(default_factory=list)
    why: dict[str, WhyKept] = field(default_factory=dict)
    other: tuple[str, str] | None = None
    #: The files in this admin's Hidden, which no row names.
    hidden: frozenset[str] = frozenset()
    ended: list[str] = field(default_factory=list)
    kept: dict[str, WhyKept] = field(default_factory=dict)
    extra: int = 0
    extra_of: dict[str, int] = field(default_factory=dict)
    partly: dict[str, int] = field(default_factory=dict)
    #: The files held open, by id, each with what the disk said, where the delete waits for them
    #: (`waits`) before they are counted as kept.
    waits: bool = False
    waiting: dict[str, OSError] = field(default_factory=dict)

    def in_use_heard(self, error: OSError) -> None:
        """One more file held open, and what is known of who holds it."""
        self.in_use += 1
        heard = heard_by_sift(error)
        if heard is not None:
            self.by_sift = heard and self.by_sift is not False

    def held_by(self, asset_id: str, error: OSError, *, gone: int = 0) -> None:
        """One more file held open, `gone` of its copies not: waited for where the delete waits, else
        kept."""
        if gone:
            self.partly[asset_id] = self.partly.get(asset_id, 0) + gone
        if self.waits:
            self.waiting[asset_id] = error
            return
        self.in_use_heard(error)
        self.held.append(asset_id)
        self.refused(*why_kept([error]), asset_id, "in_use")

    def waited(self) -> None:
        """The wait is over: the files still held are kept."""
        self.waits = False
        waiting, self.waiting = self.waiting, {}
        for asset_id, error in waiting.items():
            self.held_by(asset_id, error)

    def took(self, asset_id: str, *, extra: int = 0, named: bool = True) -> None:
        """One more file gone, with `extra` copies beside the first; `named` where the row may."""
        self.removed += 1
        extra += self.partly.pop(asset_id, 0)
        if extra > 0:
            self.extra += extra
            self.extra_of[asset_id] = extra
        self.ended.append(asset_id)
        if named and len(self.went) < MOST_KEPT and asset_id not in self.hidden:
            self.went.append(asset_id)

    def refused(self, reason: str, many: str, asset_id: str, why: WhyKept = "other") -> None:
        """One more file kept, the first reason kept unless the vault's is said."""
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
