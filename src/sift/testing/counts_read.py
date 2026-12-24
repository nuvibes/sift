# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every count a reader is given, read as a statement reads it (`kept_counts`), against the count
made from their rows in the same snapshot."""

from __future__ import annotations

import json

from sift.kernel.access import visibility_due
from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, kept_counts
from sift.kernel.access.visibility_kinds import (
    PAIRED,
    Counted,
    _each_pair,
    _every_kind_joined,
    counted,
)
from sift.kernel.access.visibility_tables import (
    _ENTITY_COUNT_ROWS_ONE,
    _PAIR_COUNT_ROWS_ONE,
    _filled,
)
from sift.kernel.db import Connection, Database

Counts = dict[tuple[str, ...], tuple[int, ...]]

_THEIRS = " WHERE v.user_id = :user"
_LIBRARY = (
    "SELECT COUNT(*), COALESCE(SUM(v.concealed), 0), COALESCE(SUM(a.size_bytes), 0),"
    " COALESCE(SUM(v.concealed * a.size_bytes), 0) FROM viewer_assets v"
    " JOIN assets a ON a.id = v.asset_id WHERE v.user_id = :user"
)


async def _rows(connection: Connection, sql: str, user: str, key: int) -> Counts:
    # Module constants with the reader bound.
    # nosemgrep: sift-no-string-built-sql
    rows = await connection.execute_fetchall(sql, {"user": user})
    return {
        tuple(str(row[at]) for at in range(key)): tuple(
            int(row[at] or 0) for at in range(key, len(row))
        )
        for row in rows
    }


async def read(connection: Connection, user: str) -> Counts:
    """Every number, by what it counts, as the statements read them."""
    numbers = (*FILES, *BYTES, *LENGTHS)
    found: Counts = {}

    async def add(what: str, sql: str, key: int) -> None:
        for name, counts in (await _rows(connection, sql, user, key)).items():
            found[(what, *name)] = counts

    each = ", ".join(numbers)
    library = kept_counts(CountsOf.LIBRARY, *FILES, *BYTES, reader=":user")
    await add(
        "library",
        f"SELECT {', '.join((*FILES, *BYTES))} FROM {library} WHERE user_id = :user",  # noqa: S608
        0,
    )
    for one in counted():
        named = f"'{one.kind}'"
        counts = kept_counts(CountsOf.THING, *numbers, reader=":user", kind=named)
        await add(
            "thing",
            f"SELECT kind, object_id, {each} FROM {counts}"  # noqa: S608
            f" WHERE user_id = :user AND kind = {named}",
            2,
        )
        total = kept_counts(CountsOf.WALL, "permitted", "shown", reader=":user", kind=named)
        await add(
            "wall",
            f"SELECT kind, permitted, shown FROM {total}"  # noqa: S608
            f" WHERE user_id = :user AND kind = {named} AND permitted > 0",
            1,
        )
    paired = sorted(
        {(side, kind) for pair in PAIRED for side, kind in zip("ab", pair, strict=True)}
    )
    for side, kind in paired:
        pairs = kept_counts(CountsOf.PAIR, *FILES, reader=":user", **{f"kind_{side}": f"'{kind}'"})
        await add(
            "pair",
            f"SELECT kind_a, id_a, kind_b, id_b, permitted, concealed FROM {pairs}"  # noqa: S608
            f" WHERE user_id = :user AND kind_{side} = '{kind}'",
            4,
        )
    partners = kept_counts(CountsOf.PARTNERS, "permitted", "shown", reader=":user")
    await add(
        "partners",
        "SELECT kind, object_id, partner_kind, permitted, shown"  # noqa: S608
        f" FROM {partners} WHERE user_id = :user",
        3,
    )
    return found


async def by_value(connection: Connection, user: str) -> Counts:
    """The things' counts as a statement naming their kind by a value or a row reads them."""
    numbers = (*FILES, *BYTES, *LENGTHS)
    asked = "SELECT value FROM json_each(:kinds)"
    kinds = [one.kind for one in counted() if visibility_due.by_value(one.kind)]
    found: Counts = {}
    for kind in kinds:
        bound = kept_counts(CountsOf.THING, *numbers, reader=":user", kind=":kind")
        rows = await connection.execute_fetchall(
            # nosemgrep: sift-no-string-built-sql (the counts' own columns and table)
            f"SELECT kind, object_id, {', '.join(numbers)} FROM {bound}"  # noqa: S608
            " WHERE user_id = :user AND kind = :kind",
            {"user": user, "kind": kind},
        )
        found |= {("bound", str(row[0]), str(row[1])): tuple(row)[2:] for row in rows}
    for how, key in (("row", {"kind": "k.value"}), ("every", {})):
        read_by = kept_counts(CountsOf.THING, *numbers, reader=":user", **key)
        rows = await connection.execute_fetchall(
            # nosemgrep: sift-no-string-built-sql (the counts' own columns and table)
            f"SELECT c.kind, c.object_id, {', '.join('c.' + one for one in numbers)}"  # noqa: S608
            f" FROM ({asked}) k JOIN {read_by} c ON c.kind = k.value WHERE c.user_id = :user",
            {"user": user, "kinds": _json(visibility_due.WITH_A_PAGE, every=how == "every")},
        )
        found |= {(how, str(row[0]), str(row[1])): tuple(row)[2:] for row in rows}
    return found


def _json(kinds: frozenset[str], *, every: bool) -> str:
    return json.dumps(sorted(kinds - {"folder"} if every else kinds))


async def fresh(connection: Connection, user: str) -> Counts:
    """The same numbers made from the reader's rows."""
    found: Counts = {}
    for name, counts in (await _rows(connection, _LIBRARY, user, 0)).items():
        found[("library", *name)] = counts
    for one in counted():
        made = _filled(_every_kind_joined(_ENTITY_COUNT_ROWS_ONE, [one]), SCOPE=_THEIRS)
        rows = await _rows(connection, made, user, 3)
        found |= {("thing", *name[1:]): counts for name, counts in rows.items()}
    for made in _each_pair(_PAIR_COUNT_ROWS_ONE, _pairs()):
        rows = await _rows(connection, _filled(made, SCOPE=_THEIRS), user, 5)
        found |= {("pair", *name[1:]): counts for name, counts in rows.items()}
    return found | _derived(found)


def _pairs() -> list[tuple[Counted, Counted]]:
    by_kind = {one.kind: one for one in counted()}
    return [(by_kind[a], by_kind[b]) for a, b in PAIRED]


def _derived(found: Counts) -> Counts:
    """The walls' totals and the partners, of counts just made."""
    totals: dict[tuple[str, ...], list[int]] = {}
    for name, (permitted, concealed, *_more) in found.items():
        of: list[tuple[str, ...]] = []
        if name[0] == "thing":
            of = [("wall", name[1])]
        elif name[0] == "pair":
            of = [("partners", *name[1:3], name[3]), ("partners", *name[3:5], name[1])]
        for one in of:
            held = totals.setdefault(one, [0, 0])
            held[0] += 1
            held[1] += permitted > concealed
    return {name: (held[0], held[1]) for name, held in totals.items()}


async def apart(
    database: Database, user: str, *, every_way: bool = False
) -> dict[tuple[str, ...], tuple[object, object]]:
    """What is read beside what the rows say, for everything where the two differ; `every_way`
    also as a statement naming its kind by a value reads it."""
    async with database.write() as connection:
        said, true = await read(connection, user), await fresh(connection, user)
        valued = await by_value(connection, user) if every_way else {}
        for name, counts in valued.items():
            if said.get(("thing", *name[1:])) != counts:
                said[name] = counts
    return {
        name: (said.get(name), true.get(name))
        for name in said.keys() | true.keys()
        if said.get(name) != true.get(name)
    }
