# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from pathlib import Path

import pytest

pytest_plugins = [
    "sift.kernel.db_memory_counter",
    "sift.testing.own_folders",
    "sift.testing.own_children",
    "sift.testing.leaving_the_machine",
    "sift.testing.fixtures",
    "sift.testing.prepared_library",
    "sift.testing.prepared_steps",
    "sift.testing.opened_as_wanted",
    "sift.testing.calls_made_directly",
    "sift.testing.built_library",
    "sift.testing.bytes_compared",
    "sift.testing.passed_output",
    "sift.testing.time_limit",
    "sift.testing.failed_tries",
    "sift.testing.step_workers",
]


_failed: set[str] = set()
_rerun: set[str] = set()
_why: dict[str, str] = {}
_seconds: dict[str, float] = {}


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
    file = report.nodeid.partition("::")[0]
    _seconds[file] = _seconds.get(file, 0.0) + report.duration
    if report.outcome == "rerun":
        _rerun.add(report.nodeid)
        _why.setdefault(report.nodeid, report.longreprtext)
    elif report.failed:
        _failed.add(report.nodeid)


def pytest_sessionfinish(session: pytest.Session) -> None:
    where = session.config.getoption("--outcomes")
    if not where or hasattr(session.config, "workerinput"):
        return
    folder = Path(where)
    folder.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex
    for kind, tests in (("failed", _failed), ("flaky", _rerun - _failed)):
        lines = "".join(f"{one}\n" for one in sorted(tests))
        (folder / f"{name}.{kind}").write_text(lines, encoding="utf-8")
    said = "".join(f"== {one}\n{_why[one].rstrip()}\n\n" for one in sorted(_rerun - _failed))
    if said:
        (folder / f"{name}.why").write_text(said, encoding="utf-8")
    timed = "".join(f"{_seconds[one]:.1f}\t{one}\n" for one in sorted(_seconds))
    (folder / f"{name}.file-seconds").write_text(timed, encoding="utf-8")
