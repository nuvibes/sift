# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.wire import HistoryPiece, Wire


class Goal(Wire):
    """One goal of a learning path, judged from the record: a first time, or a milestone frozen once."""

    id: str
    title: str
    help: list[HistoryPiece]
    done: bool
    done_at: int | None = None
    href: str


class LearningPath(Wire):
    """One learning path: its name, the sentence that says what it teaches, its goals in order."""

    id: str
    title: str
    sentence: list[HistoryPiece]
    goals: list[Goal]


class Path(Wire):
    """Get to know Sift: every path this User can walk."""

    paths: list[LearningPath]
