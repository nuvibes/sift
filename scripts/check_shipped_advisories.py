#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ask OSV about every program the installer ships, and every library inside one, at its pinned version.

The locked Python and npm packages have their own audits; the programs in scripts/vendor_manifest.json
do not, and an advisory can land against a pinned version nobody has touched. Each top-level entry
says how OSV is asked about it (`advisories`: an ecosystem and package name, a source commit, or why
it cannot be asked); a library listed in an entry's `inside` is asked about by its PyPI or Go name,
or by commit, where the pin records one. Each request carries a public name and version and nothing
else. Everything that cannot be asked is printed with the reason, never skipped.

    python scripts/check_shipped_advisories.py

An advisory judged and passed for now is one line of scripts/shipped_advisories_accounted.tsv: its
id, what it ships in as the table prints it, the pinned version it was judged at, why, and what takes
the line out. A line passes its id for that version only, and a line OSV no longer reports, or whose
version is no longer the pinned one, fails the run, so the record cannot outlive what it describes.

Exit 0 when nothing is reported, 1 when an advisory names a pinned version or a line of the record
is stale, 2 when OSV could not be asked (nothing is known, which is not a pass), 3 when an entry
does not say how it is asked or the record cannot be read.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "scripts" / "vendor_manifest.json"
ACCOUNTED = ROOT / "scripts" / "shipped_advisories_accounted.tsv"

#: OSV's batch query: up to a thousand questions in one request.
OSV_BATCH = "https://api.osv.dev/v1/querybatch"
BATCH = 1000
ASK_SECONDS = 60

_COMMIT = re.compile(r"[0-9a-f]{40}")
_RELEASE = re.compile(r"v?\d+(\.\d+)*([.-]?[0-9A-Za-z]+)*")
_PYPI = "https://pypi.org/project/"
_CRATES = "https://static.crates.io/crates/"


class Unanswered(Exception):
    """OSV could not be asked, or answered with something that is not an answer."""


class Unsaid(Exception):
    """An entry of the pin file does not say how OSV is asked about it, or the record is unreadable."""


@dataclass(frozen=True)
class Judged:
    """One line of the record: an advisory passed for one pinned version of one thing."""

    ident: str
    what: str
    version: str
    why: str
    until: str


@dataclass(frozen=True)
class Ask:
    shipped_in: str
    component: str
    version: str
    query: dict[str, Any] | None
    reason: str = ""

    @property
    def what(self) -> str:
        return f"{self.shipped_in} > {self.component}"

    @property
    def shown(self) -> str:
        if self.query is None:
            return "not asked"
        if "commit" in self.query:
            return f"commit {self.query['commit'][:12]}"
        return f"{self.query['package']['ecosystem']} {self.query['package']['name']}"


def _pypi_version(version: str) -> str:
    """PyPI's normal form: a date version's leading zeros dropped (2026.08.19 is 2026.8.19)."""
    return ".".join(str(int(part)) if part.isdigit() else part for part in version.split("."))


def _package(ecosystem: str, name: str, version: str) -> dict[str, Any]:
    if ecosystem == "PyPI":
        version = _pypi_version(version)
    elif ecosystem == "Go":
        version = version.removeprefix("go").removeprefix("v")
    return {"package": {"ecosystem": ecosystem, "name": name}, "version": version}


def _entry_ask(name: str, version: str, said: Any) -> Ask:
    if not isinstance(said, dict):
        raise Unsaid(
            f"{name} has no `advisories`: say how OSV is asked about it, or why it cannot be"
        )
    if isinstance(said.get("commit"), str) and _COMMIT.fullmatch(said["commit"]):
        return Ask(name, name, version, {"commit": said["commit"]})
    if isinstance(said.get("ecosystem"), str) and isinstance(said.get("name"), str):
        return Ask(name, name, version, _package(said["ecosystem"], said["name"], version))
    if isinstance(said.get("not_asked"), str) and said["not_asked"]:
        return Ask(name, name, version, None, said["not_asked"])
    raise Unsaid(f"{name}'s `advisories` names no ecosystem, commit or reason")


def _inside_ask(shipped_in: str, library: dict[str, Any], go: bool) -> Ask:
    name, version = str(library.get("name", "")), str(library.get("version", ""))
    source = str(library.get("source", ""))
    said = library.get("advisories")
    if isinstance(said, dict):
        # A library whose source is not the index OSV files it under says so itself.
        asked = _entry_ask(name, version, said)
        return Ask(shipped_in, name, version, asked.query, asked.reason)
    if _COMMIT.fullmatch(version):
        return Ask(shipped_in, name, version, {"commit": version})
    if go and name == "Go standard library":
        return Ask(shipped_in, name, version, _package("Go", "stdlib", version))
    if not _RELEASE.fullmatch(version):
        return Ask(shipped_in, name, version, None, "its version is not recorded")
    if source.startswith(_PYPI):
        package = source[len(_PYPI) :].strip("/")
        return Ask(shipped_in, name, version, _package("PyPI", package, version))
    if source.startswith(_CRATES):
        crate = source[len(_CRATES) :].split("/")[0]
        return Ask(shipped_in, name, version, _package("crates.io", crate, version))
    if go and "/" in name and "." in name.split("/")[0]:
        return Ask(shipped_in, name, version, _package("Go", name, version))
    return Ask(
        shipped_in,
        name,
        version,
        None,
        "a release with no commit recorded, and no package index OSV reads named as its source",
    )


def asks(manifest: dict[str, Any]) -> list[Ask]:
    """Every question, in the order the pin file lists what ships."""
    found: list[Ask] = []
    sections = ("tools", "built", "libraries", "wheels")
    for entry in (one for section in sections for one in manifest.get(section, [])):
        name = str(entry.get("name") or entry.get("package"))
        found.append(_entry_ask(name, str(entry["version"]), entry.get("advisories")))
        go = "go" in entry
        found += [_inside_ask(name, library, go) for library in entry.get("inside", [])]
    runtime = manifest.get("cpp_runtime")
    if isinstance(runtime, dict):
        found.append(
            _entry_ask(str(runtime["name"]), str(runtime["version"]), runtime.get("advisories"))
        )
    return found


def _post(address: str, body: bytes) -> bytes:
    request = urllib.request.Request(  # noqa: S310 (the address is the https constant above)
        address, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=ASK_SECONDS) as answer:  # noqa: S310
        return bytes(answer.read())


def answers(
    questions: list[dict[str, Any]], post: Callable[[str, bytes], bytes]
) -> list[list[str]]:
    """The advisory ids OSV names for each question, in order."""
    ids: list[list[str]] = []
    for start in range(0, len(questions), BATCH):
        chunk = questions[start : start + BATCH]
        try:
            said = json.loads(post(OSV_BATCH, json.dumps({"queries": chunk}).encode("utf-8")))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            raise Unanswered(f"OSV could not be asked: {error}") from error
        results = said.get("results") if isinstance(said, dict) else None
        if not isinstance(results, list) or len(results) != len(chunk):
            raise Unanswered("OSV answered with something that is not one result per question")
        for result in results:
            vulns = result.get("vulns") if isinstance(result, dict) else None
            ids.append(sorted(str(one["id"]) for one in vulns or [] if isinstance(one, dict)))
    return ids


def accounted(path: Path) -> list[Judged]:
    """The record's lines. A line that is not five filled columns stops the run."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise Unsaid(f"{path.name} cannot be read: {error}") from error
    found: list[Judged] = []
    for at, line in enumerate(lines, start=1):
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 5 or not all(part.strip() for part in parts):
            raise Unsaid(
                f"{path.name} line {at} is not an id, what it ships in, its version, why it is "
                "passed and what takes it out, with a tab between each"
            )
        found.append(Judged(*parts))
    return found


def report(
    asked: Iterable[Ask], found: list[list[str]], judged: list[Judged], say: Callable[[str], None]
) -> list[str]:
    """Say the table; hand back one line per advisory not judged and per line of the record that
    no longer holds."""
    reported: list[str] = []
    met: set[Judged] = set()
    pinned: set[tuple[str, str]] = set()
    questions = iter(found)
    for one in asked:
        if one.query is None:
            say(f"  not asked  {one.what} {one.version}: {one.reason}")
            continue
        pinned.add((one.what, one.version))
        ids = next(questions)
        passed = {j.ident: j for j in judged if (j.what, j.version) == (one.what, one.version)}
        new = [i for i in ids if i not in passed]
        met.update(passed[i] for i in ids if i in passed)
        state = "ADVISORY" if new else ("known" if ids else "clean")
        say(f"  {state:9}  {one.what} {one.version} ({one.shown})")
        reported += [
            f"{i}: {one.component} {one.version}, shipped in {one.shipped_in}" for i in new
        ]
    for line in judged:
        if line in met:
            continue
        if (line.what, line.version) in pinned:
            reason = "is no longer reported: delete its line"
        else:
            reason = "is not asked about at that version now: judge it again or delete its line"
        reported.append(f"{line.ident}: recorded for {line.what} {line.version}, {reason}")
    return reported


def judge(
    post: Callable[[str, bytes], bytes] = _post,
    manifest_path: Path = MANIFEST,
    accounted_path: Path = ACCOUNTED,
    say: Callable[[str], None] = print,
) -> tuple[int, list[str]]:
    """The exit code, and the lines that say why: the table itself goes to `say`."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    try:
        asked = asks(manifest)
        judged = accounted(accounted_path)
    except Unsaid as unsaid:
        return 3, [f"the pin file or the record is incomplete: {unsaid}"]
    questions = [one.query for one in asked if one.query is not None]
    try:
        found = answers(questions, post)
    except Unanswered as unanswered:
        return 2, [
            f"unanswered: {unanswered}. Nothing is known about the shipped tools, which is not a pass."
        ]
    reported = report(asked, found, judged, say)
    if reported:
        return 1, reported
    return 0, [f"no advisory names a pinned version ({len(questions)} asked)"]


def main(
    post: Callable[[str, bytes], bytes] = _post,
    manifest_path: Path = MANIFEST,
    accounted_path: Path = ACCOUNTED,
) -> int:
    code, lines = judge(post, manifest_path, accounted_path)
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
