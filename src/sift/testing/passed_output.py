# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Generator

import pytest

_SPOKE = pytest.StashKey[bool]()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if call.when == "setup":
        item.stash[_SPOKE] = False
    if not report.passed or hasattr(report, "wasxfail"):
        item.stash[_SPOKE] = True
    if not item.stash[_SPOKE] and not set("PA") & set(item.config.option.reportchars):
        report.sections.clear()
    if call.when == "teardown":
        item._report_sections.clear()
    return report
