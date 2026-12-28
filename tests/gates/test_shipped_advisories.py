# SPDX-License-Identifier: AGPL-3.0-or-later
"""The advisory watch over the programs the installer ships, with OSV stood in for.

`scripts/check_shipped_advisories.py` asks the network, so nothing here does: OSV's batch answer is
made by each test. What is held: every shipped entry says how it is asked, an advisory against a
pinned version fails the run and names it, none passes, and an unanswered question is never a pass.
An advisory passes only by a line of the record, for the version that line names, while OSV still
reports it.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import urllib.error
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "scripts" / "vendor_manifest.json"
RECORD = REPO / "scripts" / "shipped_advisories_accounted.tsv"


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


#: A line of the record for the advisory the tests give `golang.org/x/net`.
JUDGED = (
    "GO-2026-0001",
    "tunnel > golang.org/x/net",
    "v0.57.0",
    "the part is never called",
    "a newer pin",
)


def _run(
    tmp_path: Path,
    osv: Any,
    manifest: dict[str, Any] = SMALL,
    record: tuple[tuple[str, ...], ...] | str = (),
) -> int:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    lines = record if isinstance(record, str) else "".join("\t".join(one) + "\n" for one in record)
    judged = tmp_path / "accounted.tsv"
    judged.write_text("# what was judged\n" + lines, encoding="utf-8")
    return int(watch.main(post=osv, manifest_path=path, accounted_path=judged))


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


def test_an_advisory_the_record_passes_for_that_version_does_not_fail_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    osv = Osv({"golang.org/x/net@0.57.0": ["GO-2026-0001"]})

    assert _run(tmp_path, osv, record=(JUDGED,)) == 0
    assert "known      tunnel > golang.org/x/net v0.57.0" in capsys.readouterr().out


def test_a_line_passes_only_the_version_it_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The pin moved on from the version judged: the advisory is new again, and the line is dead."""
    osv = Osv({"golang.org/x/net@0.57.0": ["GO-2026-0001"]})
    older = (JUDGED[0], JUDGED[1], "v0.56.0", *JUDGED[3:])

    assert _run(tmp_path, osv, record=(older,)) == 1
    said = capsys.readouterr().out
    assert "GO-2026-0001: golang.org/x/net v0.57.0, shipped in tunnel" in said
    assert (
        "GO-2026-0001: recorded for tunnel > golang.org/x/net v0.56.0, "
        "is not asked about at that version now: judge it again or delete its line"
    ) in said


def test_a_line_passes_only_the_thing_it_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The same id and the same version number, recorded for something else."""
    osv = Osv({"requests@2.34.2": ["GO-2026-0001"]})
    elsewhere = (JUDGED[0], JUDGED[1], "2.34.2", *JUDGED[3:])

    assert _run(tmp_path, osv, record=(elsewhere,)) == 1
    assert "GO-2026-0001: requests 2.34.2, shipped in downloader" in capsys.readouterr().out


def test_a_line_osv_no_longer_reports_fails_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, Osv(), record=(JUDGED,)) == 1
    assert (
        "GO-2026-0001: recorded for tunnel > golang.org/x/net v0.57.0, "
        "is no longer reported: delete its line"
    ) in capsys.readouterr().out


def test_a_line_for_something_that_cannot_be_asked_fails_the_run(tmp_path: Path) -> None:
    unasked = ("GHSA-aaaa-bbbb-cccc", "viewer > viewer", "1.5.0", "never called", "a newer pin")

    assert _run(tmp_path, Osv(), record=(unasked,)) == 1


@pytest.mark.parametrize(
    "line",
    [
        "GO-2026-0001\ttunnel > golang.org/x/net\tv0.57.0\tnever called\n",
        "GO-2026-0001\ttunnel > golang.org/x/net\tv0.57.0\t \ta newer pin\n",
        "GO-2026-0001 tunnel > golang.org/x/net v0.57.0 never called, until a newer pin\n",
    ],
)
def test_a_line_without_its_five_columns_stops_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], line: str
) -> None:
    osv = Osv({"golang.org/x/net@0.57.0": ["GO-2026-0001"]})

    assert _run(tmp_path, osv, record=line) == 3
    assert "accounted.tsv line 2 is not an id" in capsys.readouterr().out
    assert osv.asked == []


def test_a_record_that_is_not_there_stops_the_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(SMALL), encoding="utf-8")

    code = watch.main(post=Osv(), manifest_path=path, accounted_path=tmp_path / "none.tsv")

    assert code == 3
    assert "none.tsv cannot be read" in capsys.readouterr().out


def test_a_library_that_says_how_it_is_asked_is_asked_that_way(tmp_path: Path) -> None:
    """Its source names the code's home, which is not the index OSV files it under."""
    inside = {
        "name": "Brotli",
        "version": "1.2.1",
        "source": "https://github.com/google/brotli",
    }
    said = {"advisories": {"ecosystem": "PyPI", "name": "brotli"}}
    asked = []
    for library in (inside, inside | said):
        manifest = {"tools": [SMALL["tools"][1] | {"inside": [library]}]}
        osv = Osv({"brotli@1.2.1": ["GHSA-aaaa-bbbb-cccc"]})
        asked.append((_run(tmp_path, osv, manifest), osv.asked))

    assert asked[0] == (0, [])
    assert asked[1] == (
        1,
        [{"package": {"ecosystem": "PyPI", "name": "brotli"}, "version": "1.2.1"}],
    )


def test_both_downloaders_ask_about_the_brotli_inside_them() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    brotli = [one for one in watch.asks(manifest) if one.component == "Brotli"]

    assert {one.shipped_in for one in brotli} == {"yt-dlp", "gallery-dl"}
    assert all(one.shown == "PyPI brotli" for one in brotli)


def test_every_line_of_the_record_names_a_pinned_version_with_why_and_what_ends_it() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    pinned = {(one.what, one.version) for one in watch.asks(manifest) if one.query is not None}
    lines = watch.accounted(RECORD)

    for line in lines:
        assert re.fullmatch(r"[A-Z][A-Za-z0-9-]+", line.ident), line.ident
        assert (line.what, line.version) in pinned, line.ident
        assert len(line.why) > 40 and len(line.until) > 20, line.ident
    assert len({(line.ident, line.what, line.version) for line in lines}) == len(lines)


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
