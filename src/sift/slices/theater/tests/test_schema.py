# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from pathlib import Path

from sift.kernel.db import Database
from sift.slices.theater import schema

_A_USER = "01HX0000000000000000000001"
_A_WALL = "01HX0000000000000000000002"


def test_a_second_boot_leaves_the_walls_alone(tmp_path: Path) -> None:
    async def run() -> list[str]:
        database = Database(tmp_path / "theater.db", readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                await connection.execute("CREATE TABLE users (id TEXT PRIMARY KEY)")
                await connection.execute("INSERT INTO users (id) VALUES (?)", (_A_USER,))
                await schema.initialize(connection, on_disk=0)
                await connection.execute(
                    "INSERT INTO theater_arrangements "
                    "(id, user_id, name, layout, created_at, updated_at) VALUES (?, ?, ?, ?, 0, 0)",
                    (_A_WALL, _A_USER, "Front room", "side_by_side"),
                )
                await schema.initialize(connection, on_disk=schema.VERSION)
            rows = await database.fetch_all("SELECT name FROM theater_arrangements")
            return [str(row["name"]) for row in rows]
        finally:
            await database.close()

    assert asyncio.run(run()) == ["Front room"]


_ARRANGEMENTS_7 = """
CREATE TABLE theater_arrangements (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, layout TEXT NOT NULL, created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL, shape TEXT, strip INTEGER NOT NULL DEFAULT 0,
  UNIQUE(user_id, name)
)
"""
_CELLS_7 = """
CREATE TABLE theater_cells (
  arrangement_id TEXT NOT NULL REFERENCES theater_arrangements(id) ON DELETE CASCADE,
  position INTEGER NOT NULL, source TEXT NOT NULL, media_kind TEXT NOT NULL,
  ordering TEXT NOT NULL, end_behaviour TEXT NOT NULL, timer_seconds INTEGER,
  volume INTEGER NOT NULL, sort TEXT, aspect TEXT, PRIMARY KEY (arrangement_id, position)
)
"""
_TWO_ACROSS = (
    '{"rows":1,"cols":2,"slots":[{"row":0,"col":0,"row_span":1,"col_span":1},'
    '{"row":0,"col":1,"row_span":1,"col_span":1}]}'
)


def test_the_step_to_8_keeps_one_cell_per_place_and_files_each_wall_under_its_grid(
    tmp_path: Path,
) -> None:
    walls = (
        ("w1", "center_stage", None, 5, 6),
        ("w2", "center_stage_two", _TWO_ACROSS, 5, 7),
        ("w3", "custom", _TWO_ACROSS, 1, 3),
        ("w4", "side_by_side", None, 0, 2),
        ("w5", "custom", "{not json", 2, 3),
    )

    async def run() -> tuple[list[tuple[str, str, int]], list[str]]:
        database = Database(tmp_path / "theater.db", readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                await connection.execute("CREATE TABLE users (id TEXT PRIMARY KEY)")
                await connection.execute("INSERT INTO users (id) VALUES (?)", (_A_USER,))
                await connection.execute(_ARRANGEMENTS_7)
                await connection.execute(_CELLS_7)
                for wall_id, layout, shape, strip, count in walls:
                    await connection.execute(
                        "INSERT INTO theater_arrangements (id, user_id, name, layout, created_at,"
                        " updated_at, shape, strip) VALUES (?, ?, ?, ?, 0, 0, ?, ?)",
                        (wall_id, _A_USER, wall_id, layout, shape, strip),
                    )
                    for position in range(count):
                        await connection.execute(
                            "INSERT INTO theater_cells (arrangement_id, position, source,"
                            " media_kind, ordering, end_behaviour, volume)"
                            " VALUES (?, ?, '', 'video_gif', 'shuffle', 'once', 100)",
                            (wall_id, position),
                        )
                await schema.initialize(connection, on_disk=7)
            rows = await database.fetch_all(
                "SELECT a.id, a.layout, COUNT(c.position) AS held FROM theater_arrangements a"
                " LEFT JOIN theater_cells c ON c.arrangement_id = a.id GROUP BY a.id ORDER BY a.id"
            )
            columns = await database.fetch_all(
                "SELECT name FROM pragma_table_info('theater_arrangements')"
            )
            return (
                [(str(row["id"]), str(row["layout"]), int(row["held"])) for row in rows],
                [str(row["name"]) for row in columns],
            )
        finally:
            await database.close()

    held, columns = asyncio.run(run())
    assert held == [
        ("w1", "single", 1),
        ("w2", "side_by_side", 2),
        ("w3", "custom", 2),
        ("w4", "side_by_side", 2),
        ("w5", "custom", 3),
    ]
    assert "strip" not in columns
