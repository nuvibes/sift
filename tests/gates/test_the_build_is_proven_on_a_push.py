# SPDX-License-Identifier: AGPL-3.0-or-later
"""The hosted runs rebuild what a release is made of.

1. Every push and pull request builds the tunnel client with the Go release the manifest pins,
   from no cache, and asks what is due about the file that build made.
2. A changed lock file runs the release's own runtime and addon steps, and never a step that
   packs, signs or publishes.
3. The code scanner's lock, which Dependabot does not read, is looked at every week.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"

#: Lock files no installer is built from, each with what it locks.
NOT_IN_THE_INSTALLER = {
    "docs-site/package-lock.json": "the docs site",
    "scripts/tools/semgrep_pinned.py.lock": "the code scanner",
}


def _workflow(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    return loaded


def _steps(workflow: str, job: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = _workflow(workflow)["jobs"][job]["steps"]
    return found


def _place(steps: list[dict[str, Any]], words: str) -> int:
    (at,) = [n for n, step in enumerate(steps) if words in str(step.get("run", ""))]
    return at


def test_every_push_builds_the_tunnel_client_and_asks_about_that_file() -> None:
    steps = _steps("quick.yml", "tunnel-client")
    built = _place(steps, "scripts/vendor_build/wireproxy/build.py")
    asked = _place(steps, "scripts/check_tunnel_client.py")
    assert built < asked, "the check reads vendor/bin, which the build writes"
    assert "--skip-advisories" not in steps[asked]["run"], "a push asks about advisories"
    assert "--skip-upstream" in steps[asked]["run"], "a newer release would fail every push"
    assert not [step for step in steps if "if" in step or step.get("continue-on-error")]


def test_the_weekly_run_asks_whether_the_tunnel_client_has_a_newer_release() -> None:
    steps = _steps("advisories.yml", "python")
    said = steps[_place(steps, "scripts/check_tunnel_client.py")]["run"]
    assert "--skip-advisories" in said, "the weekly run has no built file to scan"
    assert "--skip-upstream" not in said, "nothing would ask about a newer release"


def test_the_tunnel_client_is_built_with_the_pinned_go_and_from_no_cache() -> None:
    built = json.loads((REPO / "scripts" / "vendor_manifest.json").read_text("utf-8"))["built"]
    (entry,) = [one for one in built if one["name"] == "wireproxy"]
    steps = _steps("quick.yml", "tunnel-client")
    (go,) = [step for step in steps if str(step.get("uses", "")).startswith("actions/setup-go@")]
    assert go["with"] == {"go-version": entry["go"].removeprefix("go"), "cache": False}
    used = [str(step.get("uses", "")) for step in steps]
    assert not [one for one in used if one.startswith("actions/cache") or "prepare-suite" in one]


def _compared() -> str:
    (step,) = [one for one in _steps("packages.yml", "locks") if one.get("id") == "compare"]
    return str(step["run"])


def test_every_lock_file_is_compared_or_says_why_not() -> None:
    held = {
        path.relative_to(REPO).as_posix()
        for pattern in ("uv.lock", "*/package-lock.json", "scripts/tools/*.lock")
        for path in REPO.glob(pattern)
    }
    compared = set(re.findall(r"[\w./-]+(?:\.lock|package-lock\.json)", _compared()))
    assert compared and not compared & set(NOT_IN_THE_INSTALLER)
    assert compared | set(NOT_IN_THE_INSTALLER) == held


def test_a_changed_lock_file_runs_the_releases_own_steps_and_nothing_that_ships() -> None:
    job = _workflow("packages.yml")["jobs"]["release-steps"]
    assert job["runs-on"] == "windows-latest"
    assert job["if"] == "${{ needs.locks.outputs.changed == 'true' }}"
    ran = [str(step["run"]) for step in job["steps"] if "run" in step]
    assert ran == ["uv run python scripts/release.py --packages-only"]


def test_a_push_to_main_is_never_cancelled_by_the_next() -> None:
    """The next push is compared with this one, so a cancelled run's lock file is never proven."""
    group = _workflow("packages.yml")["concurrency"]["group"]
    assert group == "packages-${{ github.event.pull_request.number || github.sha }}"


def _bash() -> str:
    """Git's bash on Windows, where the bare name can be the Linux subsystem's."""
    git = shutil.which("git")
    if sys.platform == "win32" and git is not None:
        for folder in Path(git).resolve().parents:
            if (folder / "bin" / "bash.exe").is_file():
                return str(folder / "bin" / "bash.exe")
    return shutil.which("bash") or pytest.fail("no bash to run the step with")


def _run_step(where: Path, script: str, **env: str) -> subprocess.CompletedProcess[str]:
    """One step's script, started as a hosted runner starts it."""
    (where / "step.sh").write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run(
        [_bash(), "--noprofile", "--norc", "-eo", "pipefail", "step.sh"],
        cwd=where,
        env={**os.environ, "GITHUB_OUTPUT": (where / "output").as_posix(), **env},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("touched", "base", "expected"),
    [
        ("uv.lock", "HEAD^", "true"),
        ("desktop/package-lock.json", "HEAD^", "true"),
        ("docs-site/package-lock.json", "HEAD^", "false"),
        ("README.md", "HEAD^", "false"),
        ("README.md", "", "true"),
        ("README.md", "0" * 40, "true"),
    ],
)
def test_the_comparison_answers_for_a_real_history(
    tmp_path: Path, touched: str, base: str, expected: str
) -> None:
    """Run as the workflow runs it. No base, or one git does not have, runs the steps."""

    def git(*args: str) -> None:
        named = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath="]
        subprocess.run(["git", *named, *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    for name in ("uv.lock", "desktop/package-lock.json", "docs-site/package-lock.json"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("one\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "one")
    (tmp_path / touched).write_text("two\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "two")

    done = _run_step(tmp_path, _compared(), BASE=base)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "output").read_text("utf-8").strip() == f"changed={expected}"


@pytest.mark.parametrize(
    ("said", "status", "passes"),
    [
        ("No lockfile changes detected", 0, True),
        ("Update example v1.0 -> v1.1", 0, False),
        ("Lockfile changes detected", 0, False),
        ("error: the index did not answer", 2, False),
    ],
)
def test_the_code_scanners_lock_is_looked_at_every_week(
    tmp_path: Path, said: str, status: int, passes: bool
) -> None:
    """uv answers on its error stream, and exits 0 with updates to take."""
    assert "\n  schedule:\n" in (WORKFLOWS / "advisories.yml").read_text(encoding="utf-8")
    steps = _steps("advisories.yml", "python")
    look = str(steps[_place(steps, "semgrep_pinned.py")]["run"])
    assert "--upgrade --dry-run" in look
    stand_in = f"uv() {{ echo 'Resolved 67 packages'; echo '{said}'; return {status}; }} >&2\n"
    done = _run_step(tmp_path, stand_in + look)
    assert said in done.stdout, done.stderr
    assert (done.returncode == 0) is passes


# --- the switch ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def release() -> ModuleType:
    scripts = REPO / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("_release_packages", scripts / "release.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _only_these_steps(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch, *steps: str
) -> list[str]:
    """Every step of a release refused but the ones named, which are written down as they run."""
    ran: list[str] = []
    monkeypatch.setattr(release.sys, "platform", "win32")
    for name in (
        "check_the_changelog", "check_the_tree", "check_the_notices", "check_the_suite", "build",
        "build_client", "build_runtime", "rebuild_addon", "build_shell", "pack", "write_manifest",
        "sign", "sign_what_is_built", "publish", "put_on_the_desktop", "prune_old_releases", "run",
    ):  # fmt: skip
        if name in steps:
            monkeypatch.setattr(release, name, lambda *_a, _n=name, **given: ran.append(_n))
        else:
            monkeypatch.setattr(release, name, lambda *_a, _n=name, **_k: pytest.fail(_n))
    return ran


def test_packages_only_runs_the_runtime_and_the_addon_and_stops(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = _only_these_steps(release, monkeypatch, "build_runtime", "rebuild_addon")
    assert release.main(["--packages-only"]) == 0
    assert ran == ["build_runtime", "rebuild_addon"]


def test_packages_only_fails_when_a_step_does(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(**_given: object) -> None:
        raise release.ReleaseFailed("a package linked for a newer C++ runtime")

    ran = _only_these_steps(release, monkeypatch, "rebuild_addon")
    monkeypatch.setattr(release, "build_runtime", broken)
    assert release.main(["--packages-only"]) == 1
    assert ran == []
    assert "a package linked for a newer C++ runtime" in capsys.readouterr().err


@pytest.mark.parametrize("other", ["--publish", "--no-sign", "--skip-vendor"])
def test_packages_only_goes_with_nothing_that_makes_an_installer(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    _only_these_steps(release, monkeypatch)
    with pytest.raises(SystemExit) as refused:
        release.main(["--packages-only", other])
    assert refused.value.code == 2


@pytest.mark.parametrize("by_contents", [True, False])
def test_only_packages_only_takes_a_wheel_another_compiler_made(
    release: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, by_contents: bool
) -> None:
    """A release installs the pinned wheel or stops; a missing one stops either way."""
    wheel = {"file": "wheels/one.whl", "sha256": "ab" * 32, "recipe": "x.bat", "package": "one"}
    ran: list[list[str]] = []
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.setattr(release, "run", lambda command, **_given: ran.append(command))
    monkeypatch.setattr(release, "_pinned_wheels", lambda: [wheel])
    monkeypatch.setattr(release.release_origin, "build_wheel", lambda *_a: tmp_path / "sift.whl")

    def install() -> None:
        release._install_the_locked_packages("uv", tmp_path / "env", wheels_by_contents=by_contents)

    with pytest.raises(release.ReleaseFailed, match="is missing"):
        install()
    built = tmp_path / "vendor" / "wheels" / "one.whl"
    built.parent.mkdir(parents=True)
    built.write_bytes(b"another compiler's")
    if by_contents:
        install()
        assert ran[-1][-1] == str(built)
    else:
        with pytest.raises(release.ReleaseFailed, match="is not the file"):
            install()
