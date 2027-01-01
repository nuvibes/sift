# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = [pytest.mark.integration, pytest.mark.regression]

STARTUP_FAILURE = 3

SECONDS_TO_END = 60

PLANTED = {
    "the schema": (
        "import sift.kernel.db as target\n"
        "async def refuse(self):\n"
        "    raise RuntimeError('planted: the schema did not apply')\n"
        "target.Database.initialize_schema = refuse\n"
    ),
    "the last step": (
        "import sift.wiring.lifespan as target\n"
        "def refuse():\n"
        "    raise RuntimeError('planted: the last step failed')\n"
        "target.retired_variables_in_use = refuse\n"
    ),
}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.mark.parametrize("where", sorted(PLANTED))
def test_a_start_that_fails_ends_the_process(tmp_path: Path, where: str) -> None:
    data = tmp_path / "data"
    variables = {
        **os.environ,
        "SIFT_DATA_DIR": str(data),
        "SIFT_CACHE_DIR": str(tmp_path / "cache"),
        "SIFT_HOST": "127.0.0.1",
        "SIFT_PORT": str(_free_port()),
        "SIFT_LOG_LEVEL": "WARNING",
        "SIFT_STOP_ON_STDIN_EOF": "true",
    }
    program = PLANTED[where] + textwrap.dedent(
        """
        import runpy
        runpy.run_module("sift.main", run_name="__main__")
        """
    )
    said = tmp_path / "server.log"
    with said.open("wb") as sink:
        process = subprocess.Popen(
            [sys.executable, "-W", "always::ResourceWarning", "-c", program],
            env=variables,
            stdin=subprocess.PIPE,
            stdout=sink,
            stderr=subprocess.STDOUT,
        )
    try:
        code = process.wait(timeout=SECONDS_TO_END)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=EVENTUALLY_SECONDS)
        pytest.fail(
            f"a failed start at {where} did not end the process:\n"
            + said.read_text(encoding="utf-8", errors="replace")
        )
    finally:
        if process.stdin is not None:
            process.stdin.close()
    log = said.read_text(encoding="utf-8", errors="replace")
    assert "planted:" in log, log
    assert code == STARTUP_FAILURE, log
    assert (data / "sift.sqlite3").exists(), log
    assert not (data / "sift.sqlite3-wal").exists(), log
    assert "deleted before being closed" not in log, log
