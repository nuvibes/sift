# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registers the shared fixtures for the whole test session.

Slice tests live next to the slice they cover (`kernel/tests/`, `slices/<name>/tests/`), which
puts them out of reach of a conftest further up the tree. Registering it as a plugin here makes
one set of fixtures available everywhere, so a slice never has to grow its own copy.

The fixtures live in `sift.testing`, not `sift.tests`: it holds no tests, only the helpers the
tests are built from. A package named `tests` that contains none is a trap for the next reader.

`--outcomes DIR` lists the tests that failed, and those `--reruns` passed with what they first said,
and how long each test file took.
"""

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
    # Every phase of every try: what the file cost the run, which is what a shard is dealt by.
    file = report.nodeid.partition("::")[0]
    _seconds[file] = _seconds.get(file, 0.0) + report.duration
    if report.outcome == "rerun":
        _rerun.add(report.nodeid)
        _why.setdefault(report.nodeid, report.longreprtext)
    elif report.failed:
        _failed.add(report.nodeid)


def pytest_sessionfinish(session: pytest.Session) -> None:
    """One set of files a session, under a name of its own: several sessions share a folder.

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
    said = "".join(f"== {one}\n{_why[one].rstrip()}\n\n" for one in sorted(_rerun - _failed))
    if said:
        (folder / f"{name}.why").write_text(said, encoding="utf-8")
    timed = "".join(f"{_seconds[one]:.1f}\t{one}\n" for one in sorted(_seconds))
    (folder / f"{name}.file-seconds").write_text(timed, encoding="utf-8")
