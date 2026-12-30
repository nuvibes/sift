# SPDX-License-Identifier: AGPL-3.0-or-later
"""What only a failed try of a test reached counts for no coverage gate.

The hosted suite runs a failed test again, and coverage adds every try together, so lines no passing
try reaches would count as tested. What a failed setup, test or teardown reached is kept under a
context of its own instead, which `[tool.coverage.report]` in pyproject.toml leaves out.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest

#: The context `contexts` in pyproject.toml leaves out.
FAILED_TRY = "a failed try"


def pytest_configure(config: pytest.Config) -> None:
    measured = config.pluginmanager.getplugin("_cov")
    # Keeping the phases apart costs a write each, so only where a test may be run again.
    if config.getoption("reruns", None) and measured is not None:
        config.pluginmanager.register(_KeepsApart(measured), "failed-tries")


class _KeepsApart:
    def __init__(self, measured: Any) -> None:
        self._measured = measured
        self._data: Any = None

    def _coverage(self) -> Any:
        """The measurement this process takes, or None in one that only hands tests out."""
        controller = getattr(self._measured, "cov_controller", None)
        return getattr(controller, "cov", None)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self) -> Generator[None, object, object]:
        coverage = self._coverage()
        if coverage is not None:
            self._data = coverage.get_data()
            coverage.switch_context("")
        return (yield)

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        report = yield
        coverage = self._coverage()
        if coverage is not None:
            if report.failed:
                self._data.set_context(FAILED_TRY)
            # Hands over what the phase reached, under the context set, and starts the next.
            coverage.switch_context("")
        return report
