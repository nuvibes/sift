# SPDX-License-Identifier: AGPL-3.0-or-later
"""A capture in a test sees every line written, whichever tests ran before it.

Sift caches a logger's processors on its first use (`kernel.log`), and `structlog`'s
`capture_logs` swaps the ones configured now. After a second configuration a logger used before
it writes past the capture: a test asserting on its lines reads an empty list, and one asserting
on their absence passes on nothing. So no logger is cached while the suite runs.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import ModuleType
from typing import Any

import pytest
import structlog

from sift.kernel import log as log_module
from sift.kernel.log import get_logger, root_handed_back

_configure = structlog.configure


def _uncached(*args: Any, **kwargs: Any) -> None:
    _configure(*args, **{**kwargs, "cache_logger_on_first_use": False})


def no_logger_is_cached() -> None:
    """Have every configuration of the log in this process leave its loggers uncached, so each
    line asks for the processors in place as it is written."""
    structlog.configure = _uncached


@contextmanager
def log_handed_back() -> Iterator[None]:
    """The root logger's level and handlers, on the way out, as they were on the way in.

    A handler left behind writes to a capture that has closed, and every later line then prints a
    traceback: megabytes a test. Whether names are scrubbed is handed back too: a test that
    configured the log to show them would leave every later test's lines unscrubbed."""
    scrubbed = log_module._redact_personal
    try:
        with root_handed_back():
            yield
    finally:
        log_module._redact_personal = scrubbed


def uncached_log(monkeypatch: pytest.MonkeyPatch, module: ModuleType) -> None:
    """Replace `module.log` for the test with a logger nothing has used yet."""
    monkeypatch.setattr(module, "log", get_logger(module.__name__))
