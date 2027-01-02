# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from sift.kernel.access.visibility_sources import PREFIX
from sift.kernel.access.visibility_tables import _TRIGGERS_PRESENT

if TYPE_CHECKING:
    from sift.kernel.db import Connection

CREATE = """
CREATE TABLE IF NOT EXISTS visibility_triggers_made (
  id     INTEGER PRIMARY KEY CHECK (id = 1),
  digest TEXT NOT NULL
)
"""
_KEPT = (
    "INSERT INTO visibility_triggers_made (id, digest) VALUES (1, ?)"
    " ON CONFLICT (id) DO UPDATE SET digest = excluded.digest"
)
_SOURCES = "SELECT name, sql FROM sqlite_master WHERE type = 'view' AND name LIKE ? || '%'"
_READ = "SELECT digest FROM visibility_triggers_made WHERE id = 1"


async def _digest(connection: Connection) -> str:
    rows = [
        *await connection.execute_fetchall(_TRIGGERS_PRESENT),
        *await connection.execute_fetchall(_SOURCES, (PREFIX,)),
    ]
    text = "\n".join(sorted(str(row[0]) + "\t" + " ".join(str(row[1]).split()) for row in rows))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def record(connection: Connection) -> None:
    await connection.execute(CREATE)
    await connection.execute(_KEPT, (await _digest(connection),))


async def drop(connection: Connection, names: list[str]) -> None:
    for name in names:
        quoted = '"' + name.replace('"', '""') + '"'
        # nosemgrep: sift-no-string-built-sql
        await connection.execute("DROP TRIGGER IF EXISTS " + quoted)


async def by_a_build(connection: Connection) -> bool:
    await connection.execute(CREATE)
    kept = next(iter(await connection.execute_fetchall(_READ)), None)
    return kept is not None and str(kept[0]) == await _digest(connection)
