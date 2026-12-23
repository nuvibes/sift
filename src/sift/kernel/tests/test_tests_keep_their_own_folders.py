# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test never reaches the folders Sift uses by default."""

from __future__ import annotations

import os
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


@pytest.mark.parametrize("name", sorted(own_folders.default_folders()))
def test_a_database_in_a_default_folder_is_refused(name: str) -> None:
    assert Database.__init__.__name__ == "guarded"
    folder = own_folders.default_folders()[name]
    with pytest.raises(RuntimeError, match=name):
        Database(folder / "sift.sqlite3")


def test_a_database_in_a_folder_of_the_test_opens(tmp_path: Path) -> None:
    assert Database(tmp_path / "sift.sqlite3").path == tmp_path / "sift.sqlite3"
