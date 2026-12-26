# SPDX-License-Identifier: AGPL-3.0-or-later
"""The upgrade fixture: the library a release makes, kept for the next release's upgrade test."""

from __future__ import annotations

import gzip
import re
from collections.abc import Iterable
from pathlib import Path

from release_common import ROOT

#: WHERE THE UPGRADE TEST FINDS THE RELEASED LIBRARIES: a gzipped dump of a new library made by each
#: release's own code (`write_upgrade_fixture`), read by
#: `tests/integration/test_a_library_from_the_last_release_comes_forward.py`, every one of them. One
#: stays for as long as Sift still opens a library of its release.
FIXTURES = ROOT / "tests" / "integration" / "data"


FIXTURE = re.compile(r"^library-(?P<version>\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)\.sql\.gz$")


#: Run by the released interpreter: a new library, every component at its released version, made
#: through the same door a first boot makes one (`initialize_schema`), dumped whole to the path
#: it is handed. To a file and not to standard output, which the database's own log lines share.
#: Run from a file of its own (`write_upgrade_fixture`).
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
    """SQL without its comments, each comment's line kept and nothing quoted touched."""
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


#: Run by the released interpreter: which of the libraries it is handed (name to recorded versions,
#: as JSON in the first file) this release refuses as too old to bring forward, written as a JSON
#: list to the second. The product's own answer, so a fixture goes when a baseline passes it.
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
    """Each component's version as a fixture's library records it."""
    sql = gzip.decompress(fixture.read_bytes()).decode("utf-8")
    return {name: int(version) for name, version in _RECORDED.findall(sql)}


def fixtures_in(folder: Path) -> list[Path]:
    """Every upgrade fixture in `folder`."""
    return [
        one
        for one in (sorted(folder.iterdir()) if folder.is_dir() else [])
        if one.is_file() and FIXTURE.match(one.name)
    ]


def drop_fixtures(folder: Path, refused: Iterable[str]) -> list[Path]:
    """Delete the upgrade fixtures in `folder` named in `refused`. Returns what went."""
    names = set(refused)
    gone = [one for one in fixtures_in(folder) if one.name in names]
    for one in gone:
        one.unlink()
    return gone
