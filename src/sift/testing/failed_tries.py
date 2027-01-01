# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from typing import Any

import pytest

FAILED_TRY = "a failed try"

_CONNECT = sqlite3.connect


def pytest_configure(config: pytest.Config) -> None:
    measured = config.pluginmanager.getplugin("_cov")
    if config.getoption("reruns", None) and measured is not None:
        config.pluginmanager.register(_KeepsApart(measured), "failed-tries")


class _KeepsApart:
    def __init__(self, measured: Any) -> None:
        self._measured = measured
        self._data: Any = None

    def _coverage(self) -> Any:
        controller = getattr(self._measured, "cov_controller", None)
        return getattr(controller, "cov", None)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self) -> Generator[None, object, object]:
        coverage = self._coverage()
        if coverage is not None:
            self._data = coverage.get_data()
            _hand_over(coverage)
        return (yield)

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        report = yield
        coverage = self._coverage()
        if coverage is not None:
            if report.failed:
                self._data.set_context(FAILED_TRY)
            _hand_over(coverage)
        return report


def _hand_over(coverage: Any) -> None:
    stood_in = sqlite3.connect
    sqlite3.connect = _CONNECT
    try:
        coverage.switch_context("")
    finally:
        sqlite3.connect = stood_in
