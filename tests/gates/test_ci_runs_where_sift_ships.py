# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import importlib.util
import re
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
ACTIONS = REPO / ".github" / "actions"
SHARDS = REPO / ".github" / "scripts" / "shard_tests.py"
LOCAL = REPO / "scripts" / "ci-local.sh"

LINUX = "ubuntu-latest"
WINDOWS = "windows-latest"
HOSTED = frozenset({LINUX, WINDOWS})

PUBLIC_OR_DISPATCHED = (
    "github.event_name == 'workflow_dispatch' || !github.event.repository.private"
)


def workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml"))


def workflow(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded


def triggers(body: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = body.get("on", body.get(True, {}))
    return found


def all_jobs() -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path.name, name, job)
        for path in workflow_files()
        for name, job in workflow(path)["jobs"].items()
    ]


CALL = "./.github/workflows/"


def running_jobs() -> list[tuple[str, str, dict[str, Any]]]:
    return [found for found in all_jobs() if "uses" not in found[2]]


def called(job: dict[str, Any]) -> Path | None:
    if "uses" not in job:
        return None
    target = str(job["uses"])
    path = WORKFLOWS / target.removeprefix(CALL)
    assert target.startswith(CALL) and path.is_file(), f"{target} is no workflow of this repository"
    return path


def runners(job: dict[str, Any], name: str) -> set[str]:
    declared = job.get("runs-on")
    if isinstance(declared, str) and not declared.startswith("${{"):
        return {declared}
    if declared == "${{ matrix.os }}":
        listed = job.get("strategy", {}).get("matrix", {}).get("os")
        assert listed, f"{name} runs on ${{{{ matrix.os }}}} but declares no matrix.os"
        return set(listed)
    raise AssertionError(f"{name}: cannot tell what {declared!r} runs on. Teach this gate the form")


def steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for step in job.get("steps", []) if isinstance(step, dict)]


def composite_actions() -> list[Path]:
    return sorted(ACTIONS.glob("*/action.yml"))


def shard_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("shard_tests", SHARDS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_there_are_workflows_to_read() -> None:
    names = {path.name for path in workflow_files()}
    assert {"quick.yml", "suite.yml", "release-verify.yml"} <= names, names


def test_every_job_runs_on_a_hosted_runner() -> None:
    for file, name, job in running_jobs():
        declared = job.get("runs-on")
        assert isinstance(declared, str), f"{file}:{name} runs on {declared!r}, not a hosted label"
        assert runners(job, name) <= HOSTED, f"{file}:{name} runs on {runners(job, name)}"


def test_a_called_workflow_is_one_here_that_may_be_called() -> None:
    calls = [(file, name, job) for file, name, job in all_jobs() if called(job)]
    assert calls, "no job calls a workflow, so the readers of a call read nothing"
    for file, name, job in calls:
        path = called(job)
        assert path is not None
        body = workflow(path)
        assert "workflow_call" in triggers(body), f"{file}:{name} calls {path.name}, which refuses"
        for inner, one in body["jobs"].items():
            more = set(one["permissions"].items()) - set(job["permissions"].items())
            assert not more, f"{file}:{name} grants {path.name}:{inner} too little: {more}"


@pytest.mark.parametrize("uses", ["somebody/else/.github/workflows/x.yml@main", f"{CALL}no.yml"])
def test_a_call_that_leaves_this_repository_is_refused(uses: str) -> None:
    with pytest.raises(AssertionError, match="no workflow of this repository"):
        called({"uses": uses})


WINDOWS_JOBS = {
    ("quick.yml", "desktop"),
    *(("suite.yml", name) for name in ("ungated", "authz", "coverage", "shipped")),
    ("browser.yml", "e2e"),
    ("release-verify.yml", "verify"),
    ("release-verify.yml", "sbom"),
}


def test_what_ships_on_windows_is_checked_on_windows() -> None:
    found = {(file, name): runners(job, name) for file, name, job in running_jobs()}
    moved = sorted(key for key in WINDOWS_JOBS if found.get(key) != {WINDOWS})
    assert not moved, f"jobs that check what ships on Windows and run elsewhere: {moved}"


def test_the_release_check_runs_for_a_version_tag_only() -> None:
    fetcher = (REPO / "scripts" / "fetch_vendor.py").read_text(encoding="utf-8")
    assert "/releases/download/vendor-archives/" in fetcher, "the mirror's tag has moved"
    jobs = workflow(WORKFLOWS / "release-verify.yml")["jobs"]
    for name, job in jobs.items():
        assert (
            job.get("if") == "(github.event.release.tag_name || inputs.tag) != 'vendor-archives'"
        ), name


def test_a_matrix_never_cancels_its_siblings() -> None:
    for file, name, job in all_jobs():
        strategy = job.get("strategy")
        if not strategy or "matrix" not in strategy:
            continue
        assert strategy.get("fail-fast") is False, f"{file}:{name} has no `fail-fast: false`"


def declared_python() -> str:
    return (REPO / ".python-version").read_text(encoding="utf-8").strip()


def declared_node() -> str:
    return (REPO / ".nvmrc").read_text(encoding="utf-8").strip()


def test_the_shipping_interpreter_is_declared() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", declared_python()), (
        f".python-version reads {declared_python()!r}; it must be one exact version, because uv, "
        "the release script and the Windows build all read this one file, and the suite must run "
        "the SQLite the installer bundles"
    )


@pytest.mark.parametrize(
    "rel",
    [
        "scripts/release.py",
        "scripts/check_windows_wheels.py",
        *(path.relative_to(REPO).as_posix() for path in workflow_files()),
        *(path.relative_to(REPO).as_posix() for path in composite_actions()),
    ],
)
def test_the_shipping_interpreter_is_declared_only_once(rel: str) -> None:
    version = declared_python()
    body = (REPO / rel).read_text(encoding="utf-8")
    quoted = [f'"{version}"', f"'{version}'"]
    found = [form for form in quoted if form in body]
    assert not found, (
        f"{rel} writes the shipping interpreter out as {found[0]}. It is declared in "
        ".python-version, which uv reads by itself; a second copy drifts the first time one moves."
    )


def test_the_hosted_interpreter_is_the_pinned_build() -> None:
    pinned = (REPO / ".python-build").read_text(encoding="utf-8").strip()
    for path in [*workflow_files(), *composite_actions()]:
        assert pinned not in path.read_text(encoding="utf-8"), (
            f"{path.name} writes the build out; `.python-build` is the declaration"
        )

    action = workflow(ACTIONS / "python" / "action.yml")["runs"]
    lines = [line for step in steps(action) for line in str(step.get("run", "")).splitlines()]
    in_order = [
        'build="$(cat .python-build)"',
        'export UV_PYTHON_CPYTHON_BUILD="$build"',
        'echo "UV_PYTHON_CPYTHON_BUILD=$build" >> "$GITHUB_ENV"',
        "uv python install",
    ]
    assert [line for line in lines if line in in_order] == in_order
    assert any("sqlite3.sqlite_version" in line for line in lines), "the log names no SQLite"


def test_the_hosted_uv_is_one_that_offers_the_pinned_build() -> None:
    found = 0
    for path in [*workflow_files(), *composite_actions()]:
        body = workflow(path)
        jobs = body["jobs"].values() if "jobs" in body else [body["runs"]]
        for step in (step for job in jobs for step in steps(job)):
            if str(step.get("uses", "")).startswith("astral-sh/setup-uv@"):
                found += 1
                version = str((step.get("with") or {}).get("version", ""))
                assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"{path}: uv {version or 'latest'}"
    assert found, "nothing installs uv, so this reads nothing"


def test_node_is_declared_once() -> None:
    version = declared_node()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), f".nvmrc reads {version!r}, not a full version"

    for path in [*workflow_files(), *composite_actions()]:
        assert "node-version:" not in path.read_text(encoding="utf-8"), (
            f"{path.name} pins a Node version of its own; `.nvmrc` is the declaration and "
            "`node-version-file` reads it"
        )


POSIX_ONLY = {
    "/dev/stdin": "a Windows program reads it as a relative path off the current drive",
    "/dev/null": "no /dev at all",
    ".venv/bin/": "a virtualenv puts its programs in Scripts/ with an .exe there",
    "/tmp/": "RUNNER_TEMP is the portable name for it",  # noqa: S108
}


def test_no_step_that_runs_on_windows_names_a_posix_only_path() -> None:
    offences = []
    for _, name, job in running_jobs():
        if WINDOWS not in runners(job, name):
            continue
        for step in steps(job):
            body = str(step.get("run", "")) + str(step.get("env", ""))
            if step.get("if", "") and "Linux" in str(step["if"]):
                continue
            for path, why in POSIX_ONLY.items():
                if path in body:
                    offences.append(f"{name}: {path} ({why})")
    assert not offences, "steps that run on Windows name paths only Linux has: " + "; ".join(
        offences
    )


def test_there_is_at_least_one_composite_action_to_check() -> None:
    assert composite_actions(), "no composite actions found, so the rules below would prove nothing"


@pytest.mark.parametrize("action", composite_actions(), ids=lambda p: p.parent.name)
def test_every_composite_action_is_well_formed(action: Path) -> None:
    body = yaml.safe_load(action.read_text(encoding="utf-8"))
    where = f"{action.parent.name}/action.yml"

    assert body.get("name"), f"{where} has no name"
    assert body.get("description"), f"{where} has no description"
    assert body["runs"]["using"] == "composite", f"{where} is not a composite action"

    listed = body["runs"].get("steps")
    assert listed, f"{where} declares no steps"
    for index, step in enumerate(listed):
        assert "shell" in step or "uses" in step, (
            f"{where} step {index} runs a script with no `shell:`. A composite action does not "
            "inherit one, and the failure is at the moment somebody depends on it."
        )


@pytest.mark.parametrize("action", composite_actions(), ids=lambda p: p.parent.name)
def test_every_declared_input_is_used(action: Path) -> None:
    text = action.read_text(encoding="utf-8")
    body = yaml.safe_load(text)
    for name in body.get("inputs", {}):
        assert f"inputs.{name}" in text, (
            f"{action.parent.name}/action.yml declares the input {name!r} and never reads it"
        )


RUN_OUT_OF_BAND = {
    "check_gpu.py": "needs a graphics card and the downloaded models; run by hand on each kind",
    "check_loop_under_load.py": "a timing measurement under real load; a shared runner cannot host it",
    "check_tunnel_egress.py": "needs a real tunnel and the downloader tools; run out of band",
    "check_launch_survives_load.py": "a fork-family launch under a loaded pool; only fork can fail it",
}

CALLED_BY = {"check_copy.py": "check_docs.py"}

RUNNERS = (
    Path("scripts") / "ci-local.sh",
    Path(".pre-commit-config.yaml"),
)


def what_runs_checks() -> str:
    sources = [REPO / rel for rel in RUNNERS] + workflow_files()
    lines = "\n".join(path.read_text(encoding="utf-8") for path in sources).splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


NPM_GATES_RUN_IN_PARTS = {
    "gate:client-coverage": "the suite and the ratchet are separate steps in the build",
}


def test_every_npm_gate_is_run_by_something() -> None:
    import json

    wired = what_runs_checks()
    orphans = []
    for workspace in ("frontend", "desktop"):
        scripts = json.loads((REPO / workspace / "package.json").read_text(encoding="utf-8"))
        for name in scripts.get("scripts", {}):
            if not name.startswith("gate:"):
                continue
            if name in wired or name in NPM_GATES_RUN_IN_PARTS:
                continue
            orphans.append(f"{workspace}: npm run {name}")
    assert not orphans, "these gates are declared and run by nothing: " + "; ".join(orphans)


def test_a_gate_run_in_parts_really_is_run_in_parts() -> None:
    import json

    wired = what_runs_checks()
    scripts = json.loads((REPO / "frontend" / "package.json").read_text(encoding="utf-8"))[
        "scripts"
    ]
    for name in NPM_GATES_RUN_IN_PARTS:
        assert name in scripts, f"NPM_GATES_RUN_IN_PARTS names {name}, which is gone"
        for half in scripts[name].split("&&"):
            command = half.strip().removeprefix("npm run ").strip()
            assert command in wired, (
                f"{name} is excused because its halves run separately, and {command!r} does not"
            )


def test_every_check_script_is_run_by_something() -> None:
    wired = what_runs_checks()
    orphans = [
        found.name
        for found in sorted((REPO / "scripts").glob("check_*"))
        if CALLED_BY.get(found.name, found.name) not in wired and found.name not in RUN_OUT_OF_BAND
    ]
    assert not orphans, (
        "these checks are run by nothing: "
        + ", ".join(orphans)
        + ". Wire one in, or name it in RUN_OUT_OF_BAND with where it does belong."
    )


def test_a_check_another_calls_really_is_called() -> None:
    for name, caller in CALLED_BY.items():
        body = (REPO / "scripts" / caller).read_text(encoding="utf-8")
        assert f"\nimport {name.removesuffix('.py')}\n" in body, f"{caller} does not call {name}"


def test_the_weekly_run_asks_about_the_locked_packages_and_the_shipped_tools() -> None:
    body = workflow(WORKFLOWS / "advisories.yml")
    assert triggers(body).get("schedule"), "advisories.yml runs on no schedule"
    commands = "\n".join(
        str(step.get("run", "")) for job in body["jobs"].values() for step in steps(job)
    )
    for asked in ("pip-audit", "scripts/check_shipped_advisories.py"):
        assert asked in commands, f"the weekly run never runs {asked}"


def test_the_out_of_band_list_has_not_gone_stale() -> None:
    for name in RUN_OUT_OF_BAND:
        assert (REPO / "scripts" / name).is_file(), (
            f"RUN_OUT_OF_BAND excuses {name}, which is not there any more"
        )
        assert name not in what_runs_checks(), f"{name} is run: its excuse is untrue"


def test_every_test_file_is_in_exactly_one_shard() -> None:
    shards = shard_module()
    files = shards.collected_files()
    assert len(files) > 300, f"only {len(files)} test files found: the reader has stopped reading"
    for count in (1, 7, 12):
        parts = [shards.shard(files, index, count) for index in range(count)]
        placed = [name for part in parts for name in part]
        assert sorted(placed) == sorted(set(files) - set(shards.ALONE)), count
        assert all(parts), f"an empty shard of {count}"
    for name in shards.ALONE:
        assert name in files, f"ALONE names {name}, which is not a test file here"


def test_the_suite_finds_the_tools_that_ship_by_their_bare_names() -> None:
    action = (ACTIONS / "prepare-suite" / "action.yml").read_text(encoding="utf-8")
    assert 'echo "$GITHUB_WORKSPACE/vendor/bin" >> "$GITHUB_PATH"' in action


def test_no_step_hands_later_steps_a_variable_sift_refuses() -> None:
    for path in (*workflow_files(), *composite_actions()):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "GITHUB_ENV" in line:
                assert "SIFT_" not in line, f"{path.name}: {line.strip()}"


def test_a_shards_list_ends_each_line_with_a_bare_newline() -> None:
    for asked in (["0", "12"], ["--alone"]):
        said = subprocess.run(
            [sys.executable, str(SHARDS), *asked], capture_output=True, check=True
        ).stdout
        assert said.endswith(b".py\n") and b"\r" not in said, asked


@pytest.mark.parametrize("file", ["suite.yml", "browser.yml", "codeql.yml"])
def test_the_long_workflows_spend_nothing_while_private(file: str) -> None:

    for name, job in workflow(WORKFLOWS / file)["jobs"].items():
        condition = str(job.get("if", ""))
        gated = PUBLIC_OR_DISPATCHED in condition or "!github.event.repository.private" in condition
        by_hand = condition == "github.event_name == 'workflow_dispatch'"
        assert gated or by_hand, f"{file}:{name} runs on a private repository without being asked"


def crons(body: dict[str, Any]) -> list[str]:
    return [str(one["cron"]) for one in triggers(body).get("schedule") or []]


def nightly(cron: str) -> bool:
    return re.fullmatch(r"\d+ \d+ \* \* \*", cron) is not None


@pytest.mark.parametrize(
    "cron", ["17 3 * * 1", "17 3 * * 1-5", "17 3 * * 1,4", "17 3 */2 * *", "17 */6 * * *"]
)
def test_a_schedule_that_misses_a_day_or_repeats_in_one_is_not_nightly(cron: str) -> None:
    assert not nightly(cron) and nightly("17 3 * * *")


def test_the_whole_suite_is_owed_every_night() -> None:
    found = crons(workflow(WORKFLOWS / "suite.yml"))
    assert len(found) == 1 and nightly(found[0]), f"suite.yml is scheduled {found or 'never'}"


def test_the_browser_run_starts_every_night_and_by_hand() -> None:
    body = workflow(WORKFLOWS / "browser.yml")
    assert any(nightly(cron) for cron in crons(body)), f"browser.yml is scheduled {crons(body)}"
    assert "workflow_dispatch" in triggers(body), "browser.yml cannot be started by hand"


def test_the_suite_calls_the_browser_run_and_holds_no_copy_of_it() -> None:
    jobs = workflow(WORKFLOWS / "suite.yml")["jobs"]
    callers = [name for name, job in jobs.items() if called(job) == WORKFLOWS / "browser.yml"]
    assert callers == ["e2e"], f"the suite's jobs that call the browser run: {callers}"
    running = {file for file, script in run_scripts() if "npm run test:e2e" in script}
    assert running == {"browser.yml", "hunt.yml"}, f"the browser run is written in {running}"


def run_scripts() -> list[tuple[str, str]]:
    return [
        (file, str(step["run"]))
        for file, _, job in all_jobs()
        for step in steps(job)
        if "run" in step
    ]


NIGHT = "${{ github.event_name == 'schedule' && 'night-' || '' }}"


def test_a_night_and_a_suite_run_never_cancel_each_other() -> None:

    def group(file: str, started: str, event: str) -> str:
        found = str(workflow(WORKFLOWS / file)["concurrency"]["group"])
        found = found.replace(NIGHT, "night-" if event == "schedule" else "")
        for context, value in (("workflow", started), ("ref", "refs/heads/main")):
            found = found.replace(f"${{{{ github.{context} }}}}", value)
        assert "${{" not in found, f"{file}: cannot read the group {found!r}. Teach this the form"
        return found

    groups = [
        group(file, started, event)
        for file, started, event in (
            ("suite.yml", "suite", "push"),
            ("suite.yml", "suite", "schedule"),
            ("quick.yml", "suite", "push"),
            ("quick.yml", "suite", "schedule"),
            ("browser.yml", "suite", "push"),
            ("browser.yml", "suite", "schedule"),
            ("browser.yml", "browser", "schedule"),
        )
    ]
    assert len(set(groups)) == len(groups), f"runs that would cancel each other: {groups}"


def test_a_list_of_test_files_that_fails_to_be_read_stops_its_step() -> None:
    listing = [
        (file, name, str(step["run"]))
        for file, name, job in running_jobs()
        for step in steps(job)
        if "mapfile" in str(step.get("run", ""))
    ]
    assert listing, "no job reads a list of test files"
    for file, name, script in listing:
        assert "< <(" not in script, f"{file}:{name} reads its list from a command that may fail"
        assert "set -euo pipefail" in script, f"{file}:{name} goes on after a failed command"
        assert '[ "${#files[@]}" -gt 0 ]' in script, f"{file}:{name} may hand pytest no file"


def test_quick_runs_on_every_pull_request_and_is_never_gated() -> None:
    body = workflow(WORKFLOWS / "quick.yml")
    assert "pull_request" in triggers(body) and "workflow_call" in triggers(body)
    assert "push" not in triggers(body), (
        "quick starts beside the suite and competes for its runners"
    )
    for name, job in body["jobs"].items():
        assert "if" not in job, f"quick.yml:{name} can be skipped, and a skipped check reads green"


def test_a_push_runs_quick_inside_the_suite_and_nothing_waits_for_it() -> None:
    jobs = workflow(WORKFLOWS / "suite.yml")["jobs"]
    called = {name for name, job in jobs.items() if str(job.get("uses", "")).endswith("quick.yml")}
    assert called == {"quick"}, called
    assert jobs["quick"]["if"] == jobs["ungated"]["if"]
    for name in ("ungated", "authz", "coverage", "e2e", "shipped"):
        needs = jobs[name]["needs"]
        assert needs == ["chosen"], f"suite.yml:{name} waits for more than what to run"
    assert "quick" in jobs["whole"]["needs"], "a red in quick is not in the run's record"


def test_the_client_tests_are_sharded_and_their_reach_is_read_once_over_all_of_them() -> None:
    jobs = workflow(WORKFLOWS / "quick.yml")["jobs"]
    scripts = {
        name: " ".join(str(step.get("run", "")) for step in steps(job))
        for name, job in jobs.items()
    }
    running = {name for name, script in scripts.items() if "test:unit" in script}
    assert running == {"client-unit", "client-reach"}, running

    shard = '--shard="$(( ${{ strategy.job-index }} + 1 ))/${{ strategy.job-total }}"'
    assert shard in scripts["client-unit"], "a shard is not told its place by the matrix itself"
    assert "--reporter=blob" in scripts["client-unit"], "a shard keeps nothing to merge"

    reading = {name for name, script in scripts.items() if "check_client_coverage.js" in script}
    assert reading == {"client-reach"}, f"the ratchet is read in {reading}"
    assert jobs["client-reach"]["needs"] == "client-unit"
    assert "--merge-reports" in scripts["client-reach"], "the ratchet reads no merged report"


def _gate_pytest(text: str) -> list[str]:
    return re.findall(r"pytest tests/gates[^\n]*", text)


def test_the_local_default_is_what_quick_runs() -> None:
    local = LOCAL.read_text(encoding="utf-8")
    assert re.search(r'TARGET="\$\{1:-quick\}"', local), "ci-local.sh no longer defaults to quick"
    for name in ("--all", "run_quick", "job_gates"):
        assert name in local, f"ci-local.sh has no {name}"


def test_the_gate_tests_leave_out_the_same_files_in_both_runners() -> None:
    local = _gate_pytest(LOCAL.read_text(encoding="utf-8"))
    remote = _gate_pytest((WORKFLOWS / "quick.yml").read_text(encoding="utf-8"))
    assert local and remote, "one of the runners no longer runs tests/gates"

    def ignored(lines: list[str]) -> set[str]:
        return {found for line in lines for found in re.findall(r"--ignore=([^\s;]+)", line)}

    assert ignored(local) == ignored(remote), (ignored(local), ignored(remote))


def test_both_runners_run_the_same_tier_of_the_gates() -> None:
    local = _gate_pytest(LOCAL.read_text(encoding="utf-8"))
    remote = _gate_pytest((WORKFLOWS / "quick.yml").read_text(encoding="utf-8"))

    def selected(lines: list[str]) -> set[str]:
        return {found for line in lines for found in re.findall(r"-m (\w+)", line)}

    assert selected(local) == selected(remote) == {"unit"}, (selected(local), selected(remote))


def test_quick_reads_the_windows_branches() -> None:
    for path in (WORKFLOWS / "quick.yml", LOCAL):
        assert "mypy --platform win32" in path.read_text(encoding="utf-8"), path.name


GATES = REPO / "tests" / "gates"

WHOLE_RUN_ONLY: dict[str, str] = {
    "test_a_bulk_route_takes_a_whole_selection.py": "imports the whole application, about 9 s",
    "test_a_guests_screen_never_reads_an_admins_route.py": "reads every call of the client, about 20 s",
    "test_an_ordinary_test_starts_on_a_prepared_library.py": "starts the application three times",
    "test_every_statement_has_room_on_this_engine.py": "builds a library and compiles every statement",
    "test_a_write_that_walks_the_library_is_known.py": "builds a library and plans every write",
    "test_a_filtered_read_takes_every_filter_a_query_may_carry.py": "builds a library and runs every filtered read",
    "test_a_panels_room_does_not_grow_with_its_filters.py": "builds a library and asks the panel under every filter",
    "test_a_guest_never_reads_an_admins_notes.py": "builds a library and asks every route",
    "test_outside_reads_no_disk_path.py": "builds a library and asks every read of it from outside",
    "test_not_yours_is_the_same_404.py": "builds the application and asks its routes as a guest",
    "test_a_cover_write_answers_with_the_row.py": "builds the application",
    "test_a_guest_is_told_no_name_off_what_was_not_shared.py": "asks every read of a built library",
    "test_live_writes.py": "builds a library and its services for every write kind",
    "test_statement_ledger.py": "builds two libraries and walks every screen, about a minute",
    "test_a_statement_no_walk_runs_is_known.py": "builds a library and plans every statement",
    "test_every_undeclared_pointer_is_placed.py": "builds a library and deletes through its tables",
    "test_a_kept_filter_names_things_by_id.py": "builds a library and runs its schema steps",
    "test_a_new_library_is_built_without_alter.py": "builds a library",
    "test_reads_of_reordered_tables_are_by_name.py": "builds a library from every kept release",
    "test_a_point_read_is_not_a_library_read.py": "opens a database",
    "test_a_refusal_takes_back_what_it_filed.py": "builds a library from every component",
    "test_a_site_reaches_the_same_files_everywhere.py": "opens a database",
    "test_authz_matrix.py": "every route put to every role; most of the gates' wall clock",
    "test_ci_budget_env.py": "starts a shell for every question",
    "test_commit_message_and_root_entries.py": "runs git over a planted repository",
    "test_diagnostics_conformance.py": "boots the application",
    "test_every_count_hides_what_the_vault_hides.py": "boots the application over a library",
    "test_every_route_is_reachable.py": "builds the application",
    "test_every_store_lets_go.py": "opens databases",
    "test_every_trigger_compiles_on_this_engine.py": "opens a database",
    "test_every_write_records_an_event.py": "four walks of every write in the tree, seconds each",
    "test_gates.py": "runs git, the secret scanner and the code scanner",
    "test_history_names_what_it_knows.py": "opens a database",
    "test_insights_says_what_it_can_prove.py": "boots the application over a library",
    "test_licenses.py": "starts the license checker as a process",
    "test_a_card_wall_is_laid_out_once.py": "starts node",
    "test_native_chrome.py": "starts node",
    "test_no_dead_css.py": "starts node",
    "test_no_dead_job_types.py": "boots the application",
    "test_no_setting_that_does_nothing.py": "builds the application",
    "test_no_thread_outlives_the_run.py": "opens a database and plants threads",
    "test_no_route_hides_another.py": "builds the application",
    "test_no_route_hands_a_guest_a_place.py": "boots the application and asks every route",
    "test_no_unreachable_service_work.py": "finds every service method's callers: most of a minute",
    "test_numeric_threads_are_pinned.py": "starts an interpreter for every proof",
    "test_one_page_ceiling.py": "builds the application",
    "test_queue_plans.py": "opens a database",
    "test_read_only_start.py": "builds the application on a damaged library and repairs it",
    "test_schema_shape_is_pinned.py": "opens a database",
    "test_settings_headings_reject.py": "starts node",
    "test_web_gates_reject.py": "starts node for every planted violation",
}


def gate_marks(path: Path) -> set[str]:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "pytestmark" for target in node.targets
        ):
            return {
                one.attr
                for one in ast.walk(node.value)
                if isinstance(one, ast.Attribute)
                and isinstance(one.value, ast.Attribute)
                and one.value.attr == "mark"
            }
    return set()


def test_every_gate_is_in_the_quick_tier_or_says_why_not() -> None:
    files = sorted(path.name for path in GATES.glob("test_*.py"))
    assert len(files) > 50, f"only {len(files)} gate files found; the reader has stopped reading"
    tier = {name for name in files if "unit" in gate_marks(GATES / name)}
    assert len(tier) > 50, (
        f"only {len(tier)} gates in the tier; the mark reader has stopped reading"
    )

    unplaced = [name for name in files if name not in tier and name not in WHOLE_RUN_ONLY]
    assert not unplaced, (
        "gate files neither marked `unit` (quick runs them on every push) nor named in "
        f"WHOLE_RUN_ONLY with what makes them wait for the whole run: {unplaced}"
    )
    both = sorted(tier & set(WHOLE_RUN_ONLY))
    assert not both, f"marked `unit` and named in WHOLE_RUN_ONLY; which is it: {both}"
    stale = sorted(set(WHOLE_RUN_ONLY) - set(files))
    assert not stale, f"WHOLE_RUN_ONLY names gate files that are not there: {stale}"


FORK_WITH_SECRETS = ("pull_request_target", "workflow_run")

SPLICED = re.compile(r"\$\{\{[^}]*\b(?:github\.event\.|github\.head_ref|inputs\.)")

WRITES = {
    ("codeql.yml", "analyze"): {"security-events"},
    ("docs.yml", "deploy"): {"pages", "id-token"},
}


def test_no_trigger_runs_a_fork_with_this_repositorys_secrets() -> None:
    for path in workflow_files():
        found = sorted(set(triggers(workflow(path))) & set(FORK_WITH_SECRETS))
        assert not found, f"{path.name} runs on {found}"


def test_a_workflow_a_pull_request_starts_names_no_secret() -> None:
    for path in workflow_files():
        if "pull_request" in triggers(workflow(path)):
            assert "secrets." not in path.read_text(encoding="utf-8"), path.name


def run_blocks() -> list[tuple[str, str]]:
    found = [
        (f"{file}:{name}", str(step["run"]))
        for file, name, job in all_jobs()
        for step in steps(job)
        if "run" in step
    ]
    for action in composite_actions():
        for step in yaml.safe_load(action.read_text(encoding="utf-8"))["runs"]["steps"]:
            if "run" in step:
                found.append((action.parent.name, str(step["run"])))
    return found


def test_no_script_splices_in_text_a_stranger_wrote() -> None:
    assert len(run_blocks()) > 30, "the reader has stopped finding the scripts"
    spliced = [where for where, script in run_blocks() if SPLICED.search(script)]
    assert not spliced, f"scripts that splice event text in rather than reading env: {spliced}"


def test_every_job_states_the_least_permissions_it_needs() -> None:
    for path in workflow_files():
        assert workflow(path).get("permissions") == {}, f"{path.name} grants a default"
    for file, name, job in all_jobs():
        granted = job.get("permissions")
        assert isinstance(granted, dict) and granted, f"{file}:{name} states no permissions"
        writes = {scope for scope, level in granted.items() if level == "write"}
        assert writes == WRITES.get((file, name), set()), f"{file}:{name} writes {writes}"


def test_every_job_has_a_time_limit_and_every_workflow_a_concurrency_group() -> None:
    for file, name, job in running_jobs():
        assert isinstance(job.get("timeout-minutes"), int), f"{file}:{name} has no time limit"
    for path in workflow_files():
        assert "group" in workflow(path).get("concurrency", {}), f"{path.name}: no concurrency"


def test_no_checkout_leaves_the_token_on_the_runner() -> None:
    checkouts = [
        (file, name, step)
        for file, name, job in all_jobs()
        for step in steps(job)
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert len(checkouts) > 5, "the reader has stopped finding the checkouts"
    for file, name, step in checkouts:
        assert (step.get("with") or {}).get("persist-credentials") is False, f"{file}:{name}"


def test_no_composite_action_reads_a_context_it_cannot_see() -> None:
    for path in composite_actions():
        text = path.read_text(encoding="utf-8")
        named = re.findall(r"\$\{\{\s*(vars|secrets)\.", text)
        assert not named, f"{path.parent.name} reads {sorted(set(named))}, which a composite cannot"


def test_the_docs_deploy_only_when_pages_takes_the_build() -> None:
    jobs = workflow(WORKFLOWS / "docs.yml")["jobs"]
    asked = next(step for step in steps(jobs["build"]) if step.get("id") == "pages")
    assert "::notice::" in asked["run"] and '"workflow"' in asked["run"]
    assert "refs/heads/main" in asked["if"] and "!= 'pull_request'" in asked["if"]
    assert jobs["deploy"]["if"] == "${{ needs.build.outputs.deploy == 'true' }}"


def test_dependabot_reads_every_lockfile() -> None:
    body = yaml.safe_load((REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    npm = {one["directory"] for one in body["updates"] if one["package-ecosystem"] == "npm"}
    locked = {f"/{path.parent.name}" for path in REPO.glob("*/package-lock.json")}
    assert locked and npm == locked, (npm, locked)
    assert any(one["package-ecosystem"] == "uv" for one in body["updates"])


LOCAL_JOBS_HOSTED = {
    "job_secrets": ("gitleaks_full_history.sh",),
    "job_hygiene": ("check_repo_hygiene.sh", "check_display_dashes.py", "actionlint"),
    "job_python_static": ("ruff check", "mypy --platform win32", "semgrep scan", "pip-audit"),
    "job_web": ("test:unit:coverage", "gate:structure", "npm audit --audit-level=high"),
    "job_desktop": ("npm run typecheck", "npm run gate:coverage", "npm run gate:audit"),
    "job_schema": ("dump_openapi.py",),
    "job_test": (
        "shard_tests.py --ungated",
        "shard_tests.py --alone",
        "test_properties.py",
        "coverage_gates.sh --shard",
    ),
    "job_e2e": ("npm run test:e2e",),
    "job_wheels": ("check_windows_wheels.py",),
    "job_sbom": ("check_licenses.py",),
    "job_shipped": ("check_ingress_corpus.py", "check_selftest.py"),
}


def test_the_hosted_workflows_reach_every_job_of_the_local_whole_run() -> None:
    local = LOCAL.read_text(encoding="utf-8")
    found = re.search(r"^run_default\(\) \{\n(.*?)^\}", local, re.S | re.M)
    assert found, "ci-local.sh has no run_default"
    jobs = set(re.findall(r"^\s*(job_\w+)", found.group(1), re.M))
    assert jobs == set(LOCAL_JOBS_HOSTED), (jobs, set(LOCAL_JOBS_HOSTED))
    reached = [WORKFLOWS / "quick.yml", WORKFLOWS / "suite.yml"]
    for path in list(reached):
        reached += [one for job in workflow(path)["jobs"].values() if (one := called(job))]
    hosted = "\n".join(path.read_text(encoding="utf-8") for path in reached)
    missing = [
        f"{job}: {command}"
        for job, commands in LOCAL_JOBS_HOSTED.items()
        for command in commands
        if command not in hosted
    ]
    assert not missing, f"the whole local run does what no hosted workflow does: {missing}"


def test_the_local_runner_starts_no_bare_python3() -> None:
    for path in (LOCAL, REPO / "scripts" / "coverage_gates.sh"):
        lines = path.read_text(encoding="utf-8").splitlines()
        bare = [
            n
            for n, line in enumerate(lines, 1)
            if not line.lstrip().startswith("#") and re.search(r"(^|\s)python3\s", line)
        ]
        assert not bare, f"{path.name} starts python3 on lines {bare}"
