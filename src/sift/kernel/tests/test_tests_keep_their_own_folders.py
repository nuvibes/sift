# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test never reaches the folders Sift uses by default."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.testing import own_folders


def test_every_default_folder_is_replaced_for_the_session() -> None:
    defaults = own_folders.default_folders()
    assert {"SIFT_DATA_DIR", "SIFT_CACHE_DIR"} <= set(defaults)
    settings = Settings()
    for name, folder in defaults.items():
        given = Path(os.environ[name])
        assert not own_folders.inside(given, folder), name
        assert getattr(settings, name.removeprefix("SIFT_").lower()) == given


def test_a_temporary_folder_nobody_names_a_place_for_goes_with_the_session(
    tmp_path: Path,
) -> None:
    """What a test makes and leaves is under the one folder the session removes when it ends;
    pytest's own, which keeps the last few runs to be looked at, is not."""
    made = Path(tempfile.mkdtemp())
    assert any(own_folders.inside(made, root) for root in own_folders._ROOTS)
    assert not any(own_folders.inside(tmp_path, root) for root in own_folders._ROOTS)
    assert not own_folders.inside(own_folders.EVERY_RUNS, made.parent)


@pytest.mark.parametrize("name", sorted(own_folders.default_folders()))
def test_a_database_in_a_default_folder_is_refused(name: str) -> None:
    assert Database.__init__.__name__ == "guarded"
    folder = own_folders.default_folders()[name]
    with pytest.raises(RuntimeError, match=name):
        Database(folder / "sift.sqlite3")


def test_a_database_in_a_folder_of_the_test_opens(tmp_path: Path) -> None:
    assert Database(tmp_path / "sift.sqlite3").path == tmp_path / "sift.sqlite3"


def test_a_folder_one_run_is_using_is_refused_to_a_second(tmp_path: Path) -> None:
    given = tmp_path / "base"
    first = own_folders.hold(given)
    try:
        with pytest.raises(pytest.UsageError, match="Another test run is using"):
            own_folders.hold(given)
        own_folders.hold(tmp_path / "another").close()
    finally:
        first.close()
    own_folders.hold(given).close()


def test_a_run_clears_only_what_a_run_cut_long_ago_left(tmp_path: Path) -> None:
    old, going, anothers = (
        tmp_path / name for name in ("sift-tests-old", "sift-tests-going", "somebody-elses")
    )
    now = 1_700_000_000.0
    for folder, age in ((old, 25 * 3600), (going, 3600), (anothers, 25 * 3600)):
        (folder / "temp").mkdir(parents=True)
        os.utime(folder, (now - age, now - age))

    own_folders.let_go_of_cut_runs(tmp_path, now)

    assert sorted(one.name for one in tmp_path.iterdir()) == [going.name, anothers.name]
