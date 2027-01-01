# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from pathlib import Path

from sift.kernel.db import Database

_SET_APP = (
    "INSERT INTO app_settings (key, value) VALUES (?, ?) "
    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
)


def set_app_setting(db_path: Path, key: str, value: str) -> None:

    async def run() -> None:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                await connection.execute(_SET_APP, (key, value))
        finally:
            await database.close()

    asyncio.run(run())
