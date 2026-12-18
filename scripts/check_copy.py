#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copy rules over everything a person reads, with no error or warning anywhere.

The rules are the `copy_rules` lists in `tests/gates/data/vocabulary.json`, written as Vale rules by
`docs_generate.py` (styles/Sift/You.yml, Fluff.yml ...), plus the changelog's own style
(styles/SiftChangelog). Vale reads prose files, so the copy in code is written out first, one
string to a paragraph, and each finding is mapped back to the file and line it is written on:

- the client and the desktop shell: every string `frontend/scripts/lib/copy.js` finds
  (`frontend/scripts/copy_dump.js`);
- the server: every string `tests/gates/server_copy.py` finds. That reader decides what reaches a
  screen by where a string is written: a copy argument (`detail=`, `label=`, `help=` ...), a
  refusal raised to a request, a task's note, a History sentence. A log call, a docstring and a
  builtin exception's message are not copy. A sentence-shaped string neither rule places is listed
  as unknown by `--findings`, never counted;
- the docs pages and the settings openings, as written (a generated page repeats the registry);
- README, CONTRIBUTING, ARCHITECTURE and SECURITY, and the changelog from Unreleased down to the
  first released section after 0.2.4. Older sections stay as published.

Errors and warnings are held at zero in every area: one anywhere fails the gate, listed with its
file and line. A suggestion is shown by `--findings` and `--area` and never fails anything. A settings row's
shape (`row_shape`) is listed here too, and counted by the settings gate (the registry) and
`frontend/scripts/check_vocabulary.js` (the panes).

    python scripts/check_copy.py                   the gate
    python scripts/check_copy.py --area server     every finding in one area, suggestions too
    python scripts/check_copy.py --findings DIR    one file per area, with counts per file
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import copy_extract  # noqa: E402
import docs_vale_rules  # noqa: E402
from tests.gates import vocabulary  # noqa: E402

SITE = ROOT / "docs-site"
VALE_VERSION = "3.24.0"
COUNTED = ("error", "warning")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    level: str
    text: str
    area: str

    def __str__(self) -> str:
        words = " ".join(self.text.split())
        return f"{self.path}:{self.line} | {self.rule} | {self.level} | {words}"


def vale_binary() -> str:
    import check_docs

    found = check_docs.vale_binary()
    if found is None:
        raise SystemExit(
            f"Vale {VALE_VERSION} is not installed: put it on PATH or name it in DOCS_VALE"
        )
    version = subprocess.run([found, "--version"], capture_output=True, text=True, check=False)
    if VALE_VERSION not in version.stdout:
        raise SystemExit(f"Vale is {version.stdout.strip()!r}; copy is checked with {VALE_VERSION}")
    return found


def run_vale(config: Path, targets: list[str], cwd: Path) -> dict[str, list[dict[str, object]]]:
    command = [vale_binary(), "--config", str(config), "--output", "JSON"]
    command += ["--minAlertLevel", "suggestion", *targets]
    run = subprocess.run(command, capture_output=True, text=True, cwd=cwd, check=False)
    try:
        alerts: dict[str, list[dict[str, object]]] = json.loads(run.stdout or "{}")
    except json.JSONDecodeError as error:
        raise SystemExit(f"Vale did not answer: {run.stderr.strip()[:300]}") from error
    if run.returncode not in (0, 1):
        raise SystemExit(f"Vale failed: {run.stderr.strip()[:300]}")
    return alerts


def _level(alert: dict[str, object]) -> str:
    return str(alert["Severity"])


def written_out(folder: Path, areas: set[str]) -> tuple[list[Finding], list[str]]:
    """Vale over the copy written out of code and the root files; the proof's misses, if any."""
    written = copy_extract.write(folder, areas)
    config = folder / ".vale.ini"
    config.write_text(copy_extract.vale_config(SITE / "styles"), encoding="utf-8")
    alerts = run_vale(config, ["."], folder)
    found: list[Finding] = []
    proof: list[tuple[int, str]] = []
    for name, hits in alerts.items():
        key = Path(name).as_posix().removeprefix("./")
        for hit in hits:
            line = int(str(hit["Line"]))
            if key == copy_extract.PROOF:
                proof.append((line, str(hit["Check"])))
                continue
            where = written[key].at(line)
            if where is not None:
                found.append(
                    Finding(
                        where.path,
                        where.line,
                        str(hit["Check"]),
                        _level(hit),
                        where.text,
                        where.area,
                    )
                )
    return found, copy_extract.proof_misses(written[copy_extract.PROOF], proof)


def docs_pages() -> list[Finding]:
    """The copy rules over the docs pages as written. Every other docs rule is `check_docs.py`'s."""
    vocab = vocabulary.load()
    checks = docs_vale_rules.copy_checks(vocab)
    alerts = run_vale(SITE / ".vale.ini", ["src/content/docs", "openings"], SITE)
    found: list[Finding] = []
    for name, hits in alerts.items():
        page = SITE / Path(name)
        text = page.read_text(encoding="utf-8").splitlines()
        if text and any(copy_extract.GENERATED in line for line in text[:8]):
            continue
        for hit in hits:
            if hit["Check"] in checks:
                line = int(str(hit["Line"]))
                found.append(
                    Finding(
                        page.relative_to(ROOT).as_posix(),
                        line,
                        str(hit["Check"]),
                        _level(hit),
                        text[line - 1] if line <= len(text) else "",
                        "docs",
                    )
                )
    return found


def row_findings(areas: set[str]) -> list[Finding]:
    """A settings row's shape, listed for the areas that hold rows (counted by their own gates)."""
    shape = vocabulary.row_shape()
    levels = shape["levels"]
    # A label the settings gate allows past the word limit, by its words (that gate proves them).
    longer = set(shape["labels_allowed_longer"].values())
    found: list[Finding] = []
    for piece in copy_extract.rows(areas):
        for fault in vocabulary.row_faults(piece.kind, piece.text):
            if fault == "label_words" and piece.kind == "label" and piece.text in longer:
                continue
            found.append(
                Finding(
                    piece.path, piece.line, f"row.{fault}", levels[fault], piece.text, piece.area
                )
            )
    return found


def everything(areas: set[str]) -> tuple[list[Finding], list[str]]:
    """Every finding in the areas named, and the Vale proof's misses."""
    with tempfile.TemporaryDirectory(prefix="sift-copy-") as scratch:
        found, misses = written_out(Path(scratch), areas)
    if "docs" in areas:
        found += docs_pages()
    order = {"error": 0, "warning": 1, "suggestion": 2}
    found.sort(key=lambda one: (one.area, one.path, one.line, order.get(one.level, 3), one.rule))
    return found, misses


def counts(found: list[Finding]) -> dict[str, dict[str, int]]:
    """Errors and warnings per file, from the findings this gate counts (not a row's shape)."""
    out: dict[str, dict[str, int]] = {level: {} for level in COUNTED}
    for one in found:
        if one.level in COUNTED and not one.rule.startswith("row."):
            out[one.level][one.path] = out[one.level].get(one.path, 0) + 1
    return {level: dict(sorted(per.items())) for level, per in out.items()}


def gate(found: list[Finding], misses: list[str]) -> list[str]:
    """Every complaint: each error and warning (held at zero everywhere), and the proof's misses."""
    complaints = [f"the copy rules read differently in Vale: {miss}" for miss in misses]
    faults = [one for one in found if one.level in COUNTED and not one.rule.startswith("row.")]
    if faults:
        complaints.append(
            f"copy: {len(faults)} errors and warnings, and the copy rules allow none. Rewrite each:"
        )
        complaints += [f"  {one}" for one in faults]
    return complaints


def write_findings(folder: Path, found: list[Finding], unknown: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for area in copy_extract.AREAS:
        mine = [one for one in found if one.area == area]
        per: dict[str, Counter[str]] = {}
        for one in mine:
            per.setdefault(one.path, Counter())[one.level] += 1
        head = [f"# {area}: {len(mine)} findings", "# file | errors | warnings | suggestions"]
        head += [
            f"# {path} | {c['error']} | {c['warning']} | {c['suggestion']}"
            for path, c in sorted(per.items())
        ]
        body = [str(one) for one in mine]
        (folder / f"{area}.txt").write_text(
            "\n".join([*head, "", *body]) + "\n", encoding="utf-8", newline="\n"
        )
    (folder / "server-unknown.txt").write_text(
        "\n".join(unknown) + "\n", encoding="utf-8", newline="\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--area", choices=copy_extract.AREAS)
    parser.add_argument("--findings", type=Path)
    args = parser.parse_args(argv)
    areas = {args.area} if args.area else set(copy_extract.AREAS)
    found, misses = everything(areas)
    found += row_findings(areas)
    if args.area:
        for one in sorted(found, key=lambda one: (one.path, one.line)):
            print(one)
        print(
            f"copy: {args.area}: "
            + ", ".join(f"{n} {lv}s" for lv, n in Counter(o.level for o in found).items())
        )
        return 0
    if args.findings:
        write_findings(args.findings, found, copy_extract.unknown_server_sentences())
    complaints = gate(found, misses)
    for line in complaints:
        print(line)
    totals = Counter(one.level for one in found if not one.rule.startswith("row."))
    print(
        f"copy: {totals['error']} errors, {totals['warning']} warnings, {totals['suggestion']} suggestions"
    )
    return 1 if complaints else 0


if __name__ == "__main__":
    raise SystemExit(main())
