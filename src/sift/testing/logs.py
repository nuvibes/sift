# SPDX-License-Identifier: AGPL-3.0-or-later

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
    structlog.configure = _uncached


@contextmanager
def log_handed_back() -> Iterator[None]:
    scrubbed = log_module._redact_personal
    try:
        with root_handed_back():
            yield
    finally:
        log_module._redact_personal = scrubbed


def uncached_log(monkeypatch: pytest.MonkeyPatch, module: ModuleType) -> None:
    monkeypatch.setattr(module, "log", get_logger(module.__name__))
