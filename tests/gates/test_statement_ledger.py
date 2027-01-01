# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest

from sift.testing import statement_ledger as ledger

pytestmark = pytest.mark.gate


@pytest.fixture(scope="module")
def record() -> dict[str, Any]:
    recorded = ledger.read_record().get(ledger.version())
    if recorded is None:
        pytest.skip(
            f"the statement ledger has no record for SQLite {ledger.version()}: steps differ "
            "between versions, so write one on this version with "
            "`python scripts/statement_ledger.py --start` (the ledger workflow, "
            "run by hand) and commit it"
        )
    return dict(recorded)


_WALKED: dict[int, ledger.Walk] = {}


def _walk(size: int, factory: pytest.TempPathFactory) -> ledger.Walk:
    if size not in _WALKED:
        _WALKED[size] = ledger.walk(size, directory=factory.mktemp(f"ledger{size}"))
    return _WALKED[size]


def _walked(size: int, factory: pytest.TempPathFactory) -> dict[str, ledger.Seen]:
    return _walk(size, factory).seen


@pytest.fixture(scope="module")
def walks(tmp_path_factory: pytest.TempPathFactory) -> dict[int, dict[str, ledger.Seen]]:
    return {size: _walked(size, tmp_path_factory) for size in ledger.SIZES}


@pytest.fixture(scope="module")
def booted(tmp_path_factory: pytest.TempPathFactory) -> dict[int, dict[str, ledger.Seen]]:
    size = ledger.SIZES[0]
    return {size: _walked(size, tmp_path_factory)}


def test_a_guest_reads_by_id_a_file_they_are_shown(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    statuses = _walk(ledger.SIZES[0], tmp_path_factory).statuses
    by_id = [
        label
        for label in statuses
        if label.startswith("guest") and ("/api/assets/{id}" in label or "?asset=" in label)
    ]
    assert by_id
    assert {label: statuses[label] for label in by_id if statuses[label] != 200} == {}


def test_the_boot_walks_no_library_sized_table(
    record: dict[str, Any], booted: dict[int, dict[str, ledger.Seen]]
) -> None:
    problems = ledger.boot_scans(record, booted)
    assert not problems, "\n".join(problems)


def test_no_statement_costs_more_than_its_record(
    record: dict[str, Any], walks: dict[int, dict[str, ledger.Seen]]
) -> None:
    problems = ledger.rises(record, walks)
    assert not problems, "\n".join(problems)


def test_every_statement_is_in_the_record(
    record: dict[str, Any], walks: dict[int, dict[str, ledger.Seen]]
) -> None:
    problems = ledger.unrecorded(record, walks)
    assert not problems, "\n".join(problems)


def test_no_request_walks_a_library_sized_table(
    record: dict[str, Any], walks: dict[int, dict[str, ledger.Seen]]
) -> None:
    problems = ledger.scans(record, walks)
    assert not problems, "\n".join(problems)


def test_a_statement_priced_by_the_viewers_rows_costs_those_rows_not_the_library(
    record: dict[str, Any],
    walks: dict[int, dict[str, ledger.Seen]],
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    rowed = ledger.walk(
        ledger.SIZES[0],
        directory=tmp_path_factory.mktemp("ledger-rows"),
        viewer_rows=ledger.VIEWER_ROWS,
    ).seen
    problems = ledger.viewer_priced(record, walks, rowed)
    assert not problems, "\n".join(problems)


def test_a_request_costs_the_same_on_a_library_four_times_the_size(
    record: dict[str, Any], walks: dict[int, dict[str, ledger.Seen]]
) -> None:
    problems = ledger.growth(record, walks)
    assert not problems, "\n".join(problems)
