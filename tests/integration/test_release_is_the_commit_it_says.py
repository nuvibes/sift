# SPDX-License-Identifier: AGPL-3.0-or-later
"""An installer is signed and published only as the commit it was built from."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import release  # noqa: E402
import release_origin  # noqa: E402

pytestmark = [pytest.mark.integration]

HEAD, OTHER = "a" * 40, "b" * 40


@pytest.fixture
def installer(tmp_path: Path) -> Path:
    made = tmp_path / f"Sift-{release.VERSION}-x64-setup.exe"
    made.write_bytes(b"an installer")
    return made


def test_an_installer_built_whole_from_this_commit_may_be_signed(installer: Path) -> None:
    release_origin.write_record(installer, commit=HEAD, clean=True)
    assert release_origin.why_not_this_commit(installer, HEAD) is None


@pytest.mark.parametrize(
    ("commit", "clean", "said"),
    [(OTHER, True, "not aaaaaaaaaaaa"), (HEAD, False, "did not match its commit")],
)
def test_one_built_from_anything_else_may_not(
    installer: Path, commit: str, clean: bool, said: str
) -> None:
    release_origin.write_record(installer, commit=commit, clean=clean)
    assert said in str(release_origin.why_not_this_commit(installer, HEAD))


def test_one_changed_since_or_with_no_record_may_not(installer: Path) -> None:
    assert "says which commit" in str(release_origin.why_not_this_commit(installer, HEAD))
    release_origin.write_record(installer, commit=HEAD, clean=True)
    installer.write_bytes(b"another installer")
    assert "not the file" in str(release_origin.why_not_this_commit(installer, HEAD))


def test_signing_what_an_earlier_run_built_asks_where_it_came_from(
    installer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installer.with_name(f"{installer.name}.sha256").write_text("x", encoding="utf-8")
    monkeypatch.setattr(release, "_names", lambda _what: HEAD)
    monkeypatch.setattr(release, "sign", lambda *_: pytest.fail("signed it"))
    with pytest.raises(release.ReleaseFailed, match="built from this commit"):
        release.sign_what_is_built(installer.parent)


@pytest.mark.parametrize(
    ("names", "said"),
    [
        ({"refs/tags/v1": "t", "refs/tags/v1^{commit}": HEAD, "HEAD": HEAD}, None),
        ({"refs/tags/v1": "u", "refs/tags/v1^{commit}": HEAD, "HEAD": HEAD}, "not the v1"),
        ({"refs/tags/v1": "t", "refs/tags/v1^{commit}": OTHER, "HEAD": HEAD}, "does not name"),
    ],
)
def test_the_tag_is_this_clones_and_names_what_is_checked_out(
    names: dict[str, str], said: str | None
) -> None:
    found = release_origin.why_not_this_tag({"object": {"sha": "t"}}, "v1", names.__getitem__)
    assert found is None if said is None else said in str(found)


def test_a_signed_build_reuses_no_tool_it_has_not_checked() -> None:
    with pytest.raises(release.ReleaseFailed, match="--skip-vendor"):
        release.build(skip_vendor=True, no_sign=False)


def test_what_builds_the_wheel_is_locked() -> None:
    """Anything a release downloads and runs is held to a version and a hash."""
    project: dict[str, Any] = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    locked = tomllib.loads((REPO / "uv.lock").read_text(encoding="utf-8"))
    names = {one["name"] for one in locked["package"]}
    grouped = " ".join(project["dependency-groups"][release_origin.PACKAGING])
    for needed in project["build-system"]["requires"]:
        assert needed in names
        assert needed in grouped
