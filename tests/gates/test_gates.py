# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path
from types import ModuleType

import pytest

from tests.gates import posix_bash

pytestmark = pytest.mark.gate

REPO = Path(__file__).resolve().parents[2]
VENV_BIN = REPO / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")
TOOL_SUFFIX = ".exe" if sys.platform == "win32" else ""


# quirk: Python's text=True decodes as cp1252 on Windows, and a failed decode leaves stdout as None


def _require(tool: str) -> str:
    path = shutil.which(tool) or str(VENV_BIN / f"{tool}{TOOL_SUFFIX}")
    if not Path(path).exists():
        if os.environ.get("CI"):
            pytest.fail(f"{tool} is not installed in CI; the gate would not run")
        pytest.skip(f"{tool} not installed")
    return path


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


@pytest.fixture
def throwaway_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "victim"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "test")
    _git(repo, "config", "user.email", "test@users.noreply.github.com")
    return repo


def _venv_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("venv_tool", REPO / "scripts" / "venv_tool.py")
    assert spec is not None and spec.loader is not None
    venv_tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(venv_tool)
    return venv_tool


def test_every_checkout_runs_the_one_copy_of_a_pinned_tool(tmp_path: Path) -> None:
    one_copy = _venv_tool().one_copy
    copies = []
    for checkout, version in (("a", b"1"), ("b", b"1"), ("c", b"2")):
        script = tmp_path / checkout / "tool.py"
        script.parent.mkdir()
        script.write_bytes(b"version " + version)
        Path(f"{script}.lock").write_bytes(b"lock")
        copies.append(one_copy(script, tmp_path / "home"))
        assert one_copy(script, tmp_path / "home") == copies[-1], "a second run writes nothing new"
    first, same, newer = copies
    assert first == same != newer
    assert newer.read_bytes() == b"version 2"
    assert sorted(one.name for one in first.parent.iterdir()) == ["tool.py", "tool.py.lock"]


def _semgrep() -> list[str]:
    try:
        _venv_tool().find_uv()
    except SystemExit:
        if os.environ.get("CI"):
            pytest.fail("uv is not installed in CI; the semgrep gates would not run")
        pytest.skip("uv not installed")
    return [sys.executable, str(REPO / "scripts" / "venv_tool.py"), "semgrep"]


def test_semgrep_rules_fire_and_do_not_overfire() -> None:
    result = subprocess.run(
        [*_semgrep(), "--test", "--config", "semgrep/", "semgrep/", "--disable-version-check"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, f"rule self-tests failed:\n{result.stdout}\n{result.stderr}"
    assert "All tests passed" in result.stdout


def test_a_rule_file_that_never_ran_fails_the_self_test() -> None:
    script = REPO / "scripts" / "tools" / "semgrep_pinned.py"
    spec = importlib.util.spec_from_file_location("semgrep_pinned", script)
    assert spec is not None and spec.loader is not None
    pinned = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pinned)
    said = "13/13: All tests passed\nThe following config files produced errors:\n\tci.yml: ..."
    assert pinned.verdict(0, said) == 1
    assert pinned.verdict(0, "14/14: All tests passed\n") == 0
    assert pinned.verdict(2, "") == 2


@pytest.mark.parametrize(
    ("rule", "filename", "source"),
    [
        (
            "sift-no-string-built-sql",
            "sql.py",
            "async def f(conn, aid):\n"
            '    await conn.execute(f"SELECT * FROM assets WHERE id = {aid}")\n',
        ),
        (
            "sift-no-shell-true",
            "sh.py",
            'import subprocess\ndef f(url):\n    subprocess.run(f"yt-dlp {url}", shell=True)\n',
        ),
        (
            "sift-no-unsafe-deserialization",
            "deser.py",
            "import pickle\ndef f(b):\n    return pickle.loads(b)\n",
        ),
        (
            "sift-no-downloader-import",
            "imp.py",
            "import yt_dlp\ndef f():\n    return yt_dlp\n",
        ),
        (
            "sift-no-print-or-raw-logger",
            "log.py",
            "def f(cookies):\n    print(cookies)\n",
        ),
        (
            "sift-no-asset-sql-outside-kernel",
            "browse.py",
            "async def f(conn, asset_id):\n"
            '    await conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,))\n',
        ),
        (
            "sift-no-content-store-outside-kernel",
            "serve.py",
            "async def f(request, viewer, asset_id):\n"
            "    return request.app.state.content.get(asset_id)\n",
        ),
        (
            "sift-no-viewer-forgery-outside-kernel",
            "forge.py",
            "def f():\n    return Viewer(id='x', role=Role.ADMIN)\n",
        ),
        (
            "sift-no-svelte-html-directive",
            "Bad.svelte",
            "<h1>{@html asset.title}</h1>\n",
        ),
    ],
)
def test_planted_violation_fails_the_scan(
    rule: str, filename: str, source: str, tmp_path: Path
) -> None:
    target = tmp_path / filename
    target.write_text(source, encoding="utf-8", newline="\n")

    result = subprocess.run(
        [
            *_semgrep(),
            "scan",
            "--config",
            str(REPO / "semgrep"),
            "--error",
            "--quiet",
            "--disable-version-check",
            str(target),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, f"{rule} did not fail the scan"
    assert rule in result.stdout, f"expected {rule} in findings:\n{result.stdout}"


def test_the_commit_scan_reads_the_files_named_and_skips_what_the_whole_scan_skips(
    throwaway_repo: Path,
) -> None:
    _semgrep()
    shutil.copytree(REPO / "semgrep", throwaway_repo / "semgrep")
    (throwaway_repo / "scripts" / "tools").mkdir(parents=True)
    for own in (".semgrepignore", ".pre-commit-config.yaml"):
        shutil.copy(REPO / own, throwaway_repo / own)
    for script in ("check_semgrep.py", "named_files.py", "venv_tool.py"):
        _install(throwaway_repo, script)
    for script in ("semgrep_pinned.py", "semgrep_pinned.py.lock"):
        _install(throwaway_repo, f"tools/{script}")
    named, unnamed, ignored = "src/[a]/named.py", "src/a/named.py", "build/ignored.py"
    for path in (named, unnamed, ignored):
        (throwaway_repo / path).parent.mkdir(parents=True)
        (throwaway_repo / path).write_text("import pickle\n", encoding="utf-8", newline="\n")

    def refused(*names: str) -> tuple[int, set[str]]:
        result = subprocess.run(
            [sys.executable, "scripts/check_semgrep.py", *names],
            cwd=throwaway_repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        said = result.stdout.replace("\\", "/")
        return result.returncode, {path for path in (named, unnamed, ignored) if path in said}

    assert refused(named, ignored) == (1, {named})
    assert refused(ignored) == (0, set())
    assert refused() == (1, {named, unnamed})


def test_gitleaks_catches_a_planted_key(throwaway_repo: Path) -> None:
    fake_key = "AKIA" + "QYLPMN5HG7RT" + "K2WX"
    fake_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY"
    gitleaks = _require("gitleaks")

    (throwaway_repo / "config.py").write_text(
        f'AWS_ACCESS_KEY_ID = "{fake_key}"\nAWS_SECRET_ACCESS_KEY = "{fake_secret}"\n',
        encoding="utf-8",
        newline="\n",
    )
    _git(throwaway_repo, "add", "-A")
    _git(throwaway_repo, "commit", "-m", "x")

    result = subprocess.run(
        [gitleaks, "detect", "--source", str(throwaway_repo), "--no-banner", "--redact"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a committed access key was not detected"


def test_gitleaks_catches_a_planted_cookie_jar(throwaway_repo: Path) -> None:
    gitleaks = _require("gitleaks")
    shutil.copy(REPO / ".gitleaks.toml", throwaway_repo / ".gitleaks.toml")

    (throwaway_repo / "leaked.txt").write_text(
        "# Netscape HTTP Cookie File\n"
        ".example.com\tTRUE\t/\tTRUE\t1799999999\tsessionid\tabc123def456ghi789jkl\n",
        encoding="utf-8",
        newline="\n",
    )
    _git(throwaway_repo, "add", "-A")
    _git(throwaway_repo, "commit", "-m", "x")

    result = subprocess.run(
        [
            gitleaks,
            "detect",
            "--source",
            str(throwaway_repo),
            "--config",
            str(throwaway_repo / ".gitleaks.toml"),
            "--no-banner",
            "--redact",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a committed cookie jar was not detected"


def test_gitleaks_reads_an_address_in_text_and_not_in_a_lockfile_or_a_picture(
    throwaway_repo: Path, tmp_path: Path
) -> None:
    import json

    gitleaks = _require("gitleaks")
    address = "fixture" + "@" + "tarball.dev"
    lockfile = throwaway_repo / "desktop" / "package-lock.json"
    lockfile.parent.mkdir()
    lockfile.write_text(
        "{\n"
        f'      "deprecated": "Old versions are not supported. Write to {address} with questions.",\n'
        f'      "author": "{address}"\n'
        "}\n",
        encoding="utf-8",
        newline="\n",
    )
    icon = throwaway_repo / "src" / "sift" / "kernel" / "site_icons" / "icons" / "a-site.png"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"\x89PNG\r\n\x1a\n" + address.encode() + b"\x00\xff")
    (throwaway_repo / "desktop" / "notes.txt").write_text(
        f"Write to {address} with questions.\n", encoding="utf-8", newline="\n"
    )
    _git(throwaway_repo, "add", "-A")
    _git(throwaway_repo, "commit", "-m", "x")
    report = tmp_path / "report.json"

    subprocess.run(
        [
            gitleaks,
            "detect",
            "--source",
            str(throwaway_repo),
            "--config",
            str(REPO / ".gitleaks.toml"),
            "--no-banner",
            "--redact",
            "--report-format",
            "json",
            "--report-path",
            str(report),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    found = [(one["File"], one["StartLine"]) for one in json.loads(report.read_text())]
    assert found == [("desktop/notes.txt", 1)], found


def test_gitleaks_is_clean_on_the_history() -> None:
    gitleaks = _require("gitleaks")
    result = subprocess.run(
        [
            gitleaks,
            "detect",
            "--source",
            str(REPO),
            "--config",
            str(REPO / ".gitleaks.toml"),
            "--no-banner",
            "--redact",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, f"gitleaks found a secret in the history:\n{result.stdout}"


def _install(repo: Path, script: str) -> None:
    (repo / "scripts").mkdir(exist_ok=True)
    shutil.copy(REPO / "scripts" / script, repo / "scripts" / script)
    (repo / "scripts" / script).chmod(0o755)


def _install_hygiene(repo: Path) -> None:
    _install(repo, "check_repo_hygiene.sh")
    (repo / ".gitignore").write_text(".env\ncookies/\n", encoding="utf-8", newline="\n")


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "Creating a symbolic link needs a privilege an ordinary Windows account does not hold "
        "(WinError 1314). There is no junction equivalent for this one: the rule reads git's index "
        "for mode 120000, and a junction is not a git symlink, so what is being planted cannot be "
        "planted here at all. The rule itself is platform-independent; only this planting is not"
    ),
)
def test_hygiene_catches_escaping_symlink(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / "private").symlink_to("../../elsewhere")
    _git(throwaway_repo, "add", "-A")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "an escaping symlink was not rejected"
    assert "outside the repo" in result.stdout


def test_hygiene_catches_forced_env(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / ".env").write_text("SIFT_ADMIN_PASSWORD=x\n", encoding="utf-8", newline="\n")
    _git(throwaway_repo, "add", "-f", ".env")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a force-added .env was not rejected"
    assert "secret file" in result.stdout


@pytest.mark.parametrize(
    "planted",
    [
        "deploy/server.pem",
        "tls.key",
        "capture.har",
        "keystore.jar",
        "library.sqlite",
        "data/sift.sqlite3",
        "tunnel.conf",
    ],
)
def test_hygiene_catches_a_forced_secret_shaped_file(throwaway_repo: Path, planted: str) -> None:
    _install_hygiene(throwaway_repo)
    secret = throwaway_repo / planted
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("x\n", encoding="utf-8", newline="\n")
    _git(throwaway_repo, "add", "-f", planted)

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, f"a force-added {planted} was not rejected"
    assert "secret file" in result.stdout


def test_gitleaks_skips_the_same_folders_whichever_separator_a_path_has() -> None:
    import re
    import tomllib

    config = tomllib.loads((REPO / ".gitleaks.toml").read_text(encoding="utf-8"))
    skipped = [re.compile(one) for one in config["allowlist"]["paths"]]
    for folder in (".venv", "node_modules", ".git"):
        for path in (f"{folder}/lib/x.py", f"D:\\checkout\\{folder}\\lib\\x.py"):
            assert any(one.search(path) for one in skipped), path
    assert not any(one.search("D:\\checkout\\src\\venv_tool.py") for one in skipped)


def test_hygiene_passes_on_the_tree() -> None:
    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, f"repo hygiene is failing:\n{result.stdout}"


def _plant(repo: Path, line: str) -> None:
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "thing.py").write_text(
        f"# SPDX-License-Identifier: AGPL-3.0-or-later\n{line}\n",
        encoding="utf-8",
        newline="\n",
    )
    _git(repo, "add", "-A")


def test_hygiene_catches_a_source_file_that_reads_as_binary(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / "src").mkdir(exist_ok=True)
    (throwaway_repo / "src" / "thing.py").write_bytes(
        b"# SPDX-License-Identifier: AGPL-3.0-or-later\nSENTINEL = '\x00none'\n"
    )
    _git(throwaway_repo, "add", "-A")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a source file holding a NUL byte was not rejected"
    assert "holds a NUL byte" in result.stdout


def test_hygiene_catches_a_tracked_file_that_carries_crlf_in_the_working_tree(
    throwaway_repo: Path,
) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / "notes.md").write_bytes(b"one\r\ntwo\r\n")
    _git(throwaway_repo, "add", "-A")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a file carrying CRLF in the working tree was not rejected"
    assert "carries CRLF in the working tree" in result.stdout
    assert "notes.md" in result.stdout


def test_hygiene_accepts_a_working_tree_that_is_lf(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / "notes.md").write_bytes(b"one\ntwo\n")
    _git(throwaway_repo, "add", "-A")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert "every tracked file is LF in the working tree" in result.stdout


def test_hygiene_reads_a_file_at_the_root_and_not_only_a_list_of_directories(
    throwaway_repo: Path,
) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / ".gitattributes").write_text(
        "# See missing-guide.md for the reasoning.\n* text=auto eol=lf\n",
        encoding="utf-8",
        newline="\n",
    )
    _git(throwaway_repo, "add", "-A")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a dead reference in a file at the root was not rejected"
    assert ".gitattributes: missing-guide.md" in result.stdout


def test_hygiene_catches_a_source_file_that_was_never_added(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / "src").mkdir()
    (throwaway_repo / "src" / "forgotten.py").write_text(
        "# SPDX-License-Identifier: AGPL-3.0-or-later\n", encoding="utf-8", newline="\n"
    )
    _git(throwaway_repo, "add", "scripts", ".gitignore")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a source file that was never added was not rejected"
    assert "written but never added" in result.stdout
    assert "forgotten.py" in result.stdout


def test_hygiene_accepts_a_tree_where_everything_written_is_also_added(
    throwaway_repo: Path,
) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / "src").mkdir()
    (throwaway_repo / "src" / "remembered.py").write_text(
        "# SPDX-License-Identifier: AGPL-3.0-or-later\n", encoding="utf-8", newline="\n"
    )
    _git(throwaway_repo, "add", "-A")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert "nothing is written and left out of the index" in result.stdout
    assert "written but never added" not in result.stdout


def test_hygiene_accepts_a_file_the_ignore_rules_cover(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    ignores = throwaway_repo / ".gitignore"
    ignores.write_text(
        ignores.read_text(encoding="utf-8") + "build/\n", encoding="utf-8", newline="\n"
    )
    (throwaway_repo / "build").mkdir()
    (throwaway_repo / "build" / "bundle.js").write_text("0;\n", encoding="utf-8", newline="\n")
    _git(throwaway_repo, "add", "-A")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert "nothing is written and left out of the index" in result.stdout


def test_hygiene_catches_a_missing_wrong_or_late_licence_header(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    header = "# SPDX-License-Identifier: AGPL-3.0-or-later\n"
    planted = {
        "first.py": header,
        "third.py": "#!/usr/bin/env python3\n#\n" + header,
        "missing.py": "X = 1\n",
        "wrong.py": header.replace("License", "Licence"),
        "late.py": "#\n#\n#\n" + header,
        "empty.py": "",
    }
    (throwaway_repo / "src").mkdir(exist_ok=True)
    for name, text in planted.items():
        (throwaway_repo / "src" / name).write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "-A"], cwd=throwaway_repo, check=True)
    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode != 0
    said = result.stdout.split("missing the SPDX licence header:")[1].split("add: #")[0].split()
    assert said == [f"src/{name}" for name in ("empty.py", "late.py", "missing.py", "wrong.py")]


def test_hygiene_catches_a_planted_emoji(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    _plant(throwaway_repo, "# A rocket: \U0001f680")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a planted emoji was not rejected"
    assert "not ASCII" in result.stdout


def test_hygiene_catches_a_md_file_the_repository_does_not_hold(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    _plant(throwaway_repo, "# The reasoning is in missing-guide.md, see there.")

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, "a .md file the repository does not hold was not rejected"
    assert "names a .md file that is not in the tree" in result.stdout
    assert "src/thing.py: missing-guide.md" in result.stdout


def test_hygiene_accepts_a_md_file_the_repository_holds(throwaway_repo: Path) -> None:
    _install_hygiene(throwaway_repo)
    (throwaway_repo / "docs").mkdir()
    (throwaway_repo / "docs" / "guide.md").write_text("A guide.\n", encoding="utf-8", newline="\n")
    _plant(
        throwaway_repo,
        "# See guide.md, docs/guide.md and ./docs/guide.md.\n"
        "# Upstream: https://example.com/project/blob/main/CHANGELOG.md\n"
        "STYLE = '.chip.md { gap: 0 }'",
    )

    result = subprocess.run(
        [posix_bash(), "scripts/check_repo_hygiene.sh"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert "every .md file named is in the tree" in result.stdout, result.stdout


DASH = " -- "


def _dash_gate() -> types.ModuleType:
    path = REPO / "scripts" / "check_display_dashes.py"
    spec = importlib.util.spec_from_file_location("_dash_gate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REFUSED_SHAPES = {
    "between two words": f"# the row{DASH}once written{DASH}is read by nobody",
    "at the end of a line": "# a sentence carried onto the next line" + DASH.rstrip(),
    "at the start of a wrapped line": "#" + DASH.rstrip() + " and the rest of the sentence",
    "before an escaped newline": 'MESSAGE = "a message wrapped here' + DASH.rstrip() + '\\n"',
}

EXEMPT_SPECIMENS: dict[str, list[tuple[str, str]]] = {
    "sql-comment": [
        (
            "src/fine_sql.py",
            'QUERY = """\nSELECT a.id\n  FROM assets a'
            + DASH
            + "the files a viewer may see\n"
            + DASH.lstrip()
            + 'a comment line of its own\n WHERE a.id = ?\n"""\n',
        )
    ],
    "seam-marker": [
        ("src/fine_seam.py", 'MARKER = "\\n' + DASH + 'A collection is a sequence arranged"\n')
    ],
    "the-dash-itself": [("src/fine_itself.py", 'FOUND = "' + DASH + '" in TEXT\n')],
    "end-of-options": [
        ("scripts/fine.sh", "git ls-files -z" + DASH + "src\n"),
        (".github/workflows/fine.yml", "steps:\n  - run: npm run test" + DASH + "--bail\n"),
        ("docs/fine.md", "Run it:\n\n```sh\ngit grep -n" + DASH + "foo\n```\n"),
        (
            "src/fine_command.py",
            'COMMAND = "yt-dlp --retries 0' + DASH + 'https://example.test/a"\n',
        ),
    ],
    "section-banner": [("src/fine_banner.py", "#" + DASH + "the caller's side" + DASH + "\n")],
    "stored-sentence": [
        (
            "src/fine_stored.py",
            'STALE = "This is often temporary' + DASH + 'try it again in a little while."\n',
        )
    ],
    "lockfile": [("uv.lock", "a" + DASH + "b\n")],
}


@pytest.mark.parametrize("shape", sorted(REFUSED_SHAPES))
def test_every_shape_of_the_dash_is_refused(shape: str) -> None:
    line = REFUSED_SHAPES[shape]
    assert _dash_gate().file_dashes("src/thing.py", line + "\n") == [(1, line)]


def test_a_docstring_is_never_read_as_sql() -> None:
    text = (
        "def f() -> None:\n"
        '    """A docstring that names PRAGMA and JOIN and WHERE, and wraps its dash\n'
        "   " + DASH.rstrip() + ' onto the next line."""\n'
    )
    assert [line for line, _ in _dash_gate().file_dashes("src/thing.py", text)] == [3]


def test_a_sql_string_does_not_excuse_a_comment_beside_it() -> None:
    text = f'QUERY = "SELECT 1"  # a note{DASH}beside it\n'
    assert [line for line, _ in _dash_gate().file_dashes("src/thing.py", text)] == [1]


def test_a_quoted_string_in_shell_is_prose_and_is_refused() -> None:
    text = f'echo "uv not found{DASH}run uv sync"\n'
    assert [line for line, _ in _dash_gate().file_dashes("scripts/thing.sh", text)] == [1]


@pytest.mark.parametrize(
    ("name", "path", "text"),
    [(name, path, text) for name, pairs in EXEMPT_SPECIMENS.items() for path, text in pairs],
)
def test_every_exemption_lets_its_specimen_through(name: str, path: str, text: str) -> None:
    gate = _dash_gate()
    assert name in gate.EXEMPTIONS
    assert gate.file_dashes(path, text) == [], name


def test_every_named_exemption_is_proved_by_a_specimen() -> None:
    gate = _dash_gate()
    assert set(EXEMPT_SPECIMENS) == set(gate.EXEMPTIONS)
    assert all(reason.strip() for reason in gate.EXEMPTIONS.values())


def test_the_dash_gate_refuses_a_planted_dash_anywhere_in_the_tree(throwaway_repo: Path) -> None:
    _install(throwaway_repo, "check_display_dashes.py")
    _install(throwaway_repo, "named_files.py")
    (throwaway_repo / "tests" / "gates").mkdir(parents=True)
    shutil.copy(REPO / "tests" / "gates" / "server_copy.py", throwaway_repo / "tests" / "gates")
    for pairs in EXEMPT_SPECIMENS.values():
        for path, text in pairs:
            (throwaway_repo / path).parent.mkdir(parents=True, exist_ok=True)
            (throwaway_repo / path).write_text(text, encoding="utf-8", newline="\n")
    (throwaway_repo / "src" / "thing.py").write_text(
        "".join(line + "\n" for line in REFUSED_SHAPES.values()), encoding="utf-8", newline="\n"
    )
    _git(throwaway_repo, "add", "-A")
    (throwaway_repo / "src" / "new.py").write_text(
        f"# written and never added{DASH}still read\n", encoding="utf-8", newline="\n"
    )

    result = subprocess.run(
        [sys.executable, "scripts/check_display_dashes.py"],
        cwd=throwaway_repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode != 0, result.stdout
    assert "A dash made of two hyphens" in result.stdout, result.stdout
    found = {line.strip() for line in result.stdout.splitlines() if line.startswith("  ")}
    expected = {f"src/thing.py:{number}" for number in range(1, len(REFUSED_SHAPES) + 1)}
    assert expected | {"src/new.py:1"} <= found, result.stdout
    exempt = {path for pairs in EXEMPT_SPECIMENS.values() for path, _ in pairs}
    assert not [one for one in found if one.split(":")[0] in exempt], result.stdout
