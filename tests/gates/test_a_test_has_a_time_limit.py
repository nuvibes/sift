# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every test has a time limit, and the list of the files allowed longer cannot grow unseen.

A hung test with no limit holds its job until the job's own limit, an hour and more, and the job
then reads as cancelled with no test named.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]

#: Every other test's limit, in seconds.
DEFAULT = 300
#: No file's limit is longer than this.
CEILING = 1800
#: The limits a file may be given: about three times its slowest test on a hosted runner.
TIERS = (600, 900, 1800)
#: How much longer the slowest tests took on a hosted runner than on the desktop.
RUNNER_OVER_DESKTOP = 1.6

#: The files allowed longer, and a file's limit is every test's in it: the limit, then the seconds
#: its slowest test took on a hosted Windows runner and on a quiet desktop when the limit was set
#: (0 where that run did not time it).
LONGER: dict[str, tuple[int, int, int]] = {
    "src/sift/kernel/tests/test_access.py": (900, 0, 142),
    "src/sift/kernel/tests/test_access_column_scope.py": (600, 0, 123),
    "src/sift/kernel/tests/test_access_filters.py": (900, 0, 141),
    "src/sift/kernel/tests/test_access_folders.py": (1800, 461, 159),
    "src/sift/kernel/tests/test_jobs.py": (600, 120, 84),
    "src/sift/kernel/tests/test_visibility_filing_between_pages.py": (600, 77, 70),
    "src/sift/kernel/tests/test_visibility_granted_membership.py": (600, 122, 99),
    "src/sift/kernel/tests/test_visibility_moved_large.py": (900, 174, 147),
    "src/sift/kernel/tests/test_visibility_moved_told.py": (600, 87, 67),
    "src/sift/kernel/tests/test_visibility_owed_cards.py": (600, 22, 64),
    "src/sift/kernel/tests/test_visibility_owed_counts.py": (600, 45, 72),
    "src/sift/kernel/tests/test_visibility_refill.py": (1800, 544, 332),
    "src/sift/kernel/tests/test_visibility_withdrawn.py": (600, 81, 97),
    "src/sift/slices/people/tests/test_merge_shown_between_pages.py": (1800, 301, 101),
    "src/sift/slices/photo_sets/tests/test_deleted_in_pages.py": (600, 101, 53),
    "src/sift/slices/sharing/tests/test_sharing_filed.py": (600, 182, 107),
    "src/sift/testing/tests/test_statement_ledger.py": (600, 123, 54),
    "tests/gates/test_a_filtered_read_takes_every_filter_a_query_may_carry.py": (600, 28, 75),
    "tests/gates/test_authz_matrix.py": (600, 62, 64),
    "tests/gates/test_no_route_hands_a_guest_a_place.py": (600, 93, 83),
    "tests/gates/test_no_unreachable_service_work.py": (900, 234, 150),
    "tests/gates/test_settings_headings_reject.py": (600, 54, 96),
    "tests/gates/test_statement_ledger.py": (600, 177, 86),
}


def _settings() -> dict[str, object]:
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    found: dict[str, object] = project["tool"]["pytest"]["ini_options"]
    return found


def test_the_limit_is_set_and_the_plugin_that_keeps_it_is_loaded() -> None:
    assert _settings()["time_limit"] == str(DEFAULT)
    assert '"sift.testing.time_limit"' in (REPO / "conftest.py").read_text(encoding="utf-8")


def test_the_files_allowed_longer_are_these_and_no_others() -> None:
    lines = _settings()["time_limits"]
    assert isinstance(lines, list)
    listed = {line.rpartition(" ")[0]: int(line.rpartition(" ")[2]) for line in lines}
    assert len(listed) == len(lines), "a file is listed twice"
    assert listed == {path: limit for path, (limit, _, _) in LONGER.items()}, (
        "pyproject.toml's time_limits and LONGER here differ: a file is allowed longer only with "
        "its measured seconds beside it"
    )


def test_each_longer_limit_is_one_of_a_few_and_earned() -> None:
    for path, (limit, hosted, desktop) in LONGER.items():
        # A line for a file that is gone, or holds no test, is a longer limit waiting for a name.
        assert (REPO / path).is_file(), f"{path} is not there"
        text = (REPO / path).read_text(encoding="utf-8")
        assert re.search(r"^(?:async )?def test_", text, re.MULTILINE), f"{path} holds no test"
        assert limit in TIERS and DEFAULT < limit <= CEILING, path
        slowest = max(hosted, desktop * RUNNER_OVER_DESKTOP)
        assert slowest > 0, f"{path} was never timed"
        assert slowest * 3 > DEFAULT, f"{path} fits under the limit every test has"
        assert slowest * 2 <= limit, f"{path} is too close to its own limit"


def test_the_watchdog_has_one_owner() -> None:
    """It holds one timer a process: pytest's own settings for it would cancel this one's."""
    settings = _settings()
    assert "faulthandler_timeout" not in settings
    assert "faulthandler_exit_on_timeout" not in settings
