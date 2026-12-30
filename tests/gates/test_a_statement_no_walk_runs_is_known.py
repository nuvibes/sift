# SPDX-License-Identifier: AGPL-3.0-or-later
"""A statement over a library-sized table is run by the ledger's walk, or listed as not run.

The statement ledger prices what its walk runs and is silent about the rest, so a new pass could
read every file with nothing said. This finds the rest without running it: every whole statement a
module holds, a function hands over or a builder puts together, compiled over an empty library,
that opens one of `LIBRARY_SIZED_TABLES` and has no price. `data/statements_not_walked.json` counts
them under the reason they are not run, by place, by what they do and by the tables they read end
to end. A new one, or one that
begins to walk a table, fails here until the walk runs it or it is listed; one that the walk now
runs, or that is gone, has to leave.

    python -m tests.gates.test_a_statement_no_walk_runs_is_known          # writes what fell
    python -m tests.gates.test_a_statement_no_walk_runs_is_known --add "why"    # and what is new

Not found: a statement put together inside a method, one over a table only its feature makes as it
runs, and a trigger's body. A builder's forms are one entry however many it gives, and one of them
walked is not all of them walked: the entry stays while any form has no price.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from sift.kernel.db import LIBRARY_SIZED_TABLES, statement_name
from sift.kernel.db_functions import register
from sift.kernel.db_held import HeldRead, table_for
from sift.testing import statement_ledger as ledger
from sift.testing import statement_plans
from tests.gates import test_a_write_that_walks_the_library_is_known as writes
from tests.gates import test_every_statement_has_room_on_this_engine as statements

pytestmark = pytest.mark.gate

LISTED = Path(__file__).with_name("data") / "statements_not_walked.json"

_WHOLE = re.compile(r"\s*\(?\s*(WITH|SELECT|INSERT|REPLACE|UPDATE|DELETE)\b")
_OPENS = ("OpenRead", "OpenWrite", "ReopenIdx")


def _everything() -> tuple[set[tuple[str, str, bool]], list[HeldRead]]:
    """Every whole statement in the source, with where it is and whether a builder gives it."""
    modules = statements._modules()
    made, tables = statements.built(modules)
    found = {(writes._AT.sub("", at), sql, True) for at, sql in made.items()}
    found |= {
        (writes._AT.sub("", at).rpartition(".")[0], sql, False)
        for at, sql in statements.held(modules).items()
    }
    for path in statements.SOURCE.rglob("*.py"):
        if "tests" in path.parts or "testing" in path.parts:
            continue
        module = ".".join(path.relative_to(statements.SOURCE).with_suffix("").parts)
        for _, sql in writes._handed_over(path.read_text(encoding="utf-8")):
            found.add((module, sql.replace("(?*)", "(?)"), False))
    whole = {
        (at, sql, builds)
        for at, sql, builds in found
        if _WHOLE.match(sql) and not statements._UNFILLED.search(sql)
    }
    return whole, list(tables.values())


def _reads(
    connection: sqlite3.Connection, sql: str, of_page: Mapping[int, str]
) -> tuple[set[str], list[str]]:
    """The library-sized tables a statement opens, and those it reads end to end; none where it
    compiles on no library."""
    bound = statements._bound(sql)
    # Sift's own text: compiled, never run.
    try:
        # nosemgrep: sift-no-string-built-sql
        program = connection.execute("EXPLAIN " + sql, bound).fetchall()  # type: ignore[arg-type]
        opened = {of_page.get(row[3], "") for row in program if row[1] in _OPENS}
        if not opened & LIBRARY_SIZED_TABLES:
            return set(), []
        # nosemgrep: sift-no-string-built-sql
        plan = connection.execute("EXPLAIN QUERY PLAN " + sql, bound).fetchall()  # type: ignore[arg-type]
    except sqlite3.Error:
        return set(), []
    ends = statement_plans.from_an_end(program, list(of_page.items()))
    said = [str(row[3]) for row in plan]
    return opened & LIBRARY_SIZED_TABLES, statement_plans.scanned(said, sql, ends)


def not_walked(
    connection: sqlite3.Connection, found: set[tuple[str, str, bool]], priced: set[str]
) -> dict[str, int]:
    """How many statements over a library-sized table have no price, by place and kind."""
    pages = connection.execute("SELECT rootpage, tbl_name FROM sqlite_schema").fetchall()
    of_page = {int(page): str(table).lower() for page, table in pages}
    listed: Counter[str] = Counter()
    built: set[str] = set()
    seen: set[tuple[str, str]] = set()
    for at, sql, builds in sorted(found):
        name = statement_name(sql)
        if name in priced or (at, name) in seen:
            continue
        for text in statements.forms(sql):
            opened, walks = _reads(connection, text, of_page)
            if not opened:
                continue
            seen.add((at, name))
            kind = f"{at} {name.partition('#')[0]}"
            kind += f" walks {', '.join(sorted(walks))}" if walks else ""
            if builds:
                built.add(kind)
            else:
                listed[kind] += 1
            break
    return dict(sorted((listed | Counter(built)).items()))


def problems(now: Mapping[str, int], listed: Mapping[str, tuple[int, str]]) -> list[str]:
    """What the list and the source disagree on, each with what to do."""
    said = []
    for kind in sorted(set(now) | set(listed)):
        is_now, was = now.get(kind, 0), listed.get(kind, (0, ""))[0]
        if is_now > was:
            said.append(
                f"{kind}: {is_now} the walk never runs, {was} listed. Have the walk run it"
                ' (sift.testing.statement_passes, statement_ledger), or list it: --add "why"'
            )
        elif is_now < was:
            said.append(f"{kind}: {is_now} the walk never runs, {was} listed. Run this module")
    return said


def _listed() -> dict[str, tuple[int, str]]:
    """Each kind with how many are listed and why."""
    by_why = json.loads(LISTED.read_text(encoding="utf-8")) if LISTED.exists() else {}
    return {kind: (count, why) for why, kinds in by_why.items() for kind, count in kinds.items()}


def _open(folder: Path, tables: list[HeldRead]) -> sqlite3.Connection:
    connection = sqlite3.connect(asyncio.run(statements._library(folder)), cached_statements=0)
    register(connection)
    for one in tables:
        table_for(connection, one)
    return connection


@pytest.fixture(scope="module")
def found() -> tuple[set[tuple[str, str, bool]], list[HeldRead]]:
    return _everything()


@pytest.fixture(scope="module")
def library(
    tmp_path_factory: pytest.TempPathFactory,
    found: tuple[set[tuple[str, str, bool]], list[HeldRead]],
) -> Iterator[sqlite3.Connection]:
    """An empty library, open to compile statements on."""
    connection = _open(tmp_path_factory.mktemp("not_walked"), found[1])
    yield connection
    connection.close()


def test_a_statement_over_a_library_sized_table_is_walked_or_listed(
    library: sqlite3.Connection, found: tuple[set[tuple[str, str, bool]], list[HeldRead]]
) -> None:
    assert len(found[0]) > 3_000, "the source no longer holds its statements where this looks"
    said = problems(not_walked(library, found[0], ledger.priced()), _listed())
    assert not said, "\n".join(said)


def test_a_statement_only_a_job_runs_is_found(library: sqlite3.Connection) -> None:
    sql = "SELECT id FROM assets WHERE original_filename LIKE ?"
    now = not_walked(library, {("slices.made.jobs", sql, False)}, set())
    assert now == {"slices.made.jobs select:assets walks assets": 1}
    assert problems(now, {})
    assert not_walked(library, {("slices.made.jobs", sql, False)}, {statement_name(sql)}) == {}


def test_a_listed_statement_that_begins_to_walk_is_found(library: sqlite3.Connection) -> None:
    seeks = not_walked(library, {("m", "SELECT id FROM assets WHERE id = ?", False)}, set())
    listed = {kind: (count, "x") for kind, count in seeks.items()}
    walks = not_walked(library, {("m", "SELECT id FROM assets WHERE id > 'a'", False)}, set())
    assert seeks == {"m select:assets": 1}
    assert not problems(seeks, listed)
    assert len(problems(walks, listed)) == len(set(walks) ^ set(seeks))


def _write(why: str | None) -> int:
    everything, tables = _everything()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        connection = _open(Path(folder), tables)
        now = not_walked(connection, everything, ledger.priced())
        connection.close()
    listed = _listed()
    kept: dict[str, dict[str, int]] = defaultdict(dict)
    refused = []
    for kind, count in now.items():
        was, because = listed.get(kind, (0, ""))
        reason = why if count > was else because
        if reason is None:
            refused.append(kind)
        else:
            kept[reason][kind] = count
    for kind in refused:
        # nosemgrep: sift-no-print-or-raw-logger (the record tool's own answer)
        print(f'refused: {kind}: new; have the walk run it, or --add "why"')
    if refused:
        return 1
    LISTED.write_text(json.dumps(kept, indent=1, sort_keys=True) + "\n", "utf-8", newline="\n")
    # nosemgrep: sift-no-print-or-raw-logger (the record tool's own answer)
    print(f"{sum(now.values()):,} statements listed, {len(now):,} kinds")
    return 0


if __name__ == "__main__":
    sys.exit(_write(sys.argv[2] if sys.argv[1:2] == ["--add"] else None))
