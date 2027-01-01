# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Sequence


def kept(who: frozenset[str] | None, person_id: str) -> bool:
    return who is None or person_id in who


def searched_page[T](
    rows: Sequence[T],
    who: frozenset[str] | None,
    person_of: Callable[[T], str],
    *,
    offset: int,
    limit: int | None,
) -> tuple[list[T], int]:
    found = [row for row in rows if kept(who, person_of(row))]
    begin = max(0, offset)
    return found[begin : None if limit is None else begin + limit], len(found)
