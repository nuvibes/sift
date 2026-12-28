# SPDX-License-Identifier: AGPL-3.0-or-later
"""The browser run is dealt into shards, and no spec file is dropped or run twice.

Each shard runs on a machine of its own, with its own server and library. A spec file that no shard
lists would never run on a hosted machine, and nothing would say so.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest
import yaml

from sift.kernel.config import Settings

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


def test_each_worker_has_a_server_and_a_library_of_its_own() -> None:
    """Tests are dealt one at a time across workers, and two on one library write over each other."""
    frontend = REPO / "frontend"
    config = (frontend / "playwright.config.ts").read_text(encoding="utf-8")
    assert "Array.from({ length: WORKERS }, (_, slot) =>" in config
    assert "workers: WORKERS," in config
    server = (frontend / "e2e" / "serve.mjs").read_text(encoding="utf-8")
    # A server also listens where `outside_listener_port` says, so a worker's ports span both.
    listens = Settings.model_construct(port=5399, outside_port=0)
    each = listens.outside_listener_port - listens.port + 1
    assert f"SIFT_PORT: String(5399 + {each} * slot)" in server
    # The media area is named in one place and handed to the server, by its long name.
    assert "const browseRoot = process.env.E2E_MEDIA;" in server and "sift-e2e-media" not in server
    assert "env: { E2E_MEDIA: mediaOf(slot) }," in config
    assert (
        "`sift-e2e-${slot}-`" in server and "join(ROOT, 'frontend', 'e2e', '.media'" not in server
    )
    own = (frontend / "e2e" / "own.ts").read_text(encoding="utf-8")
    assert "export const FIRST_PORT = 5399;" in own and "process.env.TEST_PARALLEL_INDEX" in own
    assert f"export const PORTS_EACH = {each};" in own
    assert "FIRST_PORT + slot * PORTS_EACH" in own
    assert "join(realpathSync.native(base), 'sift-e2e-media')" in own
    assert "baseURL: ORIGIN," in (frontend / "e2e" / "test.ts").read_text(encoding="utf-8")


def test_a_browser_run_takes_away_what_its_worker_left_before(tmp_path: Path) -> None:
    """A server Playwright kills removes nothing, so its next one does: this worker's folders
    alone, and never the media area or another worker's."""
    kept = ["sift-e2e-1-other", "sift-e2e-media", "somebody-elses"]
    for name in ["sift-e2e-0-aaaaaa", "sift-e2e-0-bbbbbb", *kept]:
        (tmp_path / name / "data").mkdir(parents=True)
        (tmp_path / name / "data" / "sift.sqlite3").write_bytes(b"x")
    script = (REPO / "frontend" / "e2e" / "earlier.mjs").as_uri()
    node = shutil.which("node")
    assert node is not None
    subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            f"import {{ clearEarlier }} from {script!r};"
            "clearEarlier(process.argv[1], 0); clearEarlier(process.argv[1], 0);",
            str(tmp_path),
        ],
        check=True,
        timeout=120,
    )
    assert sorted(one.name for one in tmp_path.iterdir()) == kept
    server = (REPO / "frontend" / "e2e" / "serve.mjs").read_text(encoding="utf-8")
    assert "clearEarlier(base, slot);" in server
