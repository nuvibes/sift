# SPDX-License-Identifier: AGPL-3.0-or-later
"""The end-to-end run can hear the application it is testing.

Sift logs to STDOUT (`kernel/log.py`), and Playwright forwards a web server's stdout only when
`webServer.stdout` is `pipe`, dropping it silently otherwise. And at INFO every request is a line,
so `e2e/serve.mjs` keeps the whole log in a file and prints what is no ordinary line of it: a
refusal stays visible and a request does not. Nothing else reads either, so both are pinned.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
CONFIG = FRONTEND / "playwright.config.ts"
SERVER = FRONTEND / "e2e" / "serve.mjs"


def test_the_run_is_handed_the_servers_stdout() -> None:
    """The run is handed the server's stdout."""
    source = CONFIG.read_text(encoding="utf-8")

    assert re.search(r"^\s*stdout:\s*'pipe'", source, re.MULTILINE), (
        "playwright.config.ts no longer pipes the web server's stdout. Sift logs to stdout and "
        "Playwright drops it by default, so every warning the application makes during a run "
        "would go nowhere, and a failure the server had already explained in one line would "
        "be chased blind."
    )


def test_the_whole_log_is_kept_and_the_run_prints_only_what_is_worth_reading() -> None:
    """Every line goes to the file; the run's output takes no `info` or `debug` line."""
    source = SERVER.read_text(encoding="utf-8")

    assert re.search(r"SIFT_LOG_LEVEL:\s*'INFO'", source), (
        "e2e/serve.mjs no longer starts the server at INFO, so the log kept beside the results "
        "holds no request, and a page that never got one of its files can't be explained."
    )
    assert re.search(
        r"kept\.write\(.*\);\s*if \(worthSaying\(line\)\) console\.log\(line\);", source
    ), (
        "e2e/serve.mjs no longer keeps every line of the server's log and prints only those "
        "`worthSaying` passes."
    )
    assert "!['info', 'debug'].includes(" in source, (
        "e2e/serve.mjs prints ordinary log lines: one for every HTTP request the suite makes, "
        "which buries the refusals the run is read for."
    )


def test_the_server_is_this_trees_own() -> None:
    """A linked worktree's `.venv` can belong to another tree, so this tree's source is put first."""
    source = SERVER.read_text(encoding="utf-8")

    assert re.search(r"PYTHONPATH:\s*\[join\(ROOT, 'src'\)", source), (
        "e2e/serve.mjs no longer puts its own src first on Python's path, so in a worktree the run "
        "can press another tree's server and client."
    )


def test_the_application_still_logs_where_the_pipe_is_pointed() -> None:
    """Sift still logs to stdout, the premise of both: on stderr the pipe would be unneeded."""
    log_setup = (
        Path(__file__).resolve().parents[2] / "src" / "sift" / "kernel" / "log.py"
    ).read_text(encoding="utf-8")

    assert "logging.StreamHandler(sys.stdout)" in log_setup, (
        "the application no longer logs to stdout, so the reasoning behind piping the web "
        "server's stdout in playwright.config.ts no longer holds. Re-read both."
    )
