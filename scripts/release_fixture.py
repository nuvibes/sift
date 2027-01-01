# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import gzip
import re
from collections.abc import Iterable
from pathlib import Path

from release_common import ROOT

FIXTURES = ROOT / "tests" / "integration" / "data"


FIXTURE = re.compile(r"^library-(?P<version>\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)\.sql\.gz$")


_MAKE_A_LIBRARY = """
import asyncio, sqlite3, sys, tempfile
from pathlib import Path

import sift.main  # every component registers its schema at import
from sift.kernel.db import Database


async def make(path):
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()


with tempfile.TemporaryDirectory() as folder:
    library = Path(folder) / "library.sqlite3"
    asyncio.run(make(library))
    connection = sqlite3.connect(library)
    try:
        dumped = "\\n".join(connection.iterdump()) + "\\n"
    finally:
        connection.close()
Path(sys.argv[1]).write_text(dumped, encoding="utf-8", newline="\\n")
"""


def without_sql_comments(sql: str) -> str:
    out: list[str] = []
    at, end = 0, len(sql)
    quote: str | None = None
    while at < end:
        one = sql[at]
        if quote is not None:
            out.append(one)
            if one == quote:
                quote = None
            at += 1
            continue
        if one in "'\"`[":
            quote = "]" if one == "[" else one
            out.append(one)
            at += 1
            continue
        if sql.startswith("--", at):
            stop = sql.find("\n", at)
            at = end if stop == -1 else stop
            while out and out[-1] in " \t":
                out.pop()
            continue
        if sql.startswith("/*", at):
            stop = sql.find("*/", at + 2)
            at = end if stop == -1 else stop + 2
            continue
        out.append(one)
        at += 1
    return "".join(out)


_REFUSED = """
import json, sys
from pathlib import Path

import sift.main  # every component registers its schema at import
from sift.kernel.db import too_old_to_bring_forward

held = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
refused = [name for name, versions in held.items() if too_old_to_bring_forward(versions)]
Path(sys.argv[2]).write_text(json.dumps(refused), encoding="utf-8")
"""

_RECORDED = re.compile(r"""^INSERT INTO "?schema_version"? VALUES\('([^']+)',(\d+)\);$""", re.M)


def recorded_versions(fixture: Path) -> dict[str, int]:
    sql = gzip.decompress(fixture.read_bytes()).decode("utf-8")
    return {name: int(version) for name, version in _RECORDED.findall(sql)}


def fixtures_in(folder: Path) -> list[Path]:
    return [
        one
        for one in (sorted(folder.iterdir()) if folder.is_dir() else [])
        if one.is_file() and FIXTURE.match(one.name)
    ]


def drop_fixtures(folder: Path, refused: Iterable[str]) -> list[Path]:
    names = set(refused)
    gone = [one for one in fixtures_in(folder) if one.name in names]
    for one in gone:
        one.unlink()
    return gone
