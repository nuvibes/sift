# SPDX-License-Identifier: AGPL-3.0-or-later
"""`release.py --publish`: only a signed release the changelog describes, never replacing a file.

The GitHub CLI is stood in for by a function that answers the reads and records every call, and
the release is signed here with a key made for the test, in the form the shell verifies.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

pytestmark = pytest.mark.integration

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sift_release_publish_script", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release = _load()

REPOSITORY = "example-owner/sift"
TAG = f"v{release.VERSION}"
KEY_ID = b"\x01\x02\x03\x04\x05\x06\x07\x08"


class Signer:
    """A minisign key made for the test: its public half in the shell's form, and a signer."""

    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()
        raw = self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public = base64.b64encode(b"Ed" + KEY_ID + raw).decode("ascii")

    def signature(self, content: bytes, algorithm: bytes = b"Ed") -> str:
        signed = base64.b64encode(algorithm + KEY_ID + self.private.sign(content)).decode("ascii")
        return f"untrusted comment: test\n{signed}\ntrusted comment: test\n{'A' * 88}\n"


def _advisories(monkeypatch: pytest.MonkeyPatch, code: int, *lines: str) -> None:
    """What the advisory check answers, in place of asking the network."""
    monkeypatch.setattr(
        sys.modules["check_shipped_advisories"], "judge", lambda **_kwargs: (code, list(lines))
    )


@pytest.fixture(autouse=True)
def no_advisory(monkeypatch: pytest.MonkeyPatch) -> None:
    _advisories(monkeypatch, 0, "no advisory names a pinned version (3 asked)")


@pytest.fixture
def signer(monkeypatch: pytest.MonkeyPatch) -> Signer:
    made = Signer()
    declared = {
        "PUBLIC_KEY_BASE64": made.public,
        "DEFAULT_FEED_URL": f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
    }
    monkeypatch.setattr(release, "_declared_in_the_shell", lambda name: declared[name])
    # The tag in this clone, the commit it names and HEAD, all as GitHub has them.
    monkeypatch.setattr(release, "_names", lambda _what: COMMIT)
    return made


def _built(folder: Path, signer: Signer) -> list[Path]:
    """A signed release in `folder`, as `release.py` leaves one."""
    installer = folder / f"Sift-{release.VERSION}-x64-setup.exe"
    installer.write_bytes(b"installer bytes")
    digest = hashlib.sha256(b"installer bytes").hexdigest()
    sums = folder / f"{installer.name}.sha256"
    sums.write_text(f"{digest}  {installer.name}\n", encoding="utf-8", newline="\n")
    manifest = folder / f"{installer.name}.manifest.json"
    body = {"version": release.VERSION, "installer": installer.name, "sha256": digest}
    manifest.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8", newline="\n")
    for signed in (sums, manifest):
        Path(f"{signed}.minisig").write_text(signer.signature(signed.read_bytes()), "utf-8")
    (folder / f"{installer.name}.blockmap").write_bytes(b"blockmap")
    return sorted(folder.iterdir())


def _changelog(folder: Path) -> Path:
    changelog = folder / "CHANGELOG.md"
    changelog.write_text(
        f"# Changelog\n\n## Unreleased\n\n## {release.VERSION} - 2026-01-02\n\n"
        "### What changed for you\n\n- **Theater** keeps its place\n",
        encoding="utf-8",
    )
    return changelog


class FakeGh:
    """Stands in for the GitHub CLI: answers `api` reads from `documents`, records every call."""

    def __init__(self, documents: dict[str, dict[str, Any] | None]) -> None:
        self.documents = documents
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args: list[str], stdin: str | None) -> Any:
        self.calls.append((args, stdin))
        if args[0] == "api":
            found = self.documents.get(_asked(args))
            if found is None:
                return release.GhRun(1, "", "gh: Not Found (HTTP 404)")
            return release.GhRun(0, json.dumps(found), "")
        return release.GhRun(0, "", "")

    def writes(self) -> list[list[str]]:
        return [args for args, _stdin in self.calls if args[0] != "api"]


def _asked(args: list[str]) -> str:
    """The route a read asked for, with its fields back as the query they stand for."""
    rest = [one for one in args[1:] if one not in ("--method", "GET")]
    route = next(one for one in rest if not one.startswith("-") and "=" not in one)
    fields = [rest[i + 1] for i, one in enumerate(rest) if one == "-f"]
    return route + ("?" + "&".join(fields) if fields else "")


def _github(release_document: dict[str, Any] | None, *, tagged: bool = True) -> FakeGh:
    return FakeGh(
        {
            f"repos/{REPOSITORY}/git/ref/tags/{TAG}": {
                "ref": f"refs/tags/{TAG}",
                "object": {"sha": COMMIT},
            }
            if tagged
            else None,
            f"repos/{REPOSITORY}/releases/tags/{TAG}": release_document,
        }
    )


def _asset(path: Path, digest: str | None = None) -> dict[str, Any]:
    recorded = digest or "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    return {"name": path.name, "digest": recorded}


def test_the_dry_run_plans_a_new_release_and_sends_nothing(
    tmp_path: Path, signer: Signer, capsys: pytest.CaptureFixture[str]
) -> None:
    files = _built(tmp_path, signer)
    gh = _github(None)

    steps = release.publish(
        pre_release=False, dry_run=True, gh=gh, folder=tmp_path, changelog=_changelog(tmp_path)
    )

    assert gh.writes() == []
    [(create, notes), (publish, _notes)] = steps
    assert create[:7] == ["release", "create", TAG, "--repo", REPOSITORY, "--verify-tag", "--draft"]
    assert "--prerelease" not in create
    assert publish[:2] == ["release", "edit"] and publish[-1] == "--draft=false"
    assert sorted(create[-6:]) == sorted(one.name for one in files)
    assert notes == "### What changed for you\n\n- **Theater** keeps its place"
    shown = capsys.readouterr().out
    assert f"$ gh release create {TAG}" in shown
    assert "Dry run: nothing was sent." in shown


def test_a_publish_creates_the_release_with_the_notes_on_standard_input(
    tmp_path: Path, signer: Signer
) -> None:
    _built(tmp_path, signer)
    gh = _github(None)

    release.publish(
        pre_release=True, dry_run=False, gh=gh, folder=tmp_path, changelog=_changelog(tmp_path)
    )

    create, publish = gh.writes()
    assert "--prerelease" in create and "--draft" in create
    assert "--draft=false" in publish
    assert [stdin for args, stdin in gh.calls if args[0] == "release"] == [
        "### What changed for you\n\n- **Theater** keeps its place"
    ] * 2


def test_an_existing_release_gains_only_what_it_lacks(tmp_path: Path, signer: Signer) -> None:
    files = {one.name: one for one in _built(tmp_path, signer)}
    installer = files[f"Sift-{release.VERSION}-x64-setup.exe"]
    gh = _github({"assets": [_asset(installer)], "draft": False})

    release.publish(
        pre_release=False, dry_run=False, gh=gh, folder=tmp_path, changelog=_changelog(tmp_path)
    )

    upload, edit = gh.writes()
    assert upload[:5] == ["release", "upload", TAG, "--repo", REPOSITORY]
    assert installer.name not in upload
    assert len(upload) == 5 + 5
    assert edit[:2] == ["release", "edit"]
    assert "--prerelease=false" in edit


def test_a_file_already_published_with_other_bytes_stops_everything(
    tmp_path: Path, signer: Signer
) -> None:
    files = {one.name: one for one in _built(tmp_path, signer)}
    installer = files[f"Sift-{release.VERSION}-x64-setup.exe"]
    gh = _github({"assets": [_asset(installer, "sha256:" + "0" * 64)]})

    with pytest.raises(release.ReleaseFailed, match="different bytes"):
        release.publish(
            pre_release=False, dry_run=False, gh=gh, folder=tmp_path, changelog=_changelog(tmp_path)
        )
    assert gh.writes() == []


def test_a_tag_not_on_github_stops_the_publish(tmp_path: Path, signer: Signer) -> None:
    _built(tmp_path, signer)
    gh = _github(None, tagged=False)

    with pytest.raises(release.ReleaseFailed, match="no tag"):
        release.publish(
            pre_release=False, dry_run=True, gh=gh, folder=tmp_path, changelog=_changelog(tmp_path)
        )


def test_an_unsigned_release_is_never_published(tmp_path: Path, signer: Signer) -> None:
    _built(tmp_path, signer)
    (tmp_path / f"Sift-{release.VERSION}-x64-setup.exe.manifest.json.minisig").rename(
        tmp_path / "set-aside"
    )
    gh = _github(None)

    with pytest.raises(release.ReleaseFailed, match="signed or not at all"):
        release.publish(
            pre_release=False, dry_run=True, gh=gh, folder=tmp_path, changelog=_changelog(tmp_path)
        )
    assert gh.calls == []


def test_a_signature_by_another_key_is_refused_before_anything_is_sent(
    tmp_path: Path, signer: Signer
) -> None:
    _built(tmp_path, signer)
    stranger = Signer()
    manifest = tmp_path / f"Sift-{release.VERSION}-x64-setup.exe.manifest.json"
    Path(f"{manifest}.minisig").write_text(stranger.signature(manifest.read_bytes()), "utf-8")
    gh = _github(None)

    with pytest.raises(release.ReleaseFailed, match="not a signature by the key"):
        release.publish(
            pre_release=False, dry_run=True, gh=gh, folder=tmp_path, changelog=_changelog(tmp_path)
        )
    assert gh.calls == []


def test_the_signature_test_is_the_shells(signer: Signer) -> None:
    """Plain form, this key, these bytes: a prehashed signature is refused as the shell refuses it."""
    content = b"the manifest"
    assert release.signature_is_good(content, signer.signature(content), signer.public)
    assert not release.signature_is_good(b"other bytes", signer.signature(content), signer.public)
    assert not release.signature_is_good(
        content, signer.signature(content, algorithm=b"ED"), signer.public
    )
    assert not release.signature_is_good(content, "untrusted comment: only\n", signer.public)


@pytest.mark.parametrize(
    "argv",
    [
        ["--publish", "--no-sign"],
        ["--dry-run"],
        ["--pre-release"],
        ["--no-build"],
    ],
)
def test_the_flags_that_do_not_go_together_are_refused(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as refused:
        release.main(argv)
    assert refused.value.code == 2


def test_the_command_line_dry_run_builds_nothing(
    tmp_path: Path, signer: Signer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _built(tmp_path, signer)
    gh = _github(None)
    monkeypatch.setattr(release, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(release, "CHANGELOG", _changelog(tmp_path))
    monkeypatch.setattr(release, "run_gh", lambda args, stdin, **_kwargs: gh(args, stdin))
    monkeypatch.setattr(release, "build", lambda **_kwargs: pytest.fail("a dry run built"))
    # The clone this runs in is whatever state somebody left it in; whether a tree may be
    # released is `test_release_builds_only_a_pushed_commit.py`'s question, asked of a clone it makes.
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_notices", lambda: None)
    monkeypatch.setattr(release, "_git", lambda _repo, *_args: _Head())
    gh.documents.update(_suite(_run()).documents)

    assert release.main(["--publish", "--dry-run"]) == 0
    assert gh.writes() == []


def test_a_dry_run_makes_every_check_and_names_all_that_fail(
    tmp_path: Path,
    signer: Signer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No signed file and no tag: the suite's answer is still asked for and told."""
    gh = _suite(_run())
    monkeypatch.setattr(release, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(release, "CHANGELOG", _changelog(tmp_path))
    monkeypatch.setattr(release, "run_gh", lambda args, stdin, **_kwargs: gh(args, stdin))
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_notices", lambda: None)
    monkeypatch.setattr(release, "_git", lambda _repo, *_args: _Head())
    monkeypatch.setattr(release, "publish", lambda **_kwargs: pytest.fail("went on to publish"))

    assert release.main(["--publish", "--dry-run"]) == 1
    said = capsys.readouterr()
    assert "passed   the whole suite: https://" in said.out
    assert f"refused  the tag: GitHub shows no tag {TAG}" in said.out
    assert "refused  the signed files:" in said.out
    assert "passed   the shipped tools' advisories: no advisory names a pinned version" in said.out
    assert "2 of 7 checks refuse it: the tag, the signed files" in said.err
    assert gh.writes() == []


ADVISORY = "CVE-2026-0001: decoder 7.1.5, shipped in decoder"


@pytest.mark.parametrize(
    ("code", "line"),
    [
        (1, ADVISORY),
        (1, "CVE-2026-0001: recorded for decoder > decoder 7.1.4, is no longer reported"),
        (2, "unanswered: OSV could not be asked. Nothing is known, which is not a pass."),
        (3, "the pin file or the record is incomplete: accounted.tsv line 9 is not an id"),
    ],
)
def test_advisories_that_do_not_pass_refuse_the_release_in_their_own_words(
    monkeypatch: pytest.MonkeyPatch, code: int, line: str
) -> None:
    _advisories(monkeypatch, code, line)

    with pytest.raises(release.ReleaseFailed) as refused:
        release.check_the_shipped_advisories()

    assert line in str(refused.value)
    assert "scripts/shipped_advisories_accounted.tsv" in str(refused.value)


def test_a_long_list_of_advisories_is_cut_and_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    _advisories(monkeypatch, 1, *(f"CVE-2026-000{at}: decoder" for at in range(8)))

    with pytest.raises(release.ReleaseFailed, match="CVE-2026-0004: decoder and 3 more"):
        release.check_the_shipped_advisories()


def test_advisories_that_pass_say_how_many_were_asked() -> None:
    assert release.check_the_shipped_advisories() == "no advisory names a pinned version (3 asked)"


def test_a_dry_run_names_the_advisories_among_what_refuses_it(
    tmp_path: Path,
    signer: Signer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = _suite(_run())
    monkeypatch.setattr(release, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(release, "CHANGELOG", _changelog(tmp_path))
    monkeypatch.setattr(release, "run_gh", lambda args, stdin, **_kwargs: gh(args, stdin))
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_notices", lambda: None)
    monkeypatch.setattr(release, "_git", lambda _repo, *_args: _Head())
    _advisories(monkeypatch, 1, ADVISORY)

    assert release.main(["--publish", "--dry-run"]) == 1
    said = capsys.readouterr()
    assert "refused  the shipped tools' advisories: The advisories against" in said.out
    assert ADVISORY in said.out
    assert "the shipped tools' advisories, the tag, the signed files" in said.err


def test_a_publish_with_an_advisory_nobody_judged_stops_before_it_builds(
    signer: Signer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tag and the suite are in order here: the advisory alone refuses it."""
    gh = _github(None)
    gh.documents.update(_suite(_run()).documents)
    monkeypatch.setattr(release, "run_gh", lambda args, stdin, **_kwargs: gh(args, stdin))
    monkeypatch.setattr(release, "_git", lambda _repo, *_args: _Head())
    monkeypatch.setattr(release, "check_the_changelog", lambda **_kwargs: "")
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_notices", lambda: None)
    monkeypatch.setattr(release.sys, "platform", "win32")
    monkeypatch.setattr(release, "build", lambda **_kwargs: pytest.fail("built with an advisory"))
    _advisories(monkeypatch, 1, ADVISORY)

    assert release.main(["--publish"]) == 1
    assert ADVISORY in capsys.readouterr().err
    assert gh.writes() == []


def test_a_publish_without_its_tag_stops_before_it_builds(
    signer: Signer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gh = _suite(_run())
    monkeypatch.setattr(release, "run_gh", lambda args, stdin, **_kwargs: gh(args, stdin))
    monkeypatch.setattr(release, "_git", lambda _repo, *_args: _Head())
    monkeypatch.setattr(release, "check_the_changelog", lambda **_kwargs: "")
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_notices", lambda: None)
    monkeypatch.setattr(release.sys, "platform", "win32")
    monkeypatch.setattr(release, "build", lambda **_kwargs: pytest.fail("built with no tag"))

    assert release.main(["--publish"]) == 1
    assert "no tag" in capsys.readouterr().err


def test_a_build_names_the_older_desktop_copies_before_it_removes_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import release_artefacts

    older, own = "Sift-0.0.1-x64-setup.exe", f"Sift-{release.VERSION}-x64-setup.exe"
    for name in (older, own, "Sift-notes.txt"):
        (tmp_path / name).write_bytes(b"kept")
    monkeypatch.setattr(release_artefacts, "_desktop", lambda: tmp_path)

    release_artefacts.say_what_leaves_the_desktop(release.VERSION)
    said = capsys.readouterr().out
    assert older in said and own not in said
    assert len(list(tmp_path.iterdir())) == 3

    (tmp_path / older).unlink()
    release_artefacts.say_what_leaves_the_desktop(release.VERSION)
    assert capsys.readouterr().out == ""
    monkeypatch.setattr(release_artefacts, "_desktop", lambda: None)
    release_artefacts.say_what_leaves_the_desktop(release.VERSION)
    assert capsys.readouterr().out == ""


def test_the_github_cli_is_the_one_release_gh_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELEASE_GH", sys.executable)
    assert Path(release.gh_program()) == Path(sys.executable)
    monkeypatch.setenv("RELEASE_GH", "a-program-nobody-has")
    with pytest.raises(release.ReleaseFailed, match="RELEASE_GH"):
        release.gh_program()


def test_the_notes_reach_the_github_cli_with_the_line_endings_they_have(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RELEASE_GH", sys.executable)
    notes = "one\n\u2728 two\n"
    said = "import sys; print(ascii(sys.stdin.buffer.read())); print('second')"

    done = release.run_gh(["-c", said], notes, where=tmp_path)

    assert done == (0, f"{notes.encode()!r}\nsecond\n", "")


COMMIT = "c0ffee" * 6 + "c0ff"


class _Head:
    returncode = 0
    stdout = f"{COMMIT}\n"
    stderr = ""


def _run(**given: Any) -> dict[str, Any]:
    """A whole run of the suite. The clone's names all stand for COMMIT here, its tree as well."""
    run = {
        "id": 7,
        "head_commit": {"id": COMMIT, "tree_id": COMMIT},
        "event": "push",
        "path": ".github/workflows/suite.yml",
        "conclusion": "success",
    }
    return {**run, "html_url": f"https://github.com/{REPOSITORY}/actions/runs/{run['id']}", **given}


def _suite(run: dict[str, Any] | None) -> FakeGh:
    """GitHub with a record of this run for the tree, or with none."""
    runs = release.whole_runs
    record = {"name": f"{runs.RECORD}{COMMIT}", "workflow_run": {"id": 7}}
    return FakeGh(
        {
            runs.records_path(REPOSITORY, COMMIT): {"artifacts": [record] if run else []},
            runs.run_path(REPOSITORY, 7): run,
        }
    )


def test_a_tree_the_whole_suite_passed_may_be_published(signer: Signer) -> None:
    gh = _suite(_run())

    release.check_the_suite(gh, COMMIT)

    (read, _stdin), *_others = gh.calls
    # The query as fields: a `&` on the line would end the command in a Windows shell.
    assert read == [
        "api",
        "--method",
        "GET",
        f"repos/{REPOSITORY}/actions/artifacts",
        "-f",
        f"name=whole-run-{COMMIT}",
        "-f",
        "per_page=100",
    ]


def test_the_tree_is_asked_for_and_not_the_commit(
    signer: Signer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A commit over a tree that already passed owes no run of its own."""
    names = {f"{COMMIT}^{{tree}}": "7ree" * 10, "HEAD^{tree}": "7ree" * 10}
    monkeypatch.setattr(release, "_names", names.__getitem__)
    for commit in (COMMIT, None):
        gh = FakeGh({})
        with pytest.raises(release.ReleaseFailed, match="on the tree 7ree7ree7ree"):
            release.check_the_suite(gh, commit)
        assert f"name=whole-run-{'7ree' * 10}" in gh.calls[0][0]


@pytest.mark.parametrize(
    "run", [None, _run(conclusion="failure"), _run(conclusion=None), _run(event="pull_request")]
)
def test_a_tree_the_whole_suite_has_not_passed_is_refused(
    signer: Signer, run: dict[str, Any] | None
) -> None:
    with pytest.raises(
        release.ReleaseFailed,
        match=r"the newest whole run of suite\.yml on the tree \w+ has not passed",
    ):
        release.check_the_suite(_suite(run), COMMIT)


class _Refused:
    """A GitHub CLI whose every read fails for a reason that is not "not found"."""

    def __call__(self, args: list[str], stdin: str | None) -> Any:
        return release.GhRun(1, "", "gh: Resource not accessible by this login (HTTP 403)")


def test_a_call_that_fails_is_told_in_its_own_words_and_not_as_a_tree_that_has_not_passed(
    signer: Signer,
) -> None:
    with pytest.raises(release.ReleaseFailed) as failed:
        release.check_the_suite(_Refused(), COMMIT)

    assert "gh api" in str(failed.value) and "HTTP 403" in str(failed.value)
    assert "has not passed" not in str(failed.value)


def test_no_record_may_also_be_a_login_that_cannot_see_the_runs(signer: Signer) -> None:
    with pytest.raises(release.ReleaseFailed, match="this login cannot see the repository's runs"):
        release.check_the_suite(FakeGh({}), COMMIT)


def _only_asks(monkeypatch: pytest.MonkeyPatch, gh: Any) -> None:
    """`--check-suite` on a device that cannot build, with every other step a failure."""
    monkeypatch.setattr(release, "run_gh", lambda args, stdin, **_kwargs: gh(args, stdin))
    monkeypatch.setattr(release, "_git", lambda _repo, *_args: _Head())
    monkeypatch.setattr(release.sys, "platform", "linux")  # not Windows
    for step in ("check_the_changelog", "check_the_tree", "check_the_notices", "build", "publish"):
        monkeypatch.setattr(
            release, step, lambda *_args, _step=step, **_kwargs: pytest.fail(f"ran {_step}")
        )
    monkeypatch.setattr(release, "sign_what_is_built", lambda **_kwargs: pytest.fail("signed"))


def test_check_suite_asks_for_the_tree_and_says_the_run_that_passed(
    signer: Signer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gh = _suite(_run())
    _only_asks(monkeypatch, gh)

    assert release.main(["--check-suite"]) == 0

    assert f"name=whole-run-{COMMIT}" in gh.calls[0][0]
    assert gh.writes() == []
    assert f"https://github.com/{REPOSITORY}/actions/runs/7" in capsys.readouterr().out


def test_check_suite_refuses_a_tree_that_has_not_passed(
    signer: Signer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _only_asks(monkeypatch, _suite(_run(conclusion="failure")))

    assert release.main(["--check-suite"]) == 1

    said = capsys.readouterr().err
    assert "Nothing was built or sent" in said and "has not passed" in said


def test_check_suite_says_a_failed_call_apart_from_a_refusal(
    signer: Signer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _only_asks(monkeypatch, _Refused())

    assert release.main(["--check-suite"]) == 1

    said = capsys.readouterr().err
    assert "HTTP 403" in said and "has not passed" not in said


def test_check_suite_beside_publish_still_only_asks(
    signer: Signer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The launcher that publishes puts `--publish` in front of whatever it is given."""
    gh = _suite(_run())
    _only_asks(monkeypatch, gh)

    assert release.main(["--publish", "--check-suite"]) == 0

    assert gh.writes() == []
    assert "The whole suite passed on this tree" in capsys.readouterr().out


@pytest.mark.parametrize("other", ["--no-sign", "--dry-run", "--no-build", "--packages-only"])
def test_check_suite_goes_with_nothing_that_builds_or_sends(other: str) -> None:
    with pytest.raises(SystemExit):
        release.main(["--publish", "--check-suite", other])


def test_a_publish_stops_before_it_builds_when_the_suite_is_red(
    tmp_path: Path, signer: Signer, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = _suite(_run(conclusion="failure"))
    monkeypatch.setattr(release, "run_gh", lambda args, stdin, **_kwargs: gh(args, stdin))
    monkeypatch.setattr(release, "_git", lambda _repo, *_args: _Head())
    monkeypatch.setattr(release, "check_the_changelog", lambda **_kwargs: "")
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_notices", lambda: None)
    monkeypatch.setattr(release.sys, "platform", "win32")
    monkeypatch.setattr(release, "build", lambda **_kwargs: pytest.fail("built an ungreen commit"))
    monkeypatch.setattr(release, "publish", lambda **_kwargs: pytest.fail("published it"))

    assert release.main(["--publish"]) == 1
    assert gh.writes() == []


def test_a_build_for_this_device_never_asks_the_suite(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[bool] = []
    monkeypatch.setattr(release, "check_the_changelog", lambda **_kwargs: "")
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_suite", lambda: pytest.fail("asked the suite"))
    monkeypatch.setattr(release, "check_the_notices", lambda: pytest.fail("asked the notices"))
    monkeypatch.setattr(release.sys, "platform", "win32")
    monkeypatch.setattr(release, "build", lambda **given: built.append(given["no_sign"]))

    assert release.main(["--no-sign"]) == 0
    assert built == [True]


def test_a_signed_build_stops_before_it_builds_while_a_licence_is_unrecorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unrecorded() -> None:
        raise release.ReleaseFailed("records no licence or source for tool 1.0: libunknown")

    monkeypatch.setattr(release, "check_the_changelog", lambda **_kwargs: "")
    monkeypatch.setattr(release, "check_the_tree", lambda **_kwargs: None)
    monkeypatch.setattr(release, "check_the_notices", unrecorded)
    monkeypatch.setattr(release.sys, "platform", "win32")
    monkeypatch.setattr(
        release, "build", lambda **_kwargs: pytest.fail("built without its notices")
    )

    assert release.main([]) == 1
