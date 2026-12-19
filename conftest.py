# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registers the shared fixtures for the whole test session.

Slice tests live next to the slice they cover (`kernel/tests/`, `slices/<name>/tests/`), which
puts them out of reach of a conftest further up the tree. Registering it as a plugin here makes
one set of fixtures available everywhere, so a slice never has to grow its own copy.

The fixtures live in `sift.testing`, not `sift.tests`: it holds no tests, only the helpers the
tests are built from. A package named `tests` that contains none is a trap for the next reader.

`--outcomes DIR` writes what a run's tests did, for a workflow to list: those that failed, and
those that failed and then passed when `--reruns` ran them again.
"""

import uuid
from pathlib import Path

import pytest

pytest_plugins = ["sift.testing.fixtures", "sift.testing.bytes_compared"]


#: This session's tests that failed for good, and those run again after a failure, by node id.
_failed: set[str] = set()
_rerun: set[str] = set()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--outcomes",
        metavar="DIR",
        default=None,
        help="write the tests that failed, and those that passed only when run again, into DIR",
    )


def pytest_collectreport(report: pytest.CollectReport) -> None:
    if report.failed:
        _failed.add(report.nodeid)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.outcome == "rerun":
        _rerun.add(report.nodeid)
    elif report.failed:
        _failed.add(report.nodeid)


def pytest_sessionfinish(session: pytest.Session) -> None:
    """One pair of files a session, under a name of its own: several sessions share a folder.

    A parallel run's workers report to the session that started them, and only that one writes.
    """
    where = session.config.getoption("--outcomes")
    if not where or hasattr(session.config, "workerinput"):
        return
    folder = Path(where)
    folder.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex
    for kind, tests in (("failed", _failed), ("flaky", _rerun - _failed)):
        lines = "".join(f"{one}\n" for one in sorted(tests))
        (folder / f"{name}.{kind}").write_text(lines, encoding="utf-8")
