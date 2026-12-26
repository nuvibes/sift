# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which jobs of the suite a push runs: the ones its change can reach.

    bash scripts/coverage_gates.sh --gates 16 > gates.txt
    python scripts/chosen.py decide gates.txt --event push --base <commit> [--output <file>]
    python scripts/chosen.py reds gates.txt --base <commit> --failed <folder> < pushes.txt

The change is every file that differs between the last whole run that passed and this commit, so a
job left out on one push is owed by the next. Anything not known to be out of a job's reach runs
it, and with no base every job runs. Prints what runs and what does not, with why, as Markdown.

Rule d, for a change inside slices, is worked out and printed and leaves nothing out. `reds` takes
what a whole run found red (every `*.gate-failed` under the folder) and the pushes since the base,
and prints which of those reds rule d would have left unseen.

Standard library only.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECONDS = ROOT / "scripts" / "coverage_gate_seconds.tsv"

#: The one test file with a job of its own (.github/scripts/shard_tests.py, ALONE).
ALONE = "tests/gates/test_authz_matrix.py"
#: The kinds of change known to reach only some jobs, and the jobs each reaches beside `quick`
#: and the jobs that hold a test reading its tree (`read_by`).
REACH = {"docs": (), "client": ("e2e",), "desktop": ("shipped",)}
NAMES = {"docs": "the docs", "client": "the client", "desktop": "the desktop shell"}
#: The kinds that leave jobs out today. The others are worked out and printed, as rule d is.
LIVE = ("docs",)
#: How a test names each tree: a folder in a path, and for the docs a document at the top.
READS = {
    "docs": re.compile(r"""["'/]docs(?:-site)?["'/]|\b[A-Z][A-Z_-]+\.md\b"""),
    "client": re.compile(r"""["'/]frontend["'/]"""),
    "desktop": re.compile(r"""["'/]desktop["'/]"""),
}
#: What puts a gate file in `quick`, which every push runs whole.
_IN_QUICK = "pytest.mark.unit"
#: What any slice reaches: the access rules, the assembly and the composition, by what a gate
#: measures. Rule d never leaves out a gate that measures one of these.
EVERY_SLICE_REACHES = ("sift.kernel.access", "sift.main", "sift.composition")

#: How a red in the job `shipped` is named among the red gates.
SHIPPED = "the job shipped"

_TEST = re.compile(r"(?:tests|src/sift/.+/tests)/(?:.+/)?test_\w+\.py")
_SLICE = re.compile(r"src/sift/slices/(\w+)/")
_IMPORTED_SLICES = re.compile(r"\bsift\.slices(?:\.(\w+)| import (\([^)]+\)|.+))")


@dataclass
class Gate:
    label: str
    shard: int
    paths: list[str] = field(default_factory=list)
    measures: list[str] = field(default_factory=list)

    def names(self, path: str) -> bool:
        return any(path == one or path.startswith(f"{one.rstrip('/')}/") for one in self.paths)

    def reads(self, slices: Collection[str]) -> bool:
        """Whether it names a path in one of these slices, or measures one."""
        parts = [one.split("/")[3:4] for one in self.paths if _SLICE.match(f"{one}/")]
        parts += [one.split(".")[2:3] for one in self.measures if one.startswith("sift.slices.")]
        return any(one[0] in slices for one in parts)

    @property
    def in_parts(self) -> bool:
        return re.search(r", part \d+ of \d+$", self.label) is not None


@dataclass(frozen=True)
class Decision:
    """What a change is, and every job with why it does not run: nothing for one that does.

    `would` is the same for a kind that leaves nothing out yet: what it will leave out once live."""

    kind: str
    not_run: dict[str, str]
    slices: frozenset[str] = frozenset()
    would: dict[str, str] = field(default_factory=dict)

    @property
    def everything(self) -> bool:
        return not any(self.not_run.values())


def read_gates(text: str) -> list[Gate]:
    """The gates as `coverage_gates.sh --gates N` lists them."""
    found: dict[str, Gate] = {}
    for line in text.splitlines():
        shard, label, handed = line.split("\t")
        gate = found.setdefault(label, Gate(label, int(shard)))
        if handed.startswith("--cov="):
            gate.measures.append(handed.removeprefix("--cov="))
        elif not handed.startswith("--"):
            gate.paths.append(handed)
    if not found:
        raise ValueError("no gates were listed")
    return list(found.values())


# ------------------------------------------------------------------------- what a file is


@cache
def _python(root: Path) -> dict[str, str]:
    """The code that could lean on a test file, by its path."""
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for tree in ("src", "tests", "scripts", ".github")
        for path in (root / tree).rglob("*.py")
    }


def _module(path: str) -> str:
    return path.removeprefix("src/").removesuffix(".py").replace("/", ".")


def _leans_on(path: str, text: str) -> set[str]:
    """Every module a file imports, or names in a dotted string as a plugin is."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            package = _module(path).split(".")[: -node.level] if node.level else []
            whole = ".".join([*package, *([node.module] if node.module else [])])
            found.update((whole, *(f"{whole}.{one.name}" for one in node.names)))
        elif isinstance(node, ast.Import):
            found.update(one.name for one in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
    return found


def test_files(paths: Iterable[str], root: Path = ROOT) -> set[str]:
    """The paths that are a test file and nothing more: there, and imported by no other file.

    One that is gone is not among them (the gate that listed it may list it no longer), nor is the
    one with a job of its own, whose rows other tests read."""
    found = set()
    for path in paths:
        folders = path.split("/")[:-1]
        if not _TEST.fullmatch(path) or path == ALONE or "testing" in folders:
            continue
        # By its last name alone too, as a file beside it could say it.
        names = {_module(path), Path(path).stem}
        others = [
            (other, text)
            for other, text in _python(root).items()
            if other != path and Path(path).stem in text
        ]
        if (root / path).is_file() and not any(names & _leans_on(*one) for one in others):
            found.add(path)
    return found


def _is_test(path: str) -> bool:
    return _TEST.fullmatch(path) is not None and "testing" not in path.split("/")[:-1]


def _beside_tests(path: str) -> bool:
    """Whether it is code a test leans on: a helper among tests, a conftest, the test support."""
    parts = path.split("/")
    return not _is_test(path) and (
        parts[0] == "tests" or "tests" in parts or "testing" in parts or parts[-1] == "conftest.py"
    )


def _through(carrier: str, code: dict[str, str]) -> set[str]:
    """The files a helper reaches: a conftest's whole folder, else whatever imports it."""
    if carrier.endswith("/conftest.py") or carrier == "conftest.py":
        folder = carrier.removesuffix("conftest.py")
        return {path for path in code if path.startswith(folder) and path != carrier}
    names = {_module(carrier), Path(carrier).stem}
    return {
        path
        for path, text in code.items()
        if path != carrier and Path(carrier).stem in text and names & _leans_on(path, text)
    }


@cache
def read_by(root: Path = ROOT) -> dict[str, tuple[str, ...]]:
    """The test files outside `quick` that read each tree, so a change there runs them too.

    One that names the tree, and one that leans on a helper or a conftest that does, however many
    helpers lie between."""
    code = _python(root)
    found: dict[str, tuple[str, ...]] = {}
    for kind, named in READS.items():
        reads = {path for path, text in code.items() if named.search(text)}
        seen = {path for path in reads if _beside_tests(path)}
        waiting = sorted(seen)
        while waiting:
            for path in _through(waiting.pop(), code):
                reads.add(path)
                if _beside_tests(path) and path not in seen:
                    seen.add(path)
                    waiting.append(path)
        found[kind] = tuple(
            path
            for path in sorted(reads)
            if _is_test(path) and not (path.startswith("tests/gates/") and _IN_QUICK in code[path])
        )
    return found


def kind_of(path: str) -> str:
    """The kind of a path by where it is; `shared` for whatever is not known to be less."""
    if path.startswith(("docs/", "docs-site/")) or re.fullmatch(r"[^/]+\.md", path):
        return "docs"
    if path.startswith("frontend/"):
        return "client"
    if path.startswith("desktop/"):
        return "desktop"
    parts = path.split("/")
    if _SLICE.match(path) and "tests" not in parts and parts[-1] != "conftest.py":
        return "slice"
    return "shared"


# ------------------------------------------------------------------------- what a change runs


def jobs_of(gates: list[Gate]) -> list[str]:
    shards = sorted({gate.shard for gate in gates})
    return [
        "ungated",
        "authz",
        *(f"coverage-{shard}" for shard in shards),
        "coverage-whole",
        "e2e",
        "shipped",
        "flaky",
    ]


def everything(why: str, gates: list[Gate], slices: Collection[str] = ()) -> Decision:
    return Decision(why, dict.fromkeys(jobs_of(gates), ""), frozenset(slices))


def nothing(why: str, gates: list[Gate]) -> Decision:
    return Decision(why, dict.fromkeys(jobs_of(gates), why))


def _only(kind: str, run: Collection[str], gates: list[Gate], why: str) -> Decision:
    run = set(run)
    if any(one in ("ungated", "authz", "e2e") or one.startswith("coverage-") for one in run):
        run.add("flaky")
    return Decision(kind, {job: "" if job in run else why for job in jobs_of(gates)})


def _holding(tests: Collection[str], gates: list[Gate]) -> set[str]:
    """The jobs that run these test files."""
    alone = {ALONE} & set(tests)
    tests = set(tests) - alone
    hit = [gate for gate in gates if any(gate.names(one) for one in tests)]
    run = {f"coverage-{gate.shard}" for gate in hit} | ({"authz"} if alone else set())
    if any(gate.in_parts for gate in hit):
        # A gate in parts is held to its figure over all of them.
        run |= {"coverage-whole", *(f"coverage-{gate.shard}" for gate in gates if gate.in_parts)}
    if any(not any(gate.names(one) for gate in gates) for one in tests):
        run.add("ungated")
    return run


def _for_tests(tests: Collection[str], gates: list[Gate]) -> Decision:
    run = _holding(tests, gates)
    return _only("test files", run, gates, "only test files changed, and it runs none of them")


def choose(paths: Collection[str], gates: list[Gate], root: Path = ROOT) -> Decision:
    """What a change to these files runs."""
    if not paths:
        return everything("no changed file", gates)
    tests = test_files(paths, root)
    if tests == set(paths):
        return _for_tests(tests, gates)
    by_kind: dict[str, list[str]] = {}
    for path in sorted(paths):
        # A slice's test beside other files is one of the slice's.
        kind = "slice" if path in tests and _SLICE.match(path) else kind_of(path)
        by_kind.setdefault(kind, []).append(path)
    if "shared" in by_kind:
        shared = by_kind["shared"]
        more = f" and {len(shared) - 1} more" if len(shared) > 1 else ""
        return everything(f"everything: {shared[0]}{more}", gates)
    if "slice" in by_kind:
        slices = sorted({one.split("/")[3] for one in by_kind["slice"]})
        size = "one slice" if len(slices) == 1 else "several slices"
        return everything(f"{size}: {', '.join(slices)}", gates, slices)
    kinds = [one for one in REACH if one in by_kind]
    said = " and ".join(NAMES[one] for one in kinds)
    run = {job for one in kinds for job in REACH[one]}
    run |= _holding([path for one in kinds for path in read_by(root)[one]], gates)
    less = _only("+".join(kinds), run, gates, f"only {said} changed, and it reads none of that")
    if all(one in LIVE for one in kinds):
        return less
    return Decision(less.kind, dict.fromkeys(less.not_run, ""), would=less.not_run)


# ------------------------------------------------------------------------- rule d, said and not done


@cache
def importers(root: Path = ROOT) -> dict[str, frozenset[str]]:
    """Each slice's importers: the slices whose own code, tests aside, names it."""
    found: dict[str, set[str]] = {}
    for path, text in _python(root).items():
        inside = _SLICE.match(path)
        if inside is None or "/tests/" in path:
            continue
        for one, several in _IMPORTED_SLICES.findall(text):
            for name in [one] if one else re.findall(r"\w+", several):
                found.setdefault(name, set()).add(inside[1])
    return {name: frozenset(by) for name, by in found.items()}


def left_out_by_rule_d(slices: Collection[str], gates: list[Gate], root: Path = ROOT) -> list[Gate]:
    """The gates that reach neither these slices nor one that imports them."""
    reached = set(slices).union(*(importers(root).get(one, frozenset()) for one in slices))
    return [
        gate
        for gate in gates
        if not gate.reads(reached) and not set(gate.measures) & set(EVERY_SLICE_REACHES)
    ]


def minutes(gates: Iterable[Gate], recorded: Path = SECONDS) -> int:
    """The gates' recorded time in minutes of one runner, the middle one for a gate not timed."""
    lines = (line.split("\t") for line in recorded.read_text(encoding="utf-8").splitlines())
    known = {line[1]: int(line[0]) for line in lines if len(line) == 2 and line[0].isdigit()}
    middle = sorted(known.values())[len(known) // 2]
    return round(sum(known.get(gate.label, middle) for gate in gates) / 60)


def rule_d(decision: Decision, gates: list[Gate], root: Path = ROOT) -> str:
    """What rule d would have left out of this push, as a table of one line."""
    skipped = left_out_by_rule_d(decision.slices, gates, root) if decision.slices else []
    names = ", ".join(gate.label.removeprefix("coverage: ") for gate in skipped) or "nothing"
    also = " It would leave out `shipped` too, unless the desktop shell changed."
    return (
        f"### Would have skipped under rule d\n\nThis change is {decision.kind}. Rule d reads a "
        f"change inside slices, and leaves nothing out yet.{also if decision.slices else ''}\n\n"
        "| Gates | How many | Job-minutes |\n| --- | --- | --- |\n"
        f"| {names} | {len(skipped)} of {len(gates)} | {minutes(skipped)} of {minutes(gates)} |\n"
    )


def not_yet(decision: Decision) -> str:
    """What a kind that leaves nothing out yet would have left out, as a table."""
    lines = [f"| {job} | {why} |" for job, why in decision.would.items() if why]
    head = (
        f"### Would have skipped\n\nThis change is {decision.kind}, which leaves nothing out "
        "yet. Once it does:\n"
    )
    return "\n".join([head, "| Job | |", "| --- | --- |", *lines]) + "\n"


def unseen(red: str, paths: list[str], gates: list[Gate]) -> tuple[str, bool]:
    """What a push is, and whether its rule would have left out what is red now."""
    decision = choose(paths, gates)
    if decision.would:
        jobs = {SHIPPED: "shipped"} | {gate.label: f"coverage-{gate.shard}" for gate in gates}
        return decision.kind, bool(decision.would.get(jobs.get(red, "")))
    if not decision.slices:
        return decision.kind, False
    left = {gate.label for gate in left_out_by_rule_d(decision.slices, gates)}
    if not any(kind_of(path) == "desktop" for path in paths):
        left.add(SHIPPED)
    return decision.kind, red in left


def reds(failed: list[str], pushes: dict[str, list[str]], gates: list[Gate]) -> str:
    """Each red of a whole run against each push since the base, as a table."""
    lines = ["### Reds rule d would have skipped", ""]
    rows = [
        (red, head, *unseen(red, paths, gates)) for red in failed for head, paths in pushes.items()
    ]
    if not failed:
        lines.append("None: no gate is red.")
    elif not rows:
        lines.append(f"Nothing to compare with. Red: {', '.join(failed)}.")
    else:
        skipped = sorted({red for red, _, _, left in rows if left})
        lines += [", ".join(skipped) or "None.", ""]
        lines += ["| Red | On the push of | The change since the base | Rule d |"]
        lines += ["| --- | --- | --- | --- |"]
        lines += [
            f"| {red} | `{head[:12]}` | {kind} | {'skips it' if left else 'runs it'} |"
            for red, head, kind, left in rows
        ]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------- the run


def _git(*args: str) -> str | None:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=False)
    return done.stdout.decode("utf-8") if done.returncode == 0 else None


def changed(base: str, head: str = "HEAD") -> list[str] | None:
    """The files that differ, or None when git cannot say `base` is behind `head`.

    A file that moved is both of its names: told as a rename, it would be only the new one."""
    if not base or _git("merge-base", "--is-ancestor", base, head) is None:
        return None
    said = _git("diff", "--name-only", "--no-renames", "-z", base, head)
    return None if said is None else [one for one in said.split("\0") if one]


def table(decision: Decision, base: str) -> str:
    since = f"since `{base[:12]}`, the last whole run that passed" if base else "with no base"
    lines = [
        f"| {job} | {f'not run: {why}' if why else 'run'} |"
        for job, why in {"quick": "", **decision.not_run}.items()
    ]
    head = f"### What this run does\n\nThe change, {since}: {decision.kind}.\n"
    return "\n".join([head, "| Job | |", "| --- | --- |", *lines]) + "\n"


def decide(event: str, base: str, gates: list[Gate], passed: str = "") -> Decision:
    """`passed` is the address of a whole run that passed on this very tree: a night has no more
    to ask of it, while a run started by hand is somebody asking again."""
    if event == "schedule" and passed:
        return nothing(f"this tree already passed whole in {passed}", gates)
    if event != "push":
        return everything(f"everything: started by {event}", gates)
    paths = changed(base)
    if paths is None:
        return everything("everything: no whole run behind this commit to compare it with", gates)
    return choose(paths, gates)


def print_reds(gates: list[Gate], base: str, folder: Path, heads: list[str]) -> None:
    lists = sorted(folder.rglob("*.gate-failed"))
    failed = [one for path in lists for one in path.read_text(encoding="utf-8").splitlines()]
    since = {head: paths for head in heads if (paths := changed(base, head))}
    print(reds(failed, since, gates))
    missing = max(gate.shard for gate in gates) - sum(path.stem == "shard" for path in lists)
    if missing:
        print(f"{missing} shard(s) ended before naming what was red in them.")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Which jobs of the suite a push runs.")
    parser.add_argument("command", choices=("decide", "reds"))
    parser.add_argument("gates", type=Path)
    parser.add_argument("--event", default="")
    parser.add_argument("--base", default="")
    parser.add_argument("--passed", default="")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--failed", type=Path)
    given = parser.parse_args(argv)
    gates = read_gates(given.gates.read_text(encoding="utf-8"))

    if given.command == "reds":
        print_reds(gates, given.base, given.failed, sys.stdin.read().split())
        return 0
    decision = decide(given.event, given.base, gates, given.passed)
    print(table(decision, given.base))
    if given.event == "push":
        print(not_yet(decision) if decision.would else rule_d(decision, gates))
    if given.output:
        with given.output.open("a", encoding="utf-8", newline="\n") as out:
            out.write(f"not_run={json.dumps(decision.not_run)}\n")
            out.write(f"everything={str(decision.everything).lower()}\nbase={given.base}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
