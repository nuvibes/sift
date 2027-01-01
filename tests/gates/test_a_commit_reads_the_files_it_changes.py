# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / ".pre-commit-config.yaml"

DASH = " " + "--" + " "

SCRIPTS = {
    "display-dashes": "check_display_dashes",
    "code-shape": "check_code_shape",
    "semgrep": "check_semgrep",
}


def _load(folder: Path, script: str) -> Any:
    name = f"_narrowed_{script}"
    spec = importlib.util.spec_from_file_location(name, folder / "scripts" / f"{script}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _own_files(script: str) -> list[str]:
    module = _load(REPO, script)
    return [*sys.modules["named_files"].SHARED, *module.OWN_FILES]


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(sys, "path", list(sys.path))
    for script in SCRIPTS.values():
        for own in _own_files(script):
            target = tmp_path / own
            target.parent.mkdir(parents=True, exist_ok=True)
            if own.endswith("/"):
                shutil.copytree(REPO / own, target, dirs_exist_ok=True)
            else:
                shutil.copy(REPO / own, target)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write(tree: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text(text, encoding="utf-8", newline="\n")


@pytest.mark.parametrize("script", SCRIPTS.values())
def test_naming_one_of_a_checks_own_files_reads_the_whole_tree(script: str) -> None:
    own = tuple(_load(REPO, script).OWN_FILES)
    named = sys.modules["named_files"].named
    assert named(["--record", "src/a.py", "./src/b.py"], own, REPO) == {"src/a.py", "src/b.py"}
    assert named(["--record"], own, REPO) is None
    for one in _own_files(script):
        inside = f"{one}deep/rule.yml" if one.endswith("/") else one
        assert named(["src/a.py", inside], own, REPO) is None, one


def test_an_own_file_that_is_gone_reads_the_whole_tree(tree: Path) -> None:
    shape = _load(tree, "check_code_shape")
    named = sys.modules["named_files"].named
    assert named(["src/a.py"], shape.OWN_FILES, tree) == {"src/a.py"}
    shape.RECORD.unlink()
    assert named(["src/a.py"], shape.OWN_FILES, tree) is None


@pytest.mark.parametrize(
    ("folder", "suffix", "text"),
    [
        ("docs", "md", f"a sentence{DASH}carried on\n"),
        ("frontend/src", "ts", f"const said = 'a sentence{DASH}carried on';\n"),
        ("src/sift", "py", f"refuse(detail='A sentence{DASH}carried on.')\n"),
        ("desktop/src", "ts", f"dialog({{ message: 'A sentence{DASH}carried on.' }});\n"),
    ],
)
def test_the_dash_check_reads_the_files_named(
    tree: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    folder: str,
    suffix: str,
    text: str,
) -> None:
    dashes = _load(tree, "check_display_dashes")
    named, unnamed, fine = (f"{folder}/{name}.{suffix}" for name in ("named", "unnamed", "fine"))
    _write(tree, {named: text, unnamed: text, fine: "\n"})

    def refused(*names: str) -> tuple[int, set[str]]:
        monkeypatch.setattr(sys, "argv", ["check_display_dashes.py", *names])
        code = dashes.main()
        said = capsys.readouterr().out.replace("\\", "/")
        return code, {path for path in (named, unnamed) if f"{path}:1" in said}

    assert refused(named) == (1, {named})
    assert refused(fine) == (0, set())
    assert refused() == (1, {named, unnamed})
    assert refused(fine, "scripts/display_dashes_baseline.json") == (1, {named, unnamed})


def test_a_file_not_named_keeps_its_recorded_dashes(tree: Path) -> None:
    dashes = _load(tree, "check_display_dashes")
    text = f"dialog({{ message: 'A sentence{DASH}carried on.' }});\n"
    kept, fell, gone = (f"desktop/src/{name}.ts" for name in ("kept", "fell", "gone"))
    _write(tree, {kept: text, fell: "\n"})
    dashes.BASELINE.write_text(json.dumps({kept: 1, fell: 1, gone: 1}), encoding="utf-8")
    assert dashes._ratchet({kept}, record=False) == 1, "a file that is gone lets go of its count"
    assert dashes._ratchet({fell}, record=True) == 0
    recorded = json.loads(dashes.BASELINE.read_text(encoding="utf-8"))
    recorded.pop("_note")
    assert recorded == {kept: 1}


@pytest.fixture
def shape(tree: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    module = _load(tree, "check_code_shape")
    monkeypatch.setattr(module, "AT_LEAST", 0)
    module.write(module.Shape(), {})
    return module


def _long(lines: int) -> str:
    return "x = 1\n" * lines


def _function(lines: int) -> str:
    return "def run():\n" + "    x = 1\n" * (lines - 1)


def test_the_shape_check_reads_the_files_named(
    tree: Path, shape: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    named, unnamed, fine = (f"src/sift/{name}.py" for name in ("named", "unnamed", "fine"))
    _write(tree, {named: _long(900), unnamed: _long(900), fine: "\n"})

    def refused(*names: str) -> tuple[int, set[str]]:
        code = shape.main(["--record", *names])
        said = capsys.readouterr().out
        return code, {path for path in (named, unnamed) if f"{path}: 900" in said}

    assert refused(named) == (1, {named})
    assert refused(fine) == (0, set())
    assert refused() == (1, {named, unnamed})
    assert refused(fine, "tests/gates/data/code-shape.json") == (1, {named, unnamed})


def test_recording_a_named_fall_leaves_every_other_entry(tree: Path, shape: Any) -> None:
    named, unnamed = "src/sift/named.py", "src/sift/unnamed.py"
    _write(tree, {named: _long(900), unnamed: _long(950) + _function(90)})
    shape.write(shape.measure([named, unnamed]), {})
    _write(tree, {named: _long(850), unnamed: _long(990) + _function(90)})
    assert shape.main(["--record", named]) == 0
    record = json.loads(shape.RECORD.read_text(encoding="utf-8"))
    assert record["module_code_lines"] == {named: 850, unnamed: 1040}
    assert record["function_lines"] == {f"{unnamed}::run": 90}


@pytest.mark.parametrize("origin", ["edited", "deleted"])
def test_a_function_moved_within_a_commit_keeps_its_number(
    tree: Path, shape: Any, origin: str
) -> None:
    old, new = "src/sift/old.py", "src/sift/new.py"
    _write(tree, {old: _function(90)})
    shape.write(shape.measure([old]), {})
    _write(tree, {old: "\n", new: _function(90)})
    if origin == "deleted":
        (tree / old).unlink()
    assert shape.main(["--record", new, *([old] if origin == "edited" else [])]) == 0
    record = json.loads(shape.RECORD.read_text(encoding="utf-8"))
    assert record["function_lines"] == {f"{new}::run": 90}


def test_the_scan_is_the_whole_tree_unless_files_are_named(monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _load(REPO, "check_semgrep")
    ran: list[list[str]] = []
    monkeypatch.setattr(scan.venv_tool, "main", lambda args: ran.append(args) or 0)
    many = [f"src/sift/a_module_with_a_long_name_{number}.py" for number in range(600)]
    for names in ([], ["src/a.py", "semgrep/python.yml"], many):
        assert scan.main(names) == 0
        assert ran.pop() == list(scan.SCAN)
    assert scan.main(["src/a.py", "src/[slug]/b.svelte"]) == 0
    assert ran.pop() == [
        *scan.SCAN,
        *("--include", "/src/[slug]/b.svelte".replace("[", "\\[").replace("]", "\\]")),
        *("--include", "/src/a.py"),
    ]


def _hooks(hook_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    halves: dict[str, list[dict[str, Any]]] = {"pre-commit": [], "pre-push": []}
    for repo in config["repos"]:
        for hook in repo["hooks"]:
            if hook["id"] == hook_id:
                for stage in hook.get("stages", config["default_stages"]):
                    halves[stage].append(hook)
    (commit,), (push,) = halves["pre-commit"], halves["pre-push"]
    return commit, push


@pytest.mark.parametrize("hook_id", SCRIPTS)
def test_a_check_that_reads_only_a_commits_files_reads_the_whole_tree_before_a_push(
    hook_id: str,
) -> None:
    commit, push = _hooks(hook_id)
    script = f"scripts/{SCRIPTS[hook_id]}.py"
    assert commit.get("pass_filenames", True) and script in commit["entry"]
    assert push["pass_filenames"] is False and push["always_run"] is True
    whole = script
    if hook_id == "semgrep":
        whole = " ".join(("scripts/venv_tool.py", *_load(REPO, SCRIPTS[hook_id]).SCAN))
    assert push["entry"].removeprefix("python ") == whole


@pytest.mark.parametrize("hook_id", SCRIPTS)
def test_a_commit_hands_a_check_every_file_it_is_made_of(hook_id: str) -> None:
    commit, _ = _hooks(hook_id)
    kept = [one for one in _own_files(SCRIPTS[hook_id]) if not one.endswith("/")]
    assert [one for one in kept if not re.search(commit.get("files", ""), one)] == []
