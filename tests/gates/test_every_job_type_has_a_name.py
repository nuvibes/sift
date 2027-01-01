# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.jobs.worker_pool import registered_job_names
from sift.main import create_app

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"


def unnamed_registrations(source: str) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        called = node.func.id if isinstance(node.func, ast.Name) else None
        if isinstance(node.func, ast.Attribute):
            called = node.func.attr
        if called != "register_handler":
            continue
        if not any(keyword.arg == "name" for keyword in node.keywords):
            lines.append(node.lineno)
    return lines


def unreadable_names(names: dict[str, str]) -> list[str]:
    return sorted(
        f"{job_type}: {name!r}"
        for job_type, name in names.items()
        if not name.strip()
        or name.strip() == job_type
        or "_" in name
        or not name.strip()[0].isupper()
    )


def shared_names(names: dict[str, str]) -> list[str]:
    claimed: dict[str, list[str]] = {}
    for job_type, name in names.items():
        claimed.setdefault(name.strip(), []).append(job_type)
    return sorted(
        f"{name!r}: {', '.join(sorted(types))}" for name, types in claimed.items() if len(types) > 1
    )


@pytest.mark.regression
def test_every_registration_in_the_source_passes_a_name() -> None:
    missing = [
        f"{path.relative_to(_SOURCE)}:{line}"
        for path in sorted(_SOURCE.rglob("*.py"))
        if "tests" not in path.parts
        for line in unnamed_registrations(path.read_text(encoding="utf-8"))
    ]
    assert not missing, "a job type is claimed with no name to show: " + ", ".join(missing)


@pytest.mark.regression
def test_every_type_the_started_application_claims_has_a_readable_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()):
            names = registered_job_names()
    finally:
        get_settings.cache_clear()

    assert names, "the started application claimed no job type at all"
    bad = unreadable_names(names)
    assert not bad, "these job types would show an id where a name belongs: " + ", ".join(bad)
    shared = shared_names(names)
    assert not shared, "these job types share a name the Type list cannot tell apart: " + "; ".join(
        shared
    )


def test_the_checks_see_a_planted_fault() -> None:
    planted = textwrap.dedent("""
        register_handler(SCAN, scan, name="Scanning folder")
        register_handler(PRUNE, prune)
        worker_pool.register_handler(ASK, ask, family=Family.OTHER)
    """)
    assert unnamed_registrations(planted) == [3, 4]
    assert unreadable_names(
        {
            "scan": "Scanning folder",
            "face_asked_only": "face_asked_only",
            "prune": "  ",
            "tidy": "tidy_names",
            "ask": "asking a stash-box",
        }
    ) == [
        "ask: 'asking a stash-box'",
        "face_asked_only: 'face_asked_only'",
        "prune: '  '",
        "tidy: 'tidy_names'",
    ]
    assert shared_names(
        {
            "generate": "Checking the library",
            "identify": "Checking the library ",
            "scan": "Scanning folder",
        }
    ) == ["'Checking the library': generate, identify"]
