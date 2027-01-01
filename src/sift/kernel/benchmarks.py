# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer

COMPONENT = "benchmarks"
VERSION = 3


async def initialize_benchmarks(connection: Connection, on_disk: int) -> None:
    del connection, on_disk


register_schema_initializer(COMPONENT, VERSION, initialize_benchmarks, baseline=3)
