# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import tokenize
from collections import Counter
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
NARRATION = Path(__file__).resolve().parent / "data" / "narration.json"


@dataclass(frozen=True)
class Entry:
    family: str
    source: str
    pattern: re.Pattern[str]
    example: str
    clean: str


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    family: str
    found: str


@cache
def load() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(NARRATION.read_text(encoding="utf-8"))
    return loaded


@cache
def entries() -> tuple[Entry, ...]:
    return tuple(
        Entry(
            family=family["name"],
            source=entry["pattern"],
            pattern=re.compile(entry["pattern"], 0 if entry.get("case") else re.IGNORECASE),
            example=entry["example"],
            clean=entry["clean"],
        )
        for family in load()["families"]
        for entry in family["entries"]
    )


def python_prose(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type != tokenize.COMMENT:
                continue
            line, text = token.start[0], token.string
            if found and found[-1][0] + found[-1][1].count("\n") == line - 1:
                head, body = found[-1]
                found[-1] = (head, body + "\n" + text)
            else:
                found.append((line, text))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return found
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return found
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            found.append((node.lineno, node.value.value))
    return found


def shell_prose(source: str) -> list[tuple[int, str]]:
    return [
        (number, line)
        for number, line in enumerate(source.split("\n"), 1)
        if line.lstrip().startswith("#") and not (number == 1 and line.startswith("#!"))
    ]


def offences(first_line: int, text: str, where: str) -> list[Finding]:
    return [
        Finding(where, first_line + text.count("\n", 0, match.start()), one.family, match.group(0))
        for one in entries()
        for match in one.pattern.finditer(text)
    ]


def _tracked(*patterns: str) -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *patterns],
        cwd=REPO,
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return [name for name in listed.stdout.split("\0") if name]


SCANNED = ("*.py", "*.sh", "*.yml", "*.yaml")

CLIENT = ("frontend/*.ts", "frontend/*.js", "frontend/*.svelte", "frontend/*.css", "desktop/*.ts")

DATA = ("tests/gates/data/*.json", "tests/gates/data/*.txt")

DATA_CODE_KEYS = frozenset({"pattern"})


def data_prose(source: str, where: str) -> list[tuple[int, str]]:
    if not where.endswith(".json"):
        return shell_prose(source)
    found: list[tuple[int, str]] = []

    def walk(value: Any, key: str | None) -> None:
        if isinstance(value, str) and key not in DATA_CODE_KEYS:
            at = source.find(json.dumps(value)[1:-1])
            found.append((source.count("\n", 0, at) + 1 if at >= 0 else 1, value))
        elif isinstance(value, dict):
            for name, inner in value.items():
                walk(inner, name)
        elif isinstance(value, list):
            for inner in value:
                walk(inner, key)

    walk(json.loads(source), None)
    return found


def marked_lines(source: str) -> list[tuple[int, str]]:
    return [
        (number, line)
        for number, line in enumerate(source.split("\n"), 1)
        if re.match(r"\s*(?://|/\*|<!--) quirk: ", line)
    ]


def scan() -> list[Finding]:
    found: list[Finding] = []
    for where in _tracked(*CLIENT):
        if (REPO / where).is_file():
            for first_line, text in marked_lines((REPO / where).read_text(encoding="utf-8")):
                found.extend(offences(first_line, text, where))
    for where in _tracked(*SCANNED):
        try:
            source = (REPO / where).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        prose = python_prose(source) if where.endswith(".py") else shell_prose(source)
        for first_line, text in prose:
            found.extend(offences(first_line, text, where))
    for where in _tracked(*DATA):
        if where == NARRATION.relative_to(REPO).as_posix():
            continue
        try:
            source = (REPO / where).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for first_line, text in data_prose(source, where):
            found.extend(offences(first_line, text, where))
    return found


def _area(path: str) -> str:
    parts = path.split("/")
    depth = 4 if parts[:2] == ["src", "sift"] else 2
    return "/".join(parts[: min(depth, len(parts) - 1)]) or path


@pytest.mark.parametrize("one", entries(), ids=lambda one: f"{one.family}:{one.source[:40]}")
def test_every_entry_matches_its_example_and_not_its_clean_one(one: Entry) -> None:
    assert one.pattern.search(one.example), f"{one.source!r} does not match {one.example!r}"
    assert not one.pattern.search(one.clean), f"{one.source!r} matches {one.clean!r}"


def test_every_family_has_an_entry() -> None:
    families = [family["name"] for family in load()["families"]]
    assert set(families) >= {"date", "process", "history", "authority", "machine"}, families
    assert all(family["entries"] for family in load()["families"])


def test_the_list_is_written_the_way_the_shell_reader_reads_it() -> None:
    raw = NARRATION.read_text(encoding="utf-8")
    assert raw.isascii()
    lines = raw.split("\n")
    for one in entries():
        written = json.dumps(one.source)
        assert sum(written in line for line in lines) == 1, f"{one.source!r} is not on one line"
        for value in (one.source, one.example, one.clean):
            assert '"' not in value, value
            assert re.sub(r"\\\\", "", json.dumps(value)[1:-1]).count("\\") == 0, value


def test_the_reader_finds_a_comment_a_docstring_and_a_shell_comment() -> None:
    stamp = "20" + "26-01-02"
    module = (
        f'"""Module docstring, {stamp}."""\n'
        "\n"
        f"VALUE = '{stamp}'  # a trailing comment, {stamp}\n"
        "\n"
        "def f() -> None:\n"
        f'    """First line.\n\n    Third line, {stamp}.\n    """\n'
    )
    found = [(finding.line, finding.family) for text in [module] for finding in _in(text)]
    assert found == [(1, "date"), (3, "date"), (8, "date")], found

    script = f"#!/usr/bin/env bash\n# about {stamp}\necho '{stamp}'\n  # indented, {stamp}\n"
    lines = [line for line, _ in shell_prose(script)]
    assert lines == [2, 4]


def test_a_marked_line_of_the_client_is_read() -> None:
    script = "// quirk: Safari waits\nconst a = '// quirk: no';\n\t/* quirk: Chrome does not */\n"
    assert [line for line, _ in marked_lines(script)] == [1, 3]


def test_the_workflows_and_actions_are_read() -> None:
    read = _tracked(*SCANNED)
    assert any(name.startswith(".github/actions/") for name in read), "no action.yml is read"
    stamp = "20" + "26-01-02"
    workflow = f"on: push\n# measured {stamp} on a runner\njobs: {{}}\n"
    found = [
        (line, one.family)
        for line, text in shell_prose(workflow)
        for one in entries()
        if one.pattern.search(text)
    ]
    assert found == [(2, "date")], found


def test_a_data_file_is_read_for_its_sentences_and_not_its_patterns() -> None:
    stamp = "20" + "26-01-02"
    data = (
        "{\n"
        f'\t"words": [{{ "verb": "Clip", "why": "the cut of the last seconds ({stamp})" }}],\n'
        '\t"retired": [{ "pattern": "\\\\brefuted\\\\b" }],\n'
        '\t"_why": "per a developer\'s note"\n'
        "}\n"
    )
    found = [
        (line, one.family)
        for line, text in data_prose(data, "x.json")
        for one in entries()
        if one.pattern.search(text)
    ]
    assert found == [(2, "date"), (4, "process")], found
    assert [line for line, _ in data_prose("# a note\nnot a comment\n", "x.txt")] == [1]
    read = _tracked(*DATA)
    assert "tests/gates/data/vocabulary.json" in read and "tests/gates/data/names_cast.txt" in read


def _in(module: str) -> list[Finding]:
    found = [
        finding
        for first_line, text in python_prose(module)
        for finding in offences(first_line, text, "x.py")
    ]
    return sorted(found, key=lambda finding: finding.line)


def test_no_comment_or_docstring_narrates() -> None:
    found = scan()
    if not found:
        return
    by_family = Counter(finding.family for finding in found)
    by_area = Counter(_area(finding.path) for finding in found)
    why = {family["name"]: family["why"] for family in load()["families"]}
    report = [
        "",
        f"{len(found)} lines of prose narrate rather than explain:",
        "",
        *(f"  {family:10} {count:5}  {why[family]}" for family, count in by_family.most_common()),
        "",
        "  by folder:",
        *(f"    {count:5}  {area}" for area, count in by_area.most_common(25)),
        "",
        *(
            f"  {finding.path}:{finding.line}  [{finding.family}] {finding.found!r}"
            for finding in found[:60]
        ),
        *([f"  ... and {len(found) - 60} more"] if len(found) > 60 else []),
        "",
        "  Say what is true now. When, where and by whom it was found belongs in the commit message.",
        "",
    ]
    pytest.fail("\n".join(report), pytrace=False)


KIND_WORD = re.compile(
    r"(?<![-_.])\banimat(?:ions?\b|ed(?= [a-z])(?! (?:over|back|in|through|for|from|to|away|and"
    r"|or|at|on|by|with|as|into|out|off)\b))",
    re.IGNORECASE,
)

FORMAT_TERM = re.compile(
    r"\banimated[ -](?:gif|webp|avif|heic|heif|png|apng)s?\b|\banimation (?:flag|chunks?)\b"
    r'|\banimated ones?\b|"animations?"',
    re.IGNORECASE,
)

MOTION = re.compile(
    r"\bcss\b|keyframes?|\btransitions?\b|\bmotion\b(?! still)|\breduced\b|\breduction\b|--dur"
    r"|\bfad(?:e|es|ed|ing)\b|\bslid(?:e|es|ing)\b|\beas(?:e|es|ed|ing)\b|\bcurves?\b|\b\d+ ?ms\b"
    r"|\bjsdom\b|\bshimmer\b|\bsweep\b|mid-animation|\bclosing\b|\bdrawer\b|\bzoom|\bmagnif"
    r"|\bheight\b|\barrival\b|\bresting rule\b|\bregister\b|\bmenus?\b|\bveil\b|\bcue\b"
    r"|\btransform|\bturned\b|animations? off\b|main thread|\btwitch|\bscripted\b|\bkick"
    r"|\bmov(?:e|es|ed|ing|ement)\b|\bcountdown\b",
    re.IGNORECASE,
)

CODE_SPAN = re.compile(r"`[^`\n]*`")

KIND_SCANNED = ("src/sift/*.py",)


def kind_words(first_line: int, text: str, where: str) -> list[Finding]:
    found: list[Finding] = []
    offset = 0
    for paragraph in re.split(r"(\n[ \t*#/]*\n)", CODE_SPAN.sub(lambda m: " " * len(m[0]), text)):
        if not MOTION.search(paragraph):
            spared = [(one.start(), one.end()) for one in FORMAT_TERM.finditer(paragraph)]
            for match in KIND_WORD.finditer(paragraph):
                if any(start <= match.start() < end for start, end in spared):
                    continue
                line = first_line + text.count("\n", 0, offset + match.start())
                found.append(Finding(where, line, "gif", match.group(0)))
        offset += len(paragraph)
    return found


def kind_scan() -> list[Finding]:
    found: list[Finding] = []
    for where in _tracked(*KIND_SCANNED):
        try:
            source = (REPO / where).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for first_line, text in python_prose(source):
            found.extend(kind_words(first_line, text, where))
    return found


def test_the_kind_reader_finds_the_word_and_passes_the_container_s_own() -> None:
    module = '"""Animations loop."""\n\nX = 1  # an animated WebP, which ffmpeg cannot read\n'
    found = [
        (finding.line, finding.found)
        for first_line, text in python_prose(module)
        for finding in kind_words(first_line, text, "x.py")
    ]
    assert found == [(1, "Animations")], found


def test_no_comment_calls_a_gif_an_animation() -> None:
    found = kind_scan()
    if not found:
        return
    report = [
        "",
        f"{len(found)} lines of prose call the GIF kind an animation; say GIF instead:",
        *(f"  {one.path}:{one.line}  {one.found!r}" for one in found[:80]),
        *([f"  ... and {len(found) - 80} more"] if len(found) > 80 else []),
        "",
        "  CSS movement is exempt when its paragraph says so (a transition, a fade, the motion",
        "  tokens), and so is a container's term: an animated WebP, the animation flag.",
        "",
    ]
    pytest.fail("\n".join(report), pytrace=False)


if __name__ == "__main__":
    everything = scan()
    print(  # nosemgrep: sift-no-print-or-raw-logger
        f"{len(everything)} findings"
    )
    for area, count in Counter(_area(one.path) for one in everything).most_common():
        print(f"  {count:5}  {area}")  # nosemgrep: sift-no-print-or-raw-logger
