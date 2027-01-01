# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

PACKAGING = "packaging"


def _digest(path: Path) -> str:
    with path.open("rb") as held:
        return hashlib.file_digest(held, "sha256").hexdigest()


def record_of(installer: Path) -> Path:
    return installer.with_name(f"{installer.name}.built-from.json")


def write_record(installer: Path, *, commit: str, clean: bool) -> Path:
    record = record_of(installer)
    said = {"sha256": _digest(installer), "commit": commit, "clean": clean}
    record.write_text(json.dumps(said, indent=2) + "\n", encoding="utf-8", newline="\n")
    return record


def why_not_this_commit(installer: Path, commit: str) -> str | None:
    record = record_of(installer)
    if not record.is_file():
        return f"nothing beside {installer.name} says which commit it was built from"
    said = json.loads(record.read_text(encoding="utf-8"))
    if said.get("sha256") != _digest(installer):
        return f"{installer.name} is not the file its record was written for"
    if said.get("commit") != commit:
        return f"{installer.name} was built from {str(said.get('commit'))[:12]}, not {commit[:12]}"
    if said.get("clean") is not True:
        return f"{installer.name} was built from a tree that did not match its commit"
    return None


def why_not_this_tag(answer: dict[str, object], tag: str, here: Callable[[str], str]) -> str | None:
    held = answer.get("object")
    there = held.get("sha") if isinstance(held, dict) else None
    if there != here(f"refs/tags/{tag}"):
        return f"{tag} on GitHub is not the {tag} in this clone"
    if here(f"refs/tags/{tag}^{{commit}}") != here("HEAD"):
        return f"{tag} does not name the commit checked out here"
    return None


def build_wheel(uv: str, python_version: str, root: Path, run: Callable[..., str]) -> Path:
    place = root / "build" / "packaging"
    locked, wheels = place / "requirements.txt", place / "wheels"
    run([uv, "venv", "--clear", "--python", python_version, str(place / "env")], where=root)
    for old in wheels.glob("*.whl"):
        old.unlink()
    export = ("export", "--frozen", "--only-group", PACKAGING, "--format", "requirements-txt")
    run([uv, *export, "-o", str(locked)], where=root)
    python = str(place / "env" / "Scripts" / "python.exe")
    run(
        [uv, "pip", "install", "--python", python, "--require-hashes", "-r", str(locked)],
        where=root,
    )
    run([python, "-m", "hatchling", "build", "-t", "wheel", "-d", str(wheels)], where=root)
    (made,) = wheels.glob("*.whl")
    return made
