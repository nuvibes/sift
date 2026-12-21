# SPDX-License-Identifier: AGPL-3.0-or-later
"""The step counter counts a statement, never the schema read a connection's first one carries."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest

from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio


def _library(path: Path, tables: int) -> Path:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE things (id INTEGER PRIMARY KEY, name TEXT)")
    connection.executemany("INSERT INTO things (name) VALUES (?)", [(f"n{i}",) for i in range(50)])
    for index in range(tables):
        # nosemgrep: sift-no-string-built-sql
        connection.execute(f"CREATE TABLE more_{index} (id INTEGER PRIMARY KEY, held TEXT)")
    connection.commit()
    connection.close()
    return path


async def _first(path: Path) -> int:
    counted = Counted(path)
    try:
        await counted.fetch_all("SELECT name FROM things WHERE id > ?", (10,))
        return counted.steps
    finally:
        counted.connection.close()


async def test_a_first_statement_costs_the_same_however_large_the_schema(tmp_path: Path) -> None:
    small = await _first(_library(tmp_path / "small.sqlite3", 0))
    large = await _first(_library(tmp_path / "large.sqlite3", 300))
    assert small == large > 0


async def test_each_statement_is_counted_alone_and_in_all(tmp_path: Path) -> None:
    counted = Counted(_library(tmp_path / "one.sqlite3", 0))
    try:
        await counted.fetch_all("SELECT name FROM things")
        one = await counted.fetch_one("SELECT name FROM things WHERE id = ?", (3,))
    finally:
        counted.connection.close()
    assert one["name"] == "n2"
    assert counted.texts == ["SELECT name FROM things", "SELECT name FROM things WHERE id = ?"]
    assert counted.each[0] > counted.each[1] > 0
    assert counted.steps == sum(counted.each)


async def test_a_statement_on_the_connection_itself_is_counted_in_all(tmp_path: Path) -> None:
    counted = Counted(_library(tmp_path / "raw.sqlite3", 0))
    try:
        counted.connection.execute("SELECT name FROM things").fetchall()
    finally:
        counted.connection.close()
    assert counted.steps > 0
    assert counted.each == []
