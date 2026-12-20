# SPDX-License-Identifier: AGPL-3.0-or-later
"""The advisory watch over the programs the installer ships, with OSV stood in for.

`scripts/check_shipped_advisories.py` asks the network, so nothing here does: OSV's batch answer is
made by each test. What is held: every shipped entry says how it is asked, an advisory against a
pinned version fails the run and names it, none passes, and an unanswered question is never a pass.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "scripts" / "vendor_manifest.json"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "_check_shipped_advisories_under_test", REPO / "scripts" / "check_shipped_advisories.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


watch = _load()

SMALL: dict[str, Any] = {
    "tools": [
        {
            "name": "downloader",
            "version": "2026.08.19",
            "advisories": {"ecosystem": "PyPI", "name": "downloader"},
            "inside": [
                {
                    "name": "requests",
                    "version": "2.34.2",
                    "source": "https://pypi.org/project/requests/",
                },
                {
                    "name": "zlib",
                    "version": "as built into it",
                    "source": "https://github.com/madler/zlib",
                },
            ],
        },
        {"name": "viewer", "version": "1.5.0", "advisories": {"not_asked": "no commit recorded"}},
    ],
    "built": [
        {
            "name": "tunnel",
            "version": "1.1.3",
            "go": "go1.27.0",
            "advisories": {"commit": "31a9a34498267d7fb8aeff05aba79d929b15eb39"},
            "known_findings": ["GO-2026-0001"],
            "inside": [
                {
                    "name": "Go standard library",
                    "version": "go1.27.0",
                    "source": "https://go.googlesource.com/go",
                },
                {
                    "name": "golang.org/x/net",
                    "version": "v0.57.0",
                    "source": "https://golang.org/x/net",
                },
                {
                    "name": "anyhow (Rust crate inside it)",
                    "version": "1.0.98",
                    "source": "https://static.crates.io/crates/anyhow/anyhow-1.0.98.crate",
                },
            ],
        }
    ],
}


class Osv:
    """OSV's batch endpoint, answering from a table of advisory ids keyed by package or commit."""

    def __init__(self, advisories: dict[str, list[str]] | None = None) -> None:
        self.advisories = advisories or {}
        self.asked: list[dict[str, Any]] = []

    def __call__(self, address: str, body: bytes) -> bytes:
        assert address == "https://api.osv.dev/v1/querybatch"
        queries = json.loads(body)["queries"]
        self.asked += queries
        results = []
        for query in queries:
            key = query.get("commit") or f"{query['package']['name']}@{query['version']}"
            ids = self.advisories.get(key, [])
            results.append(
                {"vulns": [{"id": one, "modified": "2026-12-01T00:00:00Z"} for one in ids]}
                if ids
                else {}
            )
        return json.dumps({"results": results}).encode("utf-8")


def _run(tmp_path: Path, osv: Any, manifest: dict[str, Any] = SMALL) -> int:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return int(watch.main(post=osv, manifest_path=path))


def test_every_entry_the_installer_ships_says_how_it_is_asked() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    asked = watch.asks(manifest)
    shipped = {
        str(one.get("name") or one.get("package"))
        for section in ("tools", "built", "libraries", "wheels")
        for one in manifest.get(section, [])
    } | {manifest["cpp_runtime"]["name"]}
    assert {one.component for one in asked if one.component == one.shipped_in} == shipped
    assert all(one.query is not None or one.reason for one in asked)


def test_an_advisory_against_a_pinned_version_fails_the_run_and_names_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    osv = Osv({"requests@2.34.2": ["GHSA-aaaa-bbbb-cccc"]})

    assert _run(tmp_path, osv) == 1
    said = capsys.readouterr().out
    assert "GHSA-aaaa-bbbb-cccc: requests 2.34.2, shipped in downloader" in said
    assert "not asked  downloader > zlib as built into it: its version is not recorded" in said
    assert "not asked  viewer > viewer 1.5.0: no commit recorded" in said


def test_nothing_reported_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    osv = Osv()

    assert _run(tmp_path, osv) == 0
    assert "no advisory names a pinned version (6 asked)" in capsys.readouterr().out


def test_each_question_carries_a_public_name_and_version_and_nothing_else(tmp_path: Path) -> None:
    osv = Osv()
    _run(tmp_path, osv)

    assert osv.asked == [
        {"package": {"ecosystem": "PyPI", "name": "downloader"}, "version": "2026.8.19"},
        {"package": {"ecosystem": "PyPI", "name": "requests"}, "version": "2.34.2"},
        {"commit": "31a9a34498267d7fb8aeff05aba79d929b15eb39"},
        {"package": {"ecosystem": "Go", "name": "stdlib"}, "version": "1.27.0"},
        {"package": {"ecosystem": "Go", "name": "golang.org/x/net"}, "version": "0.57.0"},
        {"package": {"ecosystem": "crates.io", "name": "anyhow"}, "version": "1.0.98"},
    ]


def test_an_advisory_already_judged_for_its_entry_does_not_fail_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    osv = Osv({"golang.org/x/net@0.57.0": ["GO-2026-0001"]})

    assert _run(tmp_path, osv) == 0
    assert "known      tunnel > golang.org/x/net v0.57.0" in capsys.readouterr().out


@pytest.mark.parametrize(
    "answer",
    [
        urllib.error.URLError("no route to host"),
        TimeoutError("timed out"),
        b"<html>a proxy sign-in page</html>",
        json.dumps({"results": []}).encode("utf-8"),
    ],
)
def test_an_unanswered_question_is_its_own_exit_and_never_a_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: Any
) -> None:
    def post(_address: str, _body: bytes) -> bytes:
        if isinstance(answer, Exception):
            raise answer
        return bytes(answer)

    assert _run(tmp_path, post) == 2
    assert "which is not a pass" in capsys.readouterr().out


def test_an_entry_that_does_not_say_how_it_is_asked_stops_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    unsaid = json.loads(json.dumps(SMALL))
    del unsaid["tools"][1]["advisories"]

    assert _run(tmp_path, Osv(), unsaid) == 3
    assert "viewer has no `advisories`" in capsys.readouterr().out
