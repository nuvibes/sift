#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLATFORM = "x86_64-pc-windows-msvc"


def declared_python() -> str:
    return (ROOT / ".python-version").read_text(encoding="utf-8").strip()


def resolve(py: str, extras: list[str]) -> list[tuple[str, str]]:
    with tempfile.NamedTemporaryFile("r", suffix=".txt", delete=False) as tmp:
        out = Path(tmp.name)
    cmd = [
        "uv",
        "pip",
        "compile",
        str(ROOT / "pyproject.toml"),
        "--python-platform",
        PLATFORM,
        "--python-version",
        py,
        "--no-header",
        "-q",
        "-o",
        str(out),
    ]
    for e in extras:
        cmd += ["--extra", e]
    proc = subprocess.run(cmd, capture_output=True, encoding="utf-8")
    if proc.returncode != 0:
        raise SystemExit(f"\n  resolution failed for {py} / {PLATFORM}:\n{proc.stderr}\n")
    pins = []
    for line in out.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9._-]+)==([^\s;]+)", line.split("#")[0].strip())
        if m:
            pins.append((m.group(1), m.group(2)))
    out.unlink(missing_ok=True)
    return pins


def usable_wheel(files: list[str], cp: str) -> str | None:
    for fn in files:
        parts = fn[:-4].split("-")
        if len(parts) < 3:
            continue
        pytags, abitags, plat = parts[-3], parts[-2], parts[-1]
        if plat != "win_amd64" and plat != "any":
            continue
        for tag in pytags.split("."):
            if tag in (f"cp{cp}", "py3", "cp3"):
                return fn
            if "abi3" in abitags and tag.startswith("cp3"):
                try:
                    if int(tag[2:]) <= int(cp):
                        return fn
                except ValueError:
                    pass
    return None


LOOKUP_ATTEMPTS = 3


def check(item: tuple[str, str], cp: str) -> tuple[str, str, str, str]:
    name, version = item
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    data = None
    for attempt in range(LOOKUP_ATTEMPTS):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = json.load(r)
            break
        except Exception as exc:
            if attempt + 1 == LOOKUP_ATTEMPTS:
                return (name, version, "LOOKUP-FAILED", str(exc))
            time.sleep(2**attempt)
    if data is None:
        return (name, version, "LOOKUP-FAILED", "no answer")
    wheels = [f["filename"] for f in data["urls"] if f["filename"].endswith(".whl")]
    if not wheels:
        return (name, version, "SOURCE-ONLY", "no wheel published at all")
    hit = usable_wheel(wheels, cp)
    if hit:
        return (name, version, "OK", hit)
    return (name, version, "NO-WINDOWS-WHEEL", "; ".join(wheels[:3]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python-version", default=declared_python())
    ap.add_argument("--extra", action="append", default=[])
    args = ap.parse_args()
    major, minor = args.python_version.split(".")[:2]
    cp = major + minor

    pins = resolve(args.python_version, args.extra)
    label = f"{args.python_version} / {PLATFORM}" + (
        f" +{','.join(args.extra)}" if args.extra else ""
    )
    print(f"{len(pins)} packages resolved for {label}")

    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(lambda p: check(p, cp), pins))

    bad = [r for r in results if r[2] != "OK"]
    for name, version, status, detail in bad:
        print(f"  {status:18} {name}=={version}   {detail[:100]}")
    unverified = [r for r in bad if r[2] == "LOOKUP-FAILED"]
    unusable = [r for r in bad if r[2] != "LOOKUP-FAILED"]
    if unusable:
        print(
            f"\n{len(unusable)} package(s) cannot be installed on Windows at {args.python_version}."
        )
    if unverified:
        print(f"\n{len(unverified)} package(s) could not be looked up; run this again.")
    if bad:
        return 1
    print("every resolved package has a usable Windows x64 wheel")
    return 0


if __name__ == "__main__":
    sys.exit(main())
