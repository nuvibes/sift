# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import importlib
import importlib.util
import inspect
import pkgutil
import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import pytest
import sqlite_vec

import sift
import sift.main
from sift.kernel.access import default_covers, visibility_kinds
from sift.kernel.access.constraints import ENTITY_FACETS, PREDICATES
from sift.kernel.access.repository import assets
from sift.kernel.access.repository.asset_facets import FACETS
from sift.kernel.access.repository.asset_orders import SORT_KEYS
from sift.kernel.access.repository.wall_loops import LoopsOf
from sift.kernel.content import identity_counts
from sift.kernel.content.backlog import Term
from sift.kernel.content.identity_models import DerivativeKind, Lack, Within
from sift.kernel.db import Database
from sift.kernel.db_functions import register
from sift.kernel.db_held import HeldRead, table_for
from sift.kernel.db_hooks import _BEFORE_COMMIT
from sift.slices.browse.router import MAX_FACET_COLUMNS

pytestmark = pytest.mark.gate

CEILING = 1_000
MOST = 850
CLOSELY_FROM = 200

SOURCE = Path(sift.__file__).parent
_RUNS = {"fetch_all", "fetch_held", "fetch_one", "sweep_all", "execute", "execute_fetchall"}
_BUILDS = re.compile(r"_(query|position)$")
_GIVES = {"str", "HeldRead", "str | HeldRead"}

_WHOLE = re.compile(r"\s*(SELECT|WITH|INSERT|REPLACE|UPDATE|DELETE)\b")
_UNFILLED = re.compile(r"<<\w+>>|\{\{\w+\}\}|\{\w*\}")


def _filter(*conditions: str) -> str:
    return " AND ".join(
        "(" + re.sub(r"\{\d*\}", ":asked", PREDICATES[one]) + ")" for one in conditions
    )


FILTER = _filter("tags", "people", "sites", "usernames", "collections", "photo_sets", "songs")
ONE_CONDITION = _filter("tags")
_KEPT_COLUMN = re.compile(r"facets\w*\.\w*(COLUMNS|MATCHED|BY_NAME)\b")
_LISTS = ("SELECT asset_id AS id FROM asset_tags",)

_FINGERPRINT = identity_counts.lacks_fingerprint()
_DERIVATIVES = cast(Lack, identity_counts.lacks_derivative(tuple(DerivativeKind)))
_NO_MORE: dict[str, object] = {}
_WITHIN = Within("a.size_bytes > ?")

GIVEN: dict[str, Sequence[object]] = {
    "where": ("1", FILTER),
    "rows": ("1", "1 = 1 AND 2 = 2"),
    "plain": (None, "name_az"),
    "sort": sorted(SORT_KEYS),
    "questions": (tuple(dict.fromkeys(one.waits for one in _BEFORE_COMMIT)),),
    "drive": ("library", *assets._DRIVES),
    "arranged": (True, False),
    "counted": (True, False),
    "continued": (False, True),
    "started": (False, True),
    "narrowed": (False, True),
    "members": (False, True),
    "outer": (None, "1"),
    "admin": (True, False),
    "named": (False, True),
    "before": (True, False),
    "theirs": (False, True),
    "totals": (True, False),
    "total": (True, False),
    "by_list": (False, True),
    "among": (False, True),
    "matched": (False, True),
    "lists": ((), _LISTS),
    "indexed": (True, False),
    "short": (True, False),
    "slot": (1,),
    "which": tuple(LoopsOf),
    "user": (None, ":user"),
    "params": ({}, {"job_type": "scan"}, {"job_type": "scan", "state": "queued"}),
}
TOGETHER: dict[str, Callable[[], Iterator[Mapping[str, object]]]] = {
    "facet_query": lambda: (
        {"where": where, "joins": joins, "value": value, "theirs": theirs}
        for joins, value in FACETS.values()
        for where in GIVEN["where"]
        for theirs in (False, True)
    ),
    "facet_columns_query": lambda: (
        {"where": where, "arms": arms, "total": True, "theirs": theirs}
        for where in ("1", ONE_CONDITION)
        for arms in _together()
        for theirs in (False, True)
    ),
    "entity_facet_query": lambda: (
        {"subject": subject, "facet": key, "where": where, "matched": matched, "among": among}
        for subject, facets in ENTITY_FACETS.items()
        for key, facet in facets.items()
        for where in GIVEN["where"]
        for matched, among in ((False, False), (True, False), (False, True))
        if (facet.label or not matched) and (facet.coded or not among)
    ),
    "edited_before_query": lambda: (
        {"where": where, "theirs": theirs}
        for where in GIVEN["where"]
        for theirs in (None, *(one for one in assets._DRIVES if one.startswith("theirs")))
    ),
    "stored_for": lambda: (
        {"statement": sql, "theirs": True}
        for at, sql in held(_modules()).items()
        if _KEPT_COLUMN.search(at)
    ),
    "_pick_again": lambda: (
        {"kind": kind, "who": f"{kind.table}.id = ?"} for kind in default_covers._KINDS
    ),
    "_one_user_kind_fill": lambda: ({"one": one} for one in visibility_kinds.counted()),
    "_within_statement": lambda: (
        {"statement": sql, "within": _WITHIN}
        for sql in _texts_of(identity_counts)
        if "AS total" in sql and "FROM assets a" in sql and not _UNFILLED.search(sql)
    ),
    "_with_term": lambda: (
        {"statement": sql, "term": Term(identity_counts._term(one))}
        for sql in _texts_of(identity_counts)
        if "<<TERM>>" in sql
        for one in (_FINGERPRINT, _DERIVATIVES)
    ),
    "_lacking_statement": lambda: (
        {"lacks": (_FINGERPRINT, _DERIVATIVES), "ticked": (True, True), "statement": sql, **more}
        for sql in _texts_of(identity_counts)
        if "<<EACH>>" in sql
        for more in (_NO_MORE, {"roots": ("a",), "among": ("a",)})
    ),
    "_in_roots": lambda: (
        {"statement": sql, "roots": roots}
        for sql in _texts_of(identity_counts)
        if "<<IN_ROOTS>>" in sql and "<<EACH>>" not in sql and _WHOLE.match(sql)
        for roots in (None, ("a",))
    ),
    "_walking": lambda: (
        {"term": Term(identity_counts._term(one))} for one in (_FINGERPRINT, _DERIVATIVES)
    ),
}
NOT_ASKED: dict[str, str] = {
    "their_sort": "gives the name of an order, not a statement",
    "_tag_files": "gives one of the statements its module holds",
    "_site_files": "gives one of the statements its module holds",
    "_sorted_drive_of": "gives the name of a side to read, not a statement",
    "_term": "gives one condition of `_lacking_statement`, `_with_term` and `_walking`",
    "_position": "each wall's own `*_position` asks it",
    "_create_trigger": "a trigger: every one is compiled by the write that fires it",
    "_filled": "fills a template its module holds the filled text of",
    "splice": "fills a template its caller holds or `assets_count_query` takes",
    "_windows_query": "not the database's",
    "plan_query": "an address, not a statement",
    "rung_query": "an address, not a statement",
    "_typed_query": "an address, not a statement",
}


MADE_AS_IT_RUNS = re.compile(r"\s*CREATE (TEMP|VIRTUAL) TABLE\b")
IN_ANOTHER_DATABASE: dict[str, str] = {
    "slices.stash_migration.reader": "Stash's own database",
    "kernel.db_repair._OLD_SCHEMA": "the damaged database, attached beside the new one",
    "slices.backup.service._INSERT_MANIFEST": "the copy a backup writes",
    "slices.backup.service._READ_MANIFEST": "the copy a backup wrote",
}
ONLY_IN_AN_UPGRADE: dict[str, str] = {
    "kernel.access.held_paths._AFTER[0]": "the table under the name the step before gave it",
    "kernel.content.songs._NAMED_FILES": "a table of an older version, read only where it is there",
    "kernel.presses._KEPT_BEFORE": "a table the same step takes away",
    "slices.performance.rates._TO_VERSION_4[2]": "the table under the name the step before gave it",
    "slices.photo_sets.schema::_keep_out_past_the_folder": (
        "the table under the name the step before gave it"
    ),
    "slices.photo_sets.shoots_retired._WAITING": "a table the same step takes away",
    "slices.search.schema._OPENS_WALL_FROM_MARK": "a column the same step takes away",
    "slices.semantic.schema._REKEY": "the tables under the names the steps before gave them",
    "slices.stash_migration.schema._TO_VERSION_2": (
        "the tables under the names the steps before gave them"
    ),
    "slices.stash_migration.schema._TO_VERSION_4": (
        "the tables under the names the steps before gave them"
    ),
    "slices.theater.schema._WITH_EXTRA_CELLS_8": "a column the same step takes away",
}


def _together() -> Iterator[list[tuple[str, str, str, str]]]:
    every = [(joins, value, "", "") for joins, value in FACETS.values()]
    for at in range(0, len(every), MAX_FACET_COLUMNS):
        yield every[at : at + MAX_FACET_COLUMNS]


def _modules() -> dict[str, Any]:
    for one in pkgutil.walk_packages(sift.__path__, "sift."):
        if ".tests" not in one.name and not one.name.endswith("__main__"):
            importlib.import_module(one.name)
    return {
        name: module
        for name, module in sorted(sys.modules.items())
        if name.startswith("sift.") and ".tests" not in name and ".testing" not in name
    }


def _texts(value: object, at: str, depth: int = 0) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield at, value
    elif depth < 5 and isinstance(value, dict | list | tuple):
        pairs = value.items() if isinstance(value, dict) else enumerate(value)
        for key, one in pairs:
            yield from _texts(one, f"{at}[{key}]", depth + 1)
    elif not isinstance(value, type) and isinstance(sql := getattr(value, "sql", None), str):
        yield at, sql


def _texts_of(module: Any) -> list[str]:
    return [sql for name, value in vars(module).items() for _, sql in _texts(value, name)]


def held(modules: Mapping[str, Any]) -> dict[str, str]:
    found: dict[str, str] = {}
    for name, module in modules.items():
        for held_as, value in vars(module).items():
            for at, sql in _texts(value, f"{name.removeprefix('sift.')}.{held_as}"):
                if _WHOLE.match(sql) and not _UNFILLED.search(sql):
                    found.setdefault(sql.replace("(?*)", "(?)"), at)
    return {at: sql for sql, at in found.items()}


def written_inside(source: str, where: str) -> dict[str, str]:
    tree = ast.parse(source)
    above = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found: dict[str, str] = {}
    for one in ast.walk(tree):
        if not isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for node in ast.walk(one):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if isinstance(above[node], ast.JoinedStr | ast.BinOp | ast.Expr):
                continue
            if _WHOLE.match(node.value) and not _UNFILLED.search(node.value):
                found.setdefault(
                    node.value.replace("(?*)", "(?)"), f"{where}::{one.name}:{node.lineno}"
                )
    return {at: sql for sql, at in found.items()}


def inside_functions() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" not in path.parts and "testing" not in path.parts:
            where = ".".join(path.relative_to(SOURCE).with_suffix("").parts)
            found |= written_inside(path.read_text(encoding="utf-8"), where)
    return found


def handed(source: str) -> set[str]:
    found: set[str] = set()
    for one in ast.walk(ast.parse(source)):
        if not isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        waits: dict[str, list[ast.expr]] = defaultdict(list)
        for node in ast.walk(one):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        waits[target.id].append(node.value)
                    elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                        for each, given in zip(target.elts, node.value.elts, strict=False):
                            if isinstance(each, ast.Name):
                                waits[each.id].append(given)
        for node in ast.walk(one):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _RUNS
                and node.args
            ):
                found |= set(_answers(node.args[0], waits, frozenset()))
    return found


def _answers(
    given: ast.expr, waits: Mapping[str, list[ast.expr]], seen: frozenset[str]
) -> Iterator[str]:
    within: list[ast.expr] = []
    if isinstance(given, ast.Call):
        yield ast.unparse(given.func).rsplit(".", 1)[-1]
        within = given.args
    elif isinstance(given, ast.IfExp):
        within = [given.body, given.orelse]
    elif isinstance(given, ast.BinOp):
        within = [given.left, given.right]
    elif isinstance(given, ast.Name) and given.id not in seen:
        within, seen = waits.get(given.id, []), seen | {given.id}
    for one in within:
        yield from _answers(one, waits, seen)


def builders(modules: Mapping[str, Any]) -> dict[str, Callable[..., str | HeldRead]]:
    given: set[str] = set()
    for path in SOURCE.rglob("*.py"):
        if "tests" not in path.parts and "testing" not in path.parts:
            given |= handed(path.read_text(encoding="utf-8"))
    found: dict[str, Callable[..., str | HeldRead]] = {}
    for name, module in modules.items():
        for called, one in vars(module).items():
            real = inspect.unwrap(one) if callable(one) else one
            if (
                inspect.isfunction(real)
                and real.__module__ == name
                and real.__annotations__.get("return") in _GIVES
                and (called in given or _BUILDS.search(called))
            ):
                found[called] = one
    return found


def asked(name: str, build: Callable[..., str | HeldRead]) -> Iterator[Mapping[str, object]]:
    if name in TOGETHER:
        yield from TOGETHER[name]()
        return
    wants = inspect.signature(build).parameters
    first = {one: GIVEN[one][0] for one in wants}
    yield first
    for one in wants:
        for other in GIVEN[one][1:]:
            yield first | {one: other}


def built(modules: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, HeldRead]]:
    found: dict[str, str] = {}
    tables: dict[str, HeldRead] = {}
    for name, build in builders(modules).items():
        if name in NOT_ASKED:
            continue
        for given in asked(name, build):
            try:
                gives = build(**given)
            except (ValueError, KeyError):
                continue
            said = {one: value for one, value in given.items() if value not in (None, "1")}
            told = ", ".join(
                f"{one}={' '.join(str(value).split())[:40]}" for one, value in said.items()
            )
            if isinstance(gives, HeldRead):
                tables[gives.name] = gives
                found.setdefault(gives.fill, f"{name}({told}) filled")
                found.setdefault(gives.read, f"{name}({told}) read")
            else:
                found.setdefault(gives, f"{name}({told})")
    return {f"{at} #{n}": sql for n, (sql, at) in enumerate(found.items(), 1)}, tables


def forms(sql: str) -> list[str]:
    if importlib.util.find_spec("sift.kernel.db_two_texts") is None:
        return [sql]
    two_texts = importlib.import_module("sift.kernel.db_two_texts")
    return list(two_texts._both(sql)[1:]) if two_texts.OPENS in sql else [sql]


def _bound(sql: str) -> object:
    bare = re.sub(r"'[^']*'|--[^\n]*", "", sql)
    numbered = [int(one) for one in re.findall(r"\?(\d+)", bare)]
    if numbered or "?" in bare:
        return [None] * (max(numbered, default=0) + len(re.findall(r"\?(?!\d)", bare)))
    return defaultdict(lambda: None)


def refusal(connection: sqlite3.Connection, sql: str, room: int) -> str | None:
    connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, room)
    try:
        # nosemgrep: sift-no-string-built-sql
        connection.execute("EXPLAIN " + sql, _bound(sql))  # type: ignore[arg-type]
    except sqlite3.Error as error:
        return str(error)
    return None


_TOO_DEEP = re.compile("nested too deep|Expression tree is too large")
_MISSING = re.compile(r"no such table: (\w+)")


def too_deep(said: str | None, sql: str) -> bool:
    if said is None:
        return False
    if _TOO_DEEP.search(said):
        return True
    gone = _MISSING.search(said)
    if gone is None:
        return False
    named = rf"[\s,]{re.escape(gone[1])}\s*(\([^)]*\))?\s+AS\s+(NOT\s+MATERIALIZED\s+|MATERIALIZED\s+)?\("
    return re.search(named, sql, re.IGNORECASE) is not None


def needs(connection: sqlite3.Connection, sql: str) -> int:
    said = refusal(connection, sql, CLOSELY_FROM)
    if not too_deep(said, sql):
        return CLOSELY_FROM
    low, high = CLOSELY_FROM + 1, CEILING + 1
    while low < high:
        middle = (low + high) // 2
        said = refusal(connection, sql, middle) if middle <= CEILING else None
        if too_deep(said, sql):
            low = middle + 1
        else:
            high = middle
    return low


def _one_line(text: str) -> str:
    return " ".join(text.split())


def make_what_sift_makes_as_it_runs(
    connection: sqlite3.Connection, modules: Mapping[str, Any]
) -> None:
    connection.enable_load_extension(True)
    sqlite_vec.load(connection)
    connection.enable_load_extension(False)
    connection.execute("PRAGMA writable_schema = ON")
    for module in modules.values():
        for sql in _texts_of(module):
            if MADE_AS_IT_RUNS.match(sql) and not _UNFILLED.search(sql) and "<<" not in sql:
                connection.execute(sql)


def refused(connection: sqlite3.Connection, every: Mapping[str, str]) -> dict[str, str]:
    said: dict[str, str] = {}
    whole = [
        str(row[0]) for row in connection.execute("SELECT sql FROM sqlite_master WHERE sql > ''")
    ]
    for at, sql in every.items():
        for text in forms(sql):
            answer = refusal(connection, text, CEILING)
            if answer is not None and not too_deep(answer, text):
                said[at] = answer
            else:
                whole.append(text)
    held_in = "\n".join(map(_one_line, whole))
    return {
        at: answer
        for at, answer in said.items()
        if not every[at].lstrip().startswith("UPDATE OF ")
        and not all(_one_line(text) in held_in for text in forms(every[at]))
    }


def excused(at: str) -> str | None:
    return next(
        (one for one in (*IN_ANOTHER_DATABASE, *ONLY_IN_AN_UPGRADE) if at.startswith(one)), None
    )


def every_refusal(connection: sqlite3.Connection, made: Mapping[str, str]) -> dict[str, str]:
    modules = _modules()
    make_what_sift_makes_as_it_runs(connection, modules)
    return refused(connection, held(modules) | dict(made) | inside_functions())


async def _library(tmp_path: Path) -> Path:
    target = tmp_path / "new.sqlite3"
    database = Database(target)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()
    return target


async def test_every_statement_compiles_with_room_to_spare(tmp_path: Path) -> None:
    modules = _modules()
    found = held(modules)
    assert len(found) > 1_500, "the modules no longer hold their statements where this looks"
    made, tables = built(modules)
    assert len(made) > 550, "the builders are no longer found"
    connection = sqlite3.connect(await _library(tmp_path), cached_statements=0)
    try:
        register(connection)
        for one in tables.values():
            table_for(connection, one)
        room: dict[str, int] = {}
        broken: dict[str, str] = {}
        for at, sql in (found | made).items():
            for text in forms(sql):
                said = refusal(connection, text, CEILING)
                if said is not None and not too_deep(said, text):
                    broken[at] = said
                    continue
                room[at] = max(room.get(at, 0), needs(connection, text))
    finally:
        connection.close()
    largest = sorted(room.items(), key=lambda one: -one[1])
    told = [
        f"{at}: {'refused, past ' + str(CEILING) if needed > CEILING else needed}"
        for at, needed in largest
        if needed > CLOSELY_FROM
    ]
    wrong = {at: said for at, said in broken.items() if at in made}
    assert wrong == {}, "a builder is asked with something it does not take: see GIVEN, TOGETHER"
    assert largest[0][1] <= MOST, (
        f"SQLite {sqlite3.sqlite_version} answers a page past {CEILING} with an error, and a"
        f" statement may need {MOST} of it. The three largest:\n  "
        + "\n  ".join(told[:3])
        + "\nEach use of a table its WITH names counts all of that table again: use it once, or"
        " read it in a statement of its own."
    )


async def test_every_statement_compiles(tmp_path: Path) -> None:
    modules = _modules()
    written = inside_functions()
    assert len(written) > 250, "the functions no longer write their statements where this looks"
    made, tables = built(modules)
    connection = sqlite3.connect(await _library(tmp_path), cached_statements=0)
    try:
        register(connection)
        for one in tables.values():
            table_for(connection, one)
        said = every_refusal(connection, made)
    finally:
        connection.close()
    wrong = [f"{at}: {answer}" for at, answer in sorted(said.items()) if excused(at) is None]
    assert not wrong, (
        "SQLite refuses these statements, and nobody hears it until one runs. Mend each, or say in"
        " IN_ANOTHER_DATABASE or ONLY_IN_AN_UPGRADE which tables it reads:\n  " + "\n  ".join(wrong)
    )
    unused = (IN_ANOTHER_DATABASE.keys() | ONLY_IN_AN_UPGRADE.keys()) - set(map(excused, said))
    assert not unused, "these compile, or are gone: take them off the lists"


def test_a_statement_with_a_wrong_name_is_refused_and_a_part_of_one_is_not() -> None:
    connection = sqlite3.connect(":memory:", cached_statements=0)
    connection.execute("CREATE TABLE t (x)")
    connection.execute("CREATE TABLE gone (x)")
    connection.execute(
        "CREATE TRIGGER follows AFTER DELETE ON t BEGIN DELETE FROM gone WHERE x = OLD.x; END"
    )
    found = refused(
        connection,
        {
            "right": "SELECT x FROM t",
            "a wrong column": "SELECT y FROM t",
            "a wrong table": "SELECT x FROM u",
            "what a trigger runs": "DELETE FROM gone\n WHERE x = OLD.x",
            "when a trigger runs": "UPDATE OF x ON t",
            "both are good": "WITH a AS (SELECT x FROM t) SELECT x FROM a WHERE x > 1",
            "the end of that": "SELECT x FROM a WHERE x > 1",
        },
    )
    connection.close()
    assert found == {"a wrong column": "no such column: y", "a wrong table": "no such table: u"}


def test_a_statement_written_inside_a_function_is_read() -> None:
    source = (
        "def f(d, t):\n"
        ' """SELECT is what this does"""\n'
        ' d.fetch_all("SELECT x "\n  "FROM t WHERE x IN (?*)")\n'
        ' d.execute(f"DELETE FROM {t}")\n'
        ' d.execute("SELECT " + t)\n'
        ' d.execute("UPDATE {{T}} SET x = 1")\n'
    )
    assert written_inside(source, "m") == {"m::f:3": "SELECT x FROM t WHERE x IN (?)"}


def test_every_builder_is_asked() -> None:
    found = builders(_modules())
    missing = {
        name: sorted(inspect.signature(build).parameters.keys() - GIVEN.keys())
        for name, build in found.items()
        if name not in TOGETHER and name not in NOT_ASKED
    }
    assert not {name: wants for name, wants in missing.items() if wants}, (
        "these put a statement together from something GIVEN does not name: say there what it is"
        " asked with, or in NOT_ASKED why it is not asked"
    )
    gone = (TOGETHER.keys() | NOT_ASKED.keys()) - found.keys()
    assert not gone, "these build no statement any more"


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("def f(d):\n d.fetch_all(page(1))", {"page"}),
        ("def f(d):\n s = page(1)\n d.fetch_all(s, x)", {"page"}),
        ("def f(d):\n s, b = page(1), 2\n d.fetch_one(s)", {"page"}),
        ("def f(d):\n d.fetch_all(HELD if x else page(1))", {"page"}),
        ("def f(d):\n s = page(1) + TAIL\n d.sweep_all(s)", {"page"}),
        ("async def f(c):\n await c.execute(walls.page(1))", {"page"}),
        ("def f(d):\n s = page(1)\n return s", set()),
    ],
)
def test_a_builder_is_found_however_its_answer_is_handed_on(source: str, found: set[str]) -> None:
    assert handed(source) == found


def test_what_a_with_names_is_counted_at_every_use() -> None:
    connection = sqlite3.connect(":memory:", cached_statements=0)
    connection.execute("CREATE TABLE t (x)")
    one = " JOIN ".join(["t"] * 1 + [f"t AS t{n}" for n in range(59)])
    four = " UNION ALL ".join(["SELECT * FROM m"] * 5)
    sql = f"WITH m AS MATERIALIZED (SELECT t.x FROM {one}) {four}"  # noqa: S608
    needed = needs(connection, sql)
    connection.close()
    if needed == CLOSELY_FROM:
        pytest.skip(f"SQLite {sqlite3.sqlite_version} does not refuse a statement by its cursors")
    assert 200 < needed <= 310


def test_a_refusal_is_known_in_both_wordings() -> None:
    held = "WITH kept AS MATERIALIZED (SELECT 1), relevance(id, score) AS (SELECT 1, 2) SELECT 1"
    assert too_deep("VIEWs and/or subqueries nested too deep", held)
    assert too_deep("no such table: relevance", held)
    assert too_deep("no such table: kept", held)
    assert not too_deep("no such table: assets_gone", held)
    assert not too_deep(None, held)
