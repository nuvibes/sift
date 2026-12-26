# SPDX-License-Identifier: AGPL-3.0-or-later
"""The clause that leaves out a thing being deleted, below the access layer so any layer splices it."""

from __future__ import annotations


def staying(kind: str, column: str) -> str:
    """Leaves out a thing being deleted and keeps one being merged away. `kind` and `column`, its id,
    are SQL."""
    return (
        "NOT EXISTS (SELECT 1 FROM merging mgd"  # noqa: S608
        f" WHERE mgd.kind = {kind} AND mgd.losing_id = {column} AND mgd.keeping_id = '')"
    )
