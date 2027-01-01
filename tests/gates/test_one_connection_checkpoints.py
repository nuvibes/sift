# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import functools
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parents[2] / "src" / "sift"

CHECKPOINTER = ("kernel/db_upkeep.py", "LogUpkeep._checkpoint")
AUTOCHECKPOINT = ("kernel/db.py", "Database._set_up")
WRITER = ("kernel/db.py", "Database._open")

OTHER_FILES = {
    ("kernel/db_library.py", "execute_blocking"): "a library being made, before any start opens it",
    (
        "kernel/db_library.py",
        "held_open",
    ): "asks for the exclusive lock only, granted when nothing has it open",
    ("slices/backup/service.py", "drop_manifest"): "a restored file before it becomes a library",
    ("testing/statement_ledger.py", "named"): "the ledger's synthetic library, before its start",
    ("testing/statement_asks.py", "seed"): "the ledger's synthetic library, before its start",
    ("slices/backup/service.py", "BackupService._stamp"): "the snapshot this backup just made",
    ("slices/stash_migration/reader.py", "copy_in"): "Sift's own copy of another program's file",
    ("kernel/db_repair.py", "_rebuild"): "the repair's copy and rebuilt file, with Sift stopped",
    (
        "kernel/db_repair.py",
        "_write_ahead",
    ): "the rebuilt file, before it takes the library's place",
}

_OPENERS = {("sqlite3", "connect"), ("aiosqlite", "connect")}


@functools.cache
def _modules() -> dict[str, ast.Module]:
    found: dict[str, ast.Module] = {}
    for path in SRC.rglob("*.py"):
        if "tests" in path.parts:
            continue
        found[path.relative_to(SRC).as_posix()] = ast.parse(path.read_text(encoding="utf-8"))
    return found


def _enclosing(tree: ast.Module) -> dict[int, str]:
    names: dict[int, str] = {}

    def visit(node: ast.AST, where: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            inner = where
            if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                inner = [*where, child.name]
            if inner:
                names[id(child)] = ".".join(inner)
            visit(child, inner)

    visit(tree, [])
    return names


def _strings_with(word: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for module, tree in _modules().items():
        where = _enclosing(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and word in node.value.lower()
            ):
                found.append((module, where.get(id(node), "<module>")))
    return found


def _read_only(call: ast.Call) -> bool:
    if not call.args:
        return False
    first = call.args[0]
    if isinstance(first, ast.Call) and getattr(first.func, "id", None) == "_read_only_uri":
        return True
    text = ast.unparse(first)
    return "mode=ro" in text or text == "':memory:'"


def test_the_checkpoint_is_run_in_one_function_on_the_writer() -> None:
    sites = _strings_with("wal_checkpoint")
    assert sites, "no checkpoint at all: the log would grow without end"
    assert {site for site in sites} == {CHECKPOINTER}, (
        f"wal_checkpoint is named outside {CHECKPOINTER}: {sorted(set(sites))}. A second "
        "connection that checkpoints is the shape SQLite's write-ahead log reset bug needs."
    )
    module, name = CHECKPOINTER
    tree = _modules()[module]
    owner, function = name.split(".")
    body = next(
        node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == owner
    )
    checkpoint = next(
        node
        for node in body.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == function
    )
    assert "self._held_for_upkeep()" in ast.unparse(checkpoint), (
        "the checkpoint must run on the writer under its lock (`_held_for_upkeep`)"
    )


def test_a_commit_never_checkpoints() -> None:
    assert set(_strings_with("wal_autocheckpoint")) == {AUTOCHECKPOINT}
    module, _name = AUTOCHECKPOINT
    assert "PRAGMA wal_autocheckpoint=0" in (SRC / module).read_text(encoding="utf-8")


def test_every_connection_but_the_writer_is_read_only() -> None:
    writable: list[tuple[str, str]] = []
    for module, tree in _modules().items():
        where = _enclosing(tree)
        the_writers = {
            id(inner)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_JudgedWriter"
            for inner in ast.walk(node)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "_JudgedWriter":
                site = (module, where.get(id(node), "<module>"))
                assert site == WRITER, f"a writer opened outside {WRITER}: {site}"
                continue
            if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name):
                continue
            if (func.value.id, func.attr) not in _OPENERS or _read_only(node):
                continue
            site = (module, where.get(id(node), "<module>"))
            if id(node) in the_writers or site in OTHER_FILES:
                continue
            writable.append(site)
    assert not writable, (
        f"read-write connections outside the writer: {sorted(writable)}. Open it with "
        "`_read_only_uri` (mode=ro), or, for a file no open library uses, list it in OTHER_FILES."
    )


def test_every_listed_exception_is_still_there() -> None:
    modules = _modules()
    for module, name in OTHER_FILES:
        where = _enclosing(modules[module])
        assert any(
            where.get(id(node)) == name
            for node in ast.walk(modules[module])
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and (node.func.value.id, node.func.attr) in _OPENERS
        ), (module, name)
