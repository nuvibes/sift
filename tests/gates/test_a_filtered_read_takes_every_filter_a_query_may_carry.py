# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every read that takes a filter answers under as many filters as one query may carry.

SQLite refuses a statement once its cursors pass `SQLITE_LIMIT_EXPR_DEPTH`, at most 1,000, where a
WITH names a table, and what a WITH names is written in again at every use. A filter written three
times into a statement is refused at a third of the filters.

Both halves are found, never listed: the functions that write a filter into a statement, by their
`where` in the source, each asked with every two of its other parameters' values; and the repository's
reads, by their `asset_filter`, each run for an admin and a guest at every order and column. The
first reaches what a small library never asks for; the second what a read puts together itself.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import itertools
import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

import sift
import sift.kernel.access.repository as repository
import sift.main  # (every feature's tables, which a read may name)
from sift.kernel.access import AllOf, AssetFilter, Not, Repository, Where
from sift.kernel.access.constraints import _ARITY, _SET_VALUED, ENTITY_FACETS, PREDICATES, Node
from sift.kernel.access.repository import assets
from sift.kernel.access.repository.asset_facets import CODED_FACETS, FACETS, SEARCHED_NAMES
from sift.kernel.access.repository.asset_orders import SORT_KEYS
from sift.kernel.access.repository.wall_loops import LoopsOf
from sift.kernel.access.repository.walls import ENTITY_SORT_KEYS
from sift.kernel.db import Database, HeldRead
from sift.kernel.db_functions import register
from sift.kernel.db_held import table_for
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import library
from sift.slices.search.filter_fields import MAX_TERMS
from sift.testing.fixtures import Actors, World

pytestmark = [pytest.mark.gate, pytest.mark.anyio]

#: What the engine is built with, and the most of it a read under every filter may need: the one
#: number of `test_every_statement_has_room_on_this_engine`.
CEILING = 1_000
MOST = 850

#: The conditions of the fullest search: every filter it may carry, and the three that are none of
#: them: a word, the username a wall is of, and the kinds of file a screen plays.
HELD = MAX_TERMS + 3

_WHOLE = re.compile(r"\s*(--[^\n]*\n\s*)*(SELECT|WITH|INSERT)\b")
_LIST = "SELECT asset_id AS id FROM asset_tags"

#: What a function that writes a filter in is asked with, by the names of its other parameters.
GIVEN: dict[str, Sequence[object]] = {
    "sort": sorted(SORT_KEYS),
    "drive": (assets.DRIVE_LIBRARY, *assets._DRIVES, None),
    "theirs": (None, True),
    "outer": (None, "1"),
    "lists": ((), (_LIST,)),
    **dict.fromkeys(
        ("arranged", "counted", "continued", "narrowed", "members", "started", "totals", "by_list"),
        (False, True),
    ),
    **dict.fromkeys(("total", "matched", "among", "before", "indexed", "short"), (False, True)),
    "plain": (None, "name_az"),
    "which": tuple(LoopsOf),
    "rows": ("1",),
    "start": (None,),
    "also": ("",),
    "joins": ("",),
    "value": ("a.media_type",),
    "label": ("",),
    "extra": ("",),
    "concealed": ("",),
    "arms": ([("", "a.media_type", "", "")] * 3,),
}

#: The functions that write a filter in and are not asked, each with why.
NOT_ASKED = {
    **dict.fromkeys(
        (
            "_shown_at",
            "_kept",
            "_filter_spliced",
            "_read_as",
            "_filtered",
            "_picked",
            "_position_in",
        ),
        "writes one part of a statement another here builds",
    ),
    **dict.fromkeys(("_word_side", "_theirs_first", "_narrowed"), "builds no statement"),
    "entity_facet_query": "every column of every wall is run below",
}


def _filter(
    kind: str, count: int, world: World, *, text: bool = False, plain: bool = False
) -> AssetFilter:
    """`count` filters of one kind, the last a word where `text`: each turned round, so it keeps
    every file, or `plain`, as the list of files it is."""
    values = 1 if kind in _SET_VALUED else _ARITY[kind]
    folders: dict[str, Any] = {}
    parts: list[Node]
    if kind == "folder":
        parts = [Not(Where(kind, (n,))) for n in range(count)]
        folders = {"folder_scope": ((world.other,),) * count}
    else:
        lists = [
            Where(kind, tuple("image" if kind == "media_type" else new_id() for _ in range(values)))
            for _ in range(count)
        ]
        parts = [*lists] if plain else [Not(one) for one in lists]
    if text:
        words = [*parts[1:], Where("text_match")]
        return AssetFilter(where=AllOf(tuple(words)), text="top", **folders)
    return AssetFilter(where=AllOf(tuple(parts)), **folders)


def _compiles(connection: sqlite3.Connection, sql: str, room: int) -> bool:
    connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, room)
    try:
        # nosemgrep: sift-no-string-built-sql (compiled, never run)
        connection.execute("EXPLAIN " + sql, defaultdict(lambda: None))
    except sqlite3.Error:
        return False
    return True


def _needs(connection: sqlite3.Connection, sql: str) -> int:
    """The least room a statement compiles in; one past the ceiling where the engine refuses it."""
    low, high = 1, CEILING + 1
    while low < high:
        middle = (low + high) // 2
        if _compiles(connection, sql, middle):
            high = middle
        else:
            low = middle + 1
    return low


def _heaviest(connection: sqlite3.Connection, world: World) -> str:
    """The kind of filter that takes the most room."""

    def fits(kind: str, room: int) -> bool:
        where, _ = _filter(kind, 8, world).predicate()
        return _compiles(connection, assets.assets_count_query(where), room)

    kinds = [
        kind
        for kind in PREDICATES
        # A word is asked beside the others.
        if kind not in ("text_match", "text_contains") and fits(kind, CEILING)
    ]
    low, high = 1, CEILING
    while low < high:
        room = (low + high) // 2
        if all(fits(kind, room) for kind in kinds):
            high = room
        else:
            low = room + 1
    return next(kind for kind in kinds if not fits(kind, low - 1))


def builders() -> dict[str, Callable[..., Any]]:
    """The functions of the repository that write a filter's `where` into a text."""
    found: dict[str, Callable[..., Any]] = {}
    for path in sorted(Path(next(iter(repository.__path__))).glob("*.py")):
        named = [
            one.name
            for one in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(one, ast.FunctionDef)
            and any(arg.arg == "where" for arg in (*one.args.args, *one.args.kwonlyargs))
        ]
        if named:
            module = importlib.import_module(f"{repository.__name__}.{path.stem}")
            found |= {name: getattr(module, name) for name in named}
    return found


def _asked(build: Callable[..., Any]) -> list[Mapping[str, object]]:
    """The first of each parameter, with every value of every two of them in turn."""
    wants = [one for one in inspect.signature(build).parameters if one != "where"]
    first = {one: GIVEN[one][0] for one in wants}
    ways: list[Mapping[str, object]] = [first]
    for one, other in itertools.combinations(wants, 2):
        ways += [first | {one: a, other: b} for a, b in itertools.product(GIVEN[one], GIVEN[other])]
    for one in wants:
        ways += [first | {one: value} for value in GIVEN[one]]
    return [way for n, way in enumerate(ways) if way not in ways[:n]]


def _uses(held: HeldRead) -> int:
    return len(re.findall(rf"\b{held.name}\b", held.read))


def _written(connection: sqlite3.Connection, built: object) -> list[str]:
    """The whole statements a builder's answer is run as."""
    if isinstance(built, HeldRead):
        assert _uses(built) > 1, "rows read once are not held: that is one statement"
        table_for(connection, built)
        return [built.fill, built.read]
    texts = built if isinstance(built, tuple) else (built,)
    return [one for one in texts if isinstance(one, str) and _WHOLE.match(one)]


async def test_a_statement_has_room_for_every_filter(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await library(temp_db, access, world, actors)
    connection = sqlite3.connect(temp_db.path, cached_statements=0)
    register(connection)
    refused: dict[str, tuple[int, Mapping[str, object]]] = {}
    asked = 0
    try:
        kind = _heaviest(connection, world)
        where, _ = _filter(kind, HELD, world).predicate()
        found = builders()
        assert NOT_ASKED.keys() <= found.keys(), "these write no filter any more"
        for name in found.keys() - NOT_ASKED.keys():
            build = found[name]
            unknown = inspect.signature(build).parameters.keys() - GIVEN.keys() - {"where"}
            assert not unknown, f"say in GIVEN what {name} is asked with, or in NOT_ASKED why not"
            for given in _asked(build):
                try:
                    plain, full = (build(where=one, **given) for one in ("1", where))
                except (ValueError, KeyError, TypeError):
                    # An order or a side it has no form for.
                    continue
                for bare, sql in zip(
                    _written(connection, plain), _written(connection, full), strict=True
                ):
                    # What it says of a refusal differs, so it is told by the bare one compiling.
                    if _compiles(connection, bare, CEILING):
                        asked += 1
                        if not _compiles(connection, sql, MOST):
                            most = (_needs(connection, sql), given)
                            refused[name] = max(refused.get(name, most), most, key=lambda x: x[0])
    finally:
        connection.close()
    assert asked > 500, "the functions that write a filter are no longer found"
    largest = sorted(refused.items(), key=lambda one: -one[1][0])[:3]
    told = [f"{name}: {room}, asked with {given}" for name, (room, given) in largest]
    assert not refused, (
        f"{len(refused)} need more than {MOST} of the engine's {CEILING} under {HELD} filters"
        f" of the kind `{kind}` (past {CEILING} a page answers 500). The three largest:\n  "
        + "\n  ".join(told)
        + "\nWrite the filter in once: each use of a table a WITH names writes it in again."
    )


#: The wall each entity facets read is of.
WALL_OF = {
    "tag_facets": "tag",
    "people_facets": "person",
    "site_facets": "site",
    "collection_facets": "collection",
    "photo_set_facets": "photo_set",
    "song_facets": "song",
}
#: The reads that take a filter and are given it by no wall, each with why.
NOT_RUN = {"word_matches": "reads a guest's words, and is run before every read given words"}


def _reads() -> dict[str, Callable[..., Any]]:
    """The repository's own reads that take a filter."""
    return {
        name: read
        for name, read in inspect.getmembers(Repository, inspect.isfunction)
        if not name.startswith("_") and "asset_filter" in inspect.signature(read).parameters
    }


def _ways(name: str, read: Callable[..., Any], asks: Mapping[str, object]) -> list[dict[str, Any]]:
    """What a read is run with: at every order it has or in every column, and each switch."""
    wants = inspect.signature(read).parameters
    needs = {one for one, how in wants.items() if how.default is inspect.Parameter.empty}
    unknown = needs - asks.keys() - {"self", "viewer", "asset_filter", "facet"}
    assert not unknown, f"say in `asks` what {name} is asked with: {unknown}"
    base = {one: asks[one] for one in needs & asks.keys()}
    ways = [dict(base)]
    if "facet" in wants:
        if name in WALL_OF:
            columns = sorted(ENTITY_FACETS[WALL_OF[name]])
        else:
            # A read of names is asked of a column with names, one of codes of a column of codes.
            named = SEARCHED_NAMES if "match" in needs else FACETS
            columns = sorted(CODED_FACETS if "among" in needs else named)
        ways = [base | {"facet": one} for one in columns]
    if "sort" in wants:
        files = wants["sort"].default in SORT_KEYS
        ways = [base | {"sort": one} for one in sorted(SORT_KEYS if files else ENTITY_SORT_KEYS)]
        if "pinned_first" in wants:
            ways += [one | {"pinned_first": True} for one in ways]
    switches = [one for one, how in wants.items() if how.default is False and one != "pinned_first"]
    return ways + [ways[0] | {one: True} for one in switches]


def _holding() -> set[str]:
    """The functions that ask for a held read."""
    found = set()
    for path in Path(sift.__file__).parent.rglob("*.py"):
        if "tests" in path.parts or "testing" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        if ".fetch_held(" not in source:
            continue
        for one in ast.walk(ast.parse(source)):
            if isinstance(one, ast.AsyncFunctionDef | ast.FunctionDef) and any(
                isinstance(call, ast.Attribute) and call.attr == "fetch_held"
                for call in ast.walk(one)
            ):
                found.add(one.name)
    return found


async def test_every_read_answers_under_every_filter(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run, not only compiled, with the room of every read connection lowered to `MOST`."""
    files = await library(temp_db, access, world, actors)
    connection = sqlite3.connect(temp_db.path, cached_statements=0)
    register(connection)
    kind = _heaviest(connection, world)
    connection.close()

    twice: dict[str, bool] = defaultdict(bool)
    fetch_held = temp_db.fetch_held

    async def kept(held: HeldRead, params: Any) -> Any:
        twice[sys._getframe(1).f_code.co_name] |= _uses(held) > 1
        return await fetch_held(held, params)

    monkeypatch.setattr(temp_db, "fetch_held", kept)
    read = temp_db.read

    @asynccontextmanager
    async def narrow() -> AsyncIterator[Any]:
        async with read() as reader:
            await reader._execute(reader._conn.setlimit, sqlite3.SQLITE_LIMIT_EXPR_DEPTH, MOST)  # type: ignore[no-untyped-call]
            yield reader

    monkeypatch.setattr(temp_db, "read", narrow)

    asks: dict[str, object] = {
        "asset_id": files[3],
        "facets": ("tags", "people", "sites", "collections", "photo_sets"),
        "match": "a",
        "among": ("Q248",),
        "names": {"leaf": (world.leaf,)},
        "at_most": 5,
        **{f"{one}_id": new_id() for one in ("collection", "photo_set", "person", "site")},
        **{f"{one}_id": new_id() for one in ("song", "tag", "username", "loop")},
    }
    refused: dict[str, str] = {}
    ran = 0
    reads = _reads()
    for name in reads.keys() - NOT_RUN.keys():
        shapes = [{"text": False}]
        if "words" in inspect.signature(reads[name]).parameters:
            shapes += [{"text": True}, {"text": True, "plain": True}]
        for viewer, way, shape in itertools.product(
            (actors.admin, actors.guest), _ways(name, reads[name], asks), shapes
        ):
            asked = _filter(kind, HELD, world, **shape)
            words = await access.word_matches(viewer, asked) if shape["text"] else None
            more = {} if words is None else {"words": words}
            try:
                await reads[name](access, viewer, asset_filter=asked, **way, **more)
            except sqlite3.Error as error:
                refused[f"{name} {way} {shape} {viewer.role}"] = str(error)
            else:
                ran += 1
    # The columns of a dimension's absence are read from what the files carrying it hold.
    for carried in ("has_tags", "has_sites", "has_collections", "has_photo_sets"):
        absent = AssetFilter(where=Not(Where(carried)))
        await access.facet_columns(actors.admin, ("tags", "people", "media"), asset_filter=absent)
    assert ran > 500, "the reads are no longer found"
    assert not refused, (
        f"{len(refused)} are refused under {HELD} filters of the kind `{kind}` with {MOST} of"
        " the engine's room, three of them:\n  "
        + "\n  ".join(f"{at}: {said}" for at, said in list(refused.items())[:3])
    )
    assert {name for name, more in twice.items() if more} == _holding(), (
        "rows are held only for a read that names them twice or more: any other is one statement"
    )
