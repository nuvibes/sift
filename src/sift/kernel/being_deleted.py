# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations


def staying(kind: str, column: str) -> str:
    return (
        "NOT EXISTS (SELECT 1 FROM merging mgd"  # noqa: S608
        f" WHERE mgd.kind = {kind} AND mgd.losing_id = {column} AND mgd.keeping_id = '')"
    )
