# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: An SQLite index on a custom collation cannot be read by a program that lacks the collation

from __future__ import annotations

import unicodedata

__all__ = ["sort_key"]


def sort_key(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(without_marks.casefold().split())
