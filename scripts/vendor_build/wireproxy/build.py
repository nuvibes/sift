#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: The gVisor wireproxy pins misreads Windows' coarse clock and takes every acknowledgement for a loss

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MANIFEST = ROOT / "scripts" / "vendor_manifest.json"
VENDOR = ROOT / "vendor"

NAME = "wireproxy"

GO_VARIABLE = "SIFT_GO"

GO_DOWNLOADS = "https://go.dev/dl/"

KEPT_GO_SETTINGS = frozenset({"GOMODCACHE", "GOCACHE", "GOPATH", "GOPROXY", "GOSUMDB"})

Runner = Callable[[Sequence[str], Path, Mapping[str, str]], str]

STEP_TIMEOUT_S = 1800


class BuildRefused(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Pin:
    repository: str
    tag: str
    commit: str
    go: str
    version: str
    sha256: str
    file: str
    patches: tuple[tuple[Path, str], ...]


def read_pin(manifest: Path = MANIFEST) -> Pin:
    declared = json.loads(manifest.read_text(encoding="utf-8"))
    entries = [one for one in declared.get("built", []) if one.get("name") == NAME]
    if len(entries) != 1:
        raise BuildRefused(f"{manifest} has no single `built` entry named {NAME!r}.")
    (entry,) = entries
    if len(entry["patches"]) != 3:
        raise BuildRefused(
            f"the {NAME!r} entry names {len(entry['patches'])} patches; the recipe applies three."
        )
    source = entry["source"]
    return Pin(
        repository=str(source["repository"]),
        tag=str(source["tag"]),
        commit=str(source["commit"]),
        go=str(entry["go"]),
        version=str(entry["version"]),
        sha256=str(entry["sha256"]),
        file=str(entry["file"]),
        patches=tuple((ROOT / str(one["file"]), str(one["sha256"])) for one in entry["patches"]),
    )


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> str:
    done = subprocess.run(
        list(argv),
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=STEP_TIMEOUT_S,
    )
    if done.returncode != 0:
        said = (done.stdout + done.stderr).strip()
        raise BuildRefused(f"`{' '.join(argv)}` failed with exit {done.returncode}:\n{said}")
    return done.stdout


def go_environment(machine: Mapping[str, str]) -> dict[str, str]:
    kept = {
        key: value
        for key, value in machine.items()
        if not key.upper().startswith(("GO", "CGO_")) or key.upper() in KEPT_GO_SETTINGS
    }
    return {**kept, "GOENV": "off", "GOTOOLCHAIN": "local"}


def no_go(go_release: str) -> str:
    return (
        f"Go {go_release.removeprefix('go')} is needed to build the tunnel client: install it "
        f"from {GO_DOWNLOADS} and name its go.exe with --go or the {GO_VARIABLE} variable."
    )


def find_go(named: str | None, machine: Mapping[str, str], pin: Pin) -> str:
    chosen = named or machine.get(GO_VARIABLE) or shutil.which("go")
    if not chosen or not (Path(chosen).is_file() or shutil.which(chosen)):
        raise BuildRefused(no_go(pin.go))
    return chosen


def check_go(go: str, pin: Pin, runner: Runner, where: Path, env: Mapping[str, str]) -> None:
    said = runner([go, "version"], where, env).split()
    found = said[2] if len(said) > 2 and said[:2] == ["go", "version"] else " ".join(said)
    if found != pin.go:
        raise BuildRefused(
            f"{go} is {found or 'not a Go executable'}, and the pinned build is made with "
            f"{pin.go}: another release makes another file. {no_go(pin.go)}"
        )


def check_patches(pin: Pin) -> None:
    for patch, pinned in pin.patches:
        if not patch.is_file():
            raise BuildRefused(f"{patch} is missing.")
        got = digest(patch)
        if got != pinned:
            raise BuildRefused(
                f"{patch.name} is not the pinned patch (sha256 {got}, pinned {pinned}). A changed "
                "patch is a changed program: review it, build it, and pin both digests in "
                "scripts/vendor_manifest.json in one commit."
            )


def build(pin: Pin, go: str, work: Path, runner: Runner, machine: Mapping[str, str]) -> Path:
    env = go_environment(machine)
    check_go(go, pin, runner, work, env)
    check_patches(pin)
    (gomod, _), *after_vendoring = pin.patches

    source = work / NAME
    git = ["git", "-c", "core.autocrlf=false"]
    runner(
        [
            *git,
            "clone",
            "--quiet",
            "--config",
            "core.autocrlf=false",
            "--branch",
            pin.tag,
            "--depth",
            "1",
            pin.repository,
            str(source),
        ],
        work,
        env,
    )
    head = runner([*git, "rev-parse", "HEAD"], source, env).strip()
    if head != pin.commit:
        raise BuildRefused(
            f"{pin.repository} tag {pin.tag} is commit {head}, and the pinned build is from "
            f"{pin.commit}. A tag that moves is a different program: read what changed before "
            "moving the pin."
        )
    runner([*git, "apply", str(gomod)], source, env)

    modules = {**env, "GOFLAGS": "-mod=mod"}
    runner([go, "mod", "vendor"], source, modules)
    runner([go, "mod", "verify"], source, modules)
    for patch, _ in after_vendoring:
        runner([*git, "apply", "-p1", str(patch)], source, env)

    program = work / Path(pin.file).name
    compile_env = {
        **env,
        "CGO_ENABLED": "0",
        "GOOS": "windows",
        "GOARCH": "amd64",
        "GOFLAGS": "-mod=vendor",
        "GOPROXY": "off",
    }
    runner(
        [
            go,
            "build",
            "-trimpath",
            "-buildvcs=false",
            "-ldflags",
            f"-s -w -X main.version={pin.version} -X main.arch=amd64",
            "-o",
            str(program),
            "./cmd/wireproxy",
        ],
        source,
        compile_env,
    )
    if not program.is_file():
        raise BuildRefused(f"the build wrote nothing to {program}.")
    got = digest(program)
    if got != pin.sha256:
        raise BuildRefused(
            f"the build made a file with sha256 {got}, and the pinned one is {pin.sha256}. "
            "Nothing was installed. With the pinned Go release and these inputs the file is the "
            "same everywhere, so a different one means a different input: find it before pinning."
        )
    return program


def install(program: Path, pin: Pin, vendor: Path = VENDOR) -> Path:
    dest = vendor / pin.file
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(program, part)
    if digest(part) != pin.sha256:
        part.unlink()
        raise BuildRefused(f"the copy into {dest.parent} is not the file that was built.")
    part.replace(dest)
    return dest


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner = run,
    machine: Mapping[str, str] = os.environ,
) -> int:
    parser = argparse.ArgumentParser(
        description="Build Sift's tunnel client from its pinned source."
    )
    parser.add_argument("--go", help=f"the Go executable (else {GO_VARIABLE}, else go on PATH)")
    parser.add_argument(
        "--work",
        type=Path,
        help="an empty folder to build in (else a temporary one, removed after)",
    )
    args = parser.parse_args(argv)
    try:
        pin = read_pin()
        go = find_go(args.go, machine, pin)
        if args.work is not None:
            if args.work.exists() and any(args.work.iterdir()):
                raise BuildRefused(f"{args.work} is not empty.")
            args.work.mkdir(parents=True, exist_ok=True)
            dest = install(build(pin, go, args.work, runner, machine), pin)
        else:
            with tempfile.TemporaryDirectory(
                prefix="sift-wireproxy-", ignore_cleanup_errors=True
            ) as scratch:
                dest = install(build(pin, go, Path(scratch), runner, machine), pin)
    except BuildRefused as refused:
        print(f"\nThe tunnel client was not built.\n\n  {refused}\n", file=sys.stderr)
        return 1
    print(f"  {dest}\n  {pin.version}  sha256 {pin.sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
