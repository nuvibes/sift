# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a passed test printed and logged is let go when the test ends.

The run keeps every report to its last line, and each phase's report repeats the text of the
phases before it. No summary shows a passed test's text unless `-rP` or `-rA` asks for it.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest

#: Set once a phase of the test did not pass: what its later phases said is then shown too.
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
