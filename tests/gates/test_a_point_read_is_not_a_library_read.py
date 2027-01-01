# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import asyncio
import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from contextlib import closing
from pathlib import Path

import pytest

import sift.main  # noqa: F401
from sift.kernel.access.constraints import NO_FILTER
from sift.kernel.access.repository.assets import DEFAULT_SORT, assets_query, point_query
from sift.kernel.db import (
    LIBRARY_SIZED_TABLES,
    Database,
    PointRead,
    registered_point_reads,
)
from sift.kernel.db_two_texts import texts_of
from sift.testing.statement_plans import plan_of, rewound, scanned

pytestmark = pytest.mark.gate

_SCAN = "SCAN "

_ALIASED = re.compile(
    r"\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:AS\s+)?([A-Za-z_][A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)

_NOT_AN_ALIAS = frozenset(
    {"on", "where", "group", "order", "limit", "union", "left", "join", "inner", "cross", "using"}
)


def _names_for(statement: str) -> dict[str, str]:
    names = {table: table for table in LIBRARY_SIZED_TABLES}
    for table, alias in _ALIASED.findall(statement):
        if table.lower() in LIBRARY_SIZED_TABLES and alias.lower() not in _NOT_AN_ALIAS:
            names[alias] = table.lower()
    return names


def _scanned_library_tables(plan: list[str], statement: str) -> set[str]:
    names = _names_for(statement)
    found: set[str] = set()
    for step in plan:
        if not step.startswith(_SCAN):
            continue
        rest = step[len(_SCAN) :].split()
        walked = rest[0] if rest else ""
        table = names.get(walked) or names.get(walked.lower())
        if table is not None:
            found.add(table)
    return found


async def _with_its_schema(path: Path) -> None:
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("plans") / "plan.sqlite3"
    asyncio.run(_with_its_schema(path))
    return path


def _plan(library: Path, statement: str, params: object) -> list[str]:
    plan = plan_of(library, statement, params)
    assert plan, f"the statement was not explained, so nothing is known of it: {statement}"
    return plan


def _params(asset_id: str | None) -> dict[str, object]:
    _where, bound = NO_FILTER.predicate()
    return {
        "viewer": "01ARZ3NDEKTSV4RRFFQ69G5FAV",
        "is_admin": 0,
        "asset_id": asset_id,
        "reveal": 0,
        "limit": 50,
        "offset": 0,
        "tag_id": None,
        "collection_id": None,
        "photo_set_id": None,
        "hidden_only": 0,
        "pinned_first": 1,
        **bound,
    }


def test_the_per_asset_check_never_walks_the_library(library: Path) -> None:
    where, _bound = NO_FILTER.predicate()
    statement = point_query(where)
    plan = _plan(library, statement, _params("01ARZ3NDEKTSV4RRFFQ69G5FAV"))
    walked = _scanned_library_tables(plan, statement)
    assert not walked, (
        "the per-asset permission check walks "
        + ", ".join(sorted(walked))
        + ": it is asking about ONE file and must seek it. See point_query in assets.py."
    )


def test_the_per_asset_check_seeks_the_asset_by_its_primary_key(library: Path) -> None:
    where, _bound = NO_FILTER.predicate()
    plan = _plan(library, point_query(where), _params("01ARZ3NDEKTSV4RRFFQ69G5FAV"))
    assert any(step.startswith("SEARCH a ") for step in plan), (
        "the per-asset check no longer seeks the asset by id. The usual cause is an id predicate "
        "written as `(:asset_id IS NULL OR a.id = :asset_id)`, which no index can answer."
    )


def test_the_page_walks_the_sort_index_and_materialises_nothing(library: Path) -> None:
    where, _bound = NO_FILTER.predicate()
    statement = assets_query(DEFAULT_SORT, where, arranged=False, counted=False)
    plan = _plan(library, statement, _params(None))
    walked = _scanned_library_tables(plan, statement)
    assert walked == {"assets"}, f"the page walks {sorted(walked)}; it should walk assets alone"
    names = _names_for(statement)
    for step in plan:
        if step.startswith("MATERIALIZE "):
            name = step.split()[1]
            assert names.get(name) is None, f"the page materialises {name} before paging"
        assert "AUTOMATIC" not in step or not any(
            step.startswith(f"SEARCH {alias} ") for alias in names
        ), f"the page builds an index over a library-sized table per query: {step}"


_ONE_ASSET_NAME = "_ONE_ASSET"

_BINDING = re.compile(r"\?(\d*)|:([A-Za-z_][A-Za-z0-9_]*)")


def _nothing_bound(statement: str) -> dict[str, None] | tuple[None, ...]:
    found = _BINDING.findall(statement)
    named = {name for _number, name in found if name}
    if named:
        return dict.fromkeys(named)
    numbers = [int(number) for number, _name in found if number]
    return (None,) * (max(numbers) if numbers else len(found))


def _plan_of(library: Path, statement: str) -> list[str]:
    return _plan(library, statement, _nothing_bound(statement))


def _declared() -> list[PointRead]:
    return sorted(registered_point_reads().values(), key=lambda read: read.name)


def test_a_point_read_of_two_texts_is_judged_by_both() -> None:
    both = [read.name for read in _declared() if texts_of(read.sql)[1]]
    assert "access.viewer_stats" in both
    assert "access.entity_count" in both


def test_something_is_actually_declared_a_point_read() -> None:
    assert _declared(), (
        "no statement is declared a point read, so the plan check below examines nothing. Either "
        "point_read has stopped being called, or the modules that call it are no longer imported."
    )


@pytest.fixture(scope="module")
def views(library: Path) -> dict[str, str]:
    with closing(sqlite3.connect(library)) as connection:
        rows = connection.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'view'")
        return {str(name): str(sql) for name, sql in rows}


def _walked_in_views(library: Path, statement: str, views: dict[str, str]) -> set[str]:
    text, read = statement, set[str]()
    while more := {name for name in views if re.search(rf"\b{name}\b", text)} - read:
        read |= more
        text = "\n".join([statement, *(views[name] for name in read)])
    if not read:
        return set()
    walked_from = rewound(library, statement, _nothing_bound(statement))
    return set(scanned(_plan_of(library, statement), text, walked_from))


_WALKED_ON_A_THREAD: dict[str, set[str]] = {}


@pytest.mark.parametrize("declared", _declared(), ids=lambda read: read.name)
def test_a_declared_point_read_never_walks_the_library(
    library: Path, views: dict[str, str], declared: PointRead
) -> None:
    on_the_loop, on_a_thread = texts_of(declared.sql)
    for text in (*on_the_loop, *on_a_thread):
        walked = _scanned_library_tables(_plan_of(library, text), text)
        walked |= _walked_in_views(library, text, views)
        if text in on_a_thread:
            assert walked >= _WALKED_ON_A_THREAD.get(declared.name, set()), "it no longer walks"
            walked -= _WALKED_ON_A_THREAD.get(declared.name, set())
        assert not walked, (
            f"the point read {declared.name!r} walks "
            + ", ".join(sorted(walked))
            + ": it runs on the event loop, so it must seek. Either narrow it or stop declaring "
            f"it one with point_read. The text that walks: {text}"
        )


_STORE = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "sift"
    / "kernel"
    / "access"
    / "repository"
    / "core.py"
)


def _called_in(function_name: str, source: str) -> set[str]:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and node.name == function_name:
            return {
                call.func.id
                for call in ast.walk(node)
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            }
    raise AssertionError(f"{function_name} is no longer in {_STORE.name}: this gate is stale")


def _module_level_call_for(name: str, source: str) -> set[str]:
    tree = ast.parse(source)
    for node in tree.body:
        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
            if isinstance(node, ast.AnnAssign)
            else []
        )
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            assert node.value is not None
            return {
                called.func.id
                for called in ast.walk(node.value)
                if isinstance(called, ast.Call) and isinstance(called.func, ast.Name)
            }
    raise AssertionError(f"{name} is no longer built at module level in {_STORE.name}")


def _names_read_in(function_name: str, source: str) -> set[str]:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and node.name == function_name:
            return {
                child.id
                for child in ast.walk(node)
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load)
            }
    raise AssertionError(f"{function_name} is no longer in {_STORE.name}: this gate is stale")


def test_the_per_asset_resolve_actually_uses_the_point_form() -> None:
    source = _STORE.read_text()
    built_with = _module_level_call_for(_ONE_ASSET_NAME, source)
    assert "point_query" in built_with, (
        f"{_ONE_ASSET_NAME} is no longer built with point_query. Every per-asset route "
        "(thumbnail, hover clip, scrub strip, vault write) goes through it, so this is the whole "
        "library being resolved per picture again."
    )
    assert "assets_query" not in built_with, (
        f"{_ONE_ASSET_NAME} is built from the grid's set-form statement to answer about ONE asset. "
        "That is the fault point_query exists to fix; see its docstring."
    )
    used = _names_read_in("_one", source)
    assert _ONE_ASSET_NAME in used, (
        f"_one no longer reads {_ONE_ASSET_NAME}, so whatever that constant is built from, the hot "
        "path is answering with something else."
    )
    assert "assets_query" not in _called_in("_one", source), (
        "_one is building the grid's set-form statement to answer about ONE asset."
    )
