# SPDX-License-Identifier: AGPL-3.0-or-later
"""The browser run is dealt into shards, and no spec file is dropped or run twice.

Each shard runs on a machine of its own, with its own server and library. A spec file that no shard
lists would never run on a hosted machine, and nothing would say so.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
E2E = REPO / "frontend" / "e2e"
#: Run by `npm run visual` against a named server, never by the browser run.
APART_FROM_THE_RUN = {"visual.spec.ts"}
#: Both change the one library a shard has, so they are kept on different machines.
NEVER_TOGETHER = ("faces.spec.ts", "library.spec.ts")


def dealt() -> dict[str, list[str]]:
    found: dict[str, list[str]] = json.loads((E2E / "shards.json").read_text(encoding="utf-8"))
    return found


def test_every_spec_file_is_in_exactly_one_shard() -> None:
    listed = Counter(name for files in dealt().values() for name in files)
    on_disk = {path.name for path in E2E.glob("*.spec.ts")} - APART_FROM_THE_RUN
    assert {name for name, times in listed.items() if times > 1} == set(), "listed twice"
    assert on_disk - set(listed) == set(), "in no shard: add each to frontend/e2e/shards.json"
    assert set(listed) - on_disk == set(), "listed, and not a spec file"


def test_each_list_is_sorted_so_a_change_reads_as_one_line() -> None:
    for shard, files in dealt().items():
        assert files == sorted(files), shard


def test_the_two_that_change_the_library_are_apart() -> None:
    homes = {shard for shard, files in dealt().items() if set(files) & set(NEVER_TOGETHER)}
    assert len(homes) == len(NEVER_TOGETHER)


def test_the_hosted_run_starts_every_shard_and_names_what_each_leaves() -> None:
    body = yaml.safe_load((REPO / ".github" / "workflows" / "browser.yml").read_text("utf-8"))
    job = body["jobs"]["e2e"]
    assert [str(shard) for shard in job["strategy"]["matrix"]["shard"]] == list(dealt())
    assert job["strategy"]["fail-fast"] is False
    assert job["env"]["E2E_SHARD"] == "${{ matrix.shard }}"
    names = [step["with"]["name"] for step in job["steps"] if "name" in step.get("with", {})]
    assert names == ["e2e-${{ matrix.shard }}", "browser-test-results-${{ matrix.shard }}"]


def test_the_run_reads_its_shard_from_the_same_file() -> None:
    config = (REPO / "frontend" / "playwright.config.ts").read_text(encoding="utf-8")
    assert "from './e2e/shards.json'" in config
    assert "process.env.E2E_SHARD" in config
    local = (REPO / "scripts" / "ci-local.sh").read_text(encoding="utf-8")
    assert "frontend/e2e/shards.json" in local and 'E2E_SHARD="$shard"' in local
