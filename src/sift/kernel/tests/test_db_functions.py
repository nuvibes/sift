# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every connection the kernel opens answers the same SQL functions: the writer, the readers and
the inline point-read connection alike, so a statement reads the same wherever it runs."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from sift.kernel.db import Database, point_read
from sift.kernel.db_functions import fold_case

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("clean_registry")]

#: Folded by `casefold`, not by SQLite's own `lower()`, which stops at Z.
_WORD = "\u00c9CLAIR Stra\u00dfe \u03a3\u039f\u03a6\u0399\u0391"


async def test_every_connection_folds_case_in_every_alphabet(tmp_path: Path) -> None:
    declared = point_read("test.folded", "SELECT casefold(v) AS folded FROM t WHERE id = ?")
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        assert database.point_reads_inline, "a temporary directory should be fast enough"
        async with database.write() as connection:
            await connection.execute("CREATE TABLE t (id TEXT PRIMARY KEY, v TEXT)")
            await connection.execute("INSERT INTO t VALUES ('a', casefold(?))", (_WORD,))
        read = await database.fetch_one("SELECT v, casefold(NULL) AS none FROM t")
        for _ in range(500):
            if database._inline(declared) is not None:
                break
            await asyncio.sleep(0.01)
        assert database._inline(declared) is not None, "the inline connection never caught up"
        inline = await database.fetch_one(declared, ("a",))
    finally:
        await database.close()

    assert fold_case(_WORD) == "\u00e9clair strasse \u03c3\u03bf\u03c6\u03b9\u03b1"
    assert read is not None and read["v"] == fold_case(_WORD) and read["none"] is None
    assert inline is not None and inline["folded"] == fold_case(_WORD)
