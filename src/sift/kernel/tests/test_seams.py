# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from types import ModuleType

import pytest

from sift.kernel import seams
from sift.kernel.db import Database
from sift.kernel.seams import DatabaseSeam

EXPECTED_SEAMS = {
    "RemovedMembersSeam",
    "MetadataSourceSeam",
    "DatabaseSeam",
    "DownloaderSeam",
    "DuplicatePairSeam",
    "FaceEvidenceSeam",
    "FilingSeam",
    "ForgetGoneSeam",
    "InferenceSeam",
    "LibraryWriteSeam",
    "PackSourceSeam",
    "PlaybackCacheSeam",
    "RecognitionSeam",
    "ReindexSeam",
    "SettingsSeam",
    "StillSeam",
    "StorageSeam",
    "SemanticSeam",
    "PhotoSetSeam",
    "DisagreementSeam",
    "SavedFilterSeam",
    "BoxPicturesSeam",
    "CreatorPicturesSeam",
    "UrlImporter",
    "FilterEngine",
    "Narrowed",
    "FileFacesSeam",
}


def _seam_modules() -> list[ModuleType]:
    modules = [seams]
    for info in pkgutil.iter_modules(seams.__path__, seams.__name__ + "."):
        modules.append(importlib.import_module(info.name))
    return modules


def _classes_defined_in(module: ModuleType) -> list[tuple[str, type]]:
    return [
        (name, obj)
        for name, obj in vars(module).items()
        if isinstance(obj, type) and obj.__module__ == module.__name__
    ]


def _is_protocol(cls: type) -> bool:
    return bool(getattr(cls, "_is_protocol", False))


@pytest.mark.regression
def test_no_seam_has_an_implementation_in_the_package() -> None:
    offenders = [
        f"{module.__name__}.{name}"
        for module in _seam_modules()
        for name, cls in _classes_defined_in(module)
        if not _is_protocol(cls)
    ]
    assert not offenders, f"seams/ must contain only Protocols, found implementations: {offenders}"


@pytest.mark.unit
def test_every_seam_is_present_and_no_others() -> None:
    defined = {
        name
        for module in _seam_modules()
        for name, cls in _classes_defined_in(module)
        if _is_protocol(cls)
    }
    assert defined == EXPECTED_SEAMS


@pytest.mark.unit
def test_every_seam_is_published() -> None:
    assert set(seams.__all__) == EXPECTED_SEAMS


@pytest.mark.unit
def test_the_real_database_satisfies_the_database_seam(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.sqlite3")

    seam: DatabaseSeam = db
    assert isinstance(seam, DatabaseSeam)


@pytest.mark.unit
def test_the_database_seam_does_not_expose_a_raw_connection() -> None:
    assert hasattr(DatabaseSeam, "execute")
    assert hasattr(DatabaseSeam, "fetch_all")
    assert not hasattr(DatabaseSeam, "write")
    assert not hasattr(DatabaseSeam, "read")
