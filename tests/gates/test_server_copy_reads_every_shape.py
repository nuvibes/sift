# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server's copy reader finds words by their shape alone (`server_copy._worded_in`): each shape
it reads, and each that only looks like one."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.gates import server_copy, vocabulary

pytestmark = [pytest.mark.gate, pytest.mark.unit]


def read(source: str) -> list[str]:
    """What rule 10 reads in one module."""
    return [
        one.text
        for one in server_copy.copy_in(source, "src/sift/x.py")
        if one.via == server_copy.WORDED_VIA
    ]


@pytest.mark.parametrize(
    ("source", "words"),
    [
        ('left = "not yet shared"', ["not yet shared"]),
        ('days = ("Monday", "Tuesday")', ["Monday", "Tuesday"]),
        ('tail.append(", with no end time")', [", with no end time"]),
        ('def said(n):\n    return f"{n} files"', ["  files"]),
        ('def said(name):\n    return f"New {name}"', ["New  "]),
        ('word = "file" if n == 1 else "files"', ["file", "files"]),
        ('word = "it" if one else "them"', ["it", "them"]),
        ('line = "{by} added {the subjects} to it"', ["{by} added {the subjects} to it"]),
        ('kind = NAMES.get(key, "a file")', ["a file"]),
        ('sure = f", {low}% sure"', [",  % sure"]),
        ('times = ", {n} times"', [", {n} times"]),
        ('fact = f"a download ran at {rate:.1f} MB/s"', ["a download ran at   MB/s"]),
        ('fact = f"Pace: {n} tasks/min"', ["Pace:   tasks/min"]),
        ("where = f'the disk the folder \"{folder}\" is on'", ['the disk the folder " " is on']),
        ("name = f'named \"{said}\"'", ['named " "']),
        ('line = f"Files: {n}"', ["Files:  "]),
        ('sys.stdout.write("Canceled. Nothing changed.\\n")', ["Canceled. Nothing changed.\n"]),
        (
            'line = "paste the name=value line your browser shows."',
            ["paste the name=value line your browser shows."],
        ),
        (
            'plan(reason=f"{why}, so Sift is converting the file as you watch.")',
            [" , so Sift is converting the file as you watch."],
        ),
    ],
)
def test_words_are_read_wherever_they_sit(source: str, words: list[str]) -> None:
    assert read(source) == words


@pytest.mark.parametrize(
    "source",
    [
        'column = "a.id IN ("',
        'order = "rows ORDER BY added"',
        'kind = "video/mp4"',
        'key = "most_viewed"',
        'flag = "--no config"',
        'def f(one: "Grant") -> "Actor": ...',
        '__all__ = ["Grant", "Actor"]',
        '_fields_ = [("Active", int)]',
        'router = APIRouter(tags=["saved layouts"])',
        'connection.execute("delete everything here")',
        'state = NAMES.get("the key")',
        'count(what="every folder")',
        'word = "file" if kind == "all" else "files"',
        'raise Halted("the file ended early")',
        'raise ValueError("the file ended early")',
        'log.info("read the file again")',
        'log.info("read", reason="the file on the disk was read again.")',
        'part = "-- the filter of the wall is put in here."',
        'plan(reason="output on a share")',
    ],
)
def test_what_only_looks_like_words_is_left_alone(source: str) -> None:
    assert read(source) == []


def test_a_raised_sentence_is_read_and_a_raised_note_is_listed() -> None:
    source = """
def f(name):
    if name:
        raise Halted(f"{name} isn't running, so nothing was sent.")
    raise Halted("the file ended early")
"""
    assert read(source) == ["  isn't running, so nothing was sent."]
    assert server_copy.unplaced(source) == [(5, "the file ended early", "Halted")]


def test_a_raised_note_around_a_value_is_listed() -> None:
    source = 'raise Unusable(f"two cells share row {row + 1}, column {col + 1}")'
    assert server_copy.unplaced(source) == [(1, "two cells share row  , column  ", "Unusable")]


@pytest.mark.parametrize("held", server_copy.HELD, ids=str)
def test_a_held_string_is_still_in_its_file_and_is_not_read(held: tuple[str, str]) -> None:
    where, text = held
    source = (server_copy.REPO / where).read_text(encoding="utf-8")
    there = {
        server_copy._text_of(node)
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.expr)
    }
    assert text in there, f"{where} no longer says {text!r}; take it off server_copy.HELD"
    assert text not in {one.text for one in server_copy.copy_in(source, where)}


@pytest.mark.parametrize("name", ["Unreadable", "HTTPException", "SettingError"])
def test_a_note_another_rule_reads_goes_out_and_is_not_listed(name: str) -> None:
    source = f'raise {name}("use a year of four digits")'
    assert "use a year of four digits" in {
        one.text for one in server_copy.copy_in(source, "src/sift/x.py")
    }
    assert server_copy.unplaced(source) == []


def _kinds(node: ast.expr) -> set[str]:
    """The node types an `isinstance` second argument names: one, or several joined by `|`."""
    if isinstance(node, ast.BinOp):
        return _kinds(node.left) | _kinds(node.right)
    return {ast.unparse(node)}


def test_a_rule_asks_the_walk_for_every_kind_of_node_it_tests() -> None:
    """`_nodes(tree, kinds)` hands a loop only those kinds, so a test for another sees nothing."""
    reader = ast.parse(Path(server_copy.__file__).read_text(encoding="utf-8"))
    loops: list[tuple[ast.expr, ast.expr, ast.AST]] = [
        (one.target, one.iter, one) for one in ast.walk(reader) if isinstance(one, ast.For)
    ]
    loops += [
        (one.target, one.iter, whole)
        for whole in ast.walk(reader)
        for one in getattr(whole, "generators", [])
    ]
    asked = 0
    for target, source, body in loops:
        call = source.body if isinstance(source, ast.IfExp) else source
        if not (
            isinstance(call, ast.Call) and ast.unparse(call.func) == "_nodes" and call.args[1:]
        ):
            continue
        asked += 1
        kinds = {ast.unparse(kind) for kind in call.args[1:]}
        assert isinstance(target, ast.Name), ast.unparse(source)
        for test in ast.walk(body):
            if (
                isinstance(test, ast.Call)
                and ast.unparse(test.func) == "isinstance"
                and ast.unparse(test.args[0]) == target.id
            ):
                assert _kinds(test.args[1]) <= kinds, f"line {test.lineno}: {ast.unparse(test)}"
    filtered = sum(
        isinstance(node, ast.Call) and ast.unparse(node.func) == "_nodes" and bool(node.args[1:])
        for node in ast.walk(reader)
    )
    assert asked and filtered == asked, "a filtered walk is read somewhere this test cannot follow"


def test_a_module_is_walked_once_however_many_rules_read_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    walked: list[ast.AST] = []
    walk = ast.walk

    def counted(node: ast.AST) -> Iterator[ast.AST]:
        walked.append(node)
        return walk(node)

    monkeypatch.setattr(ast, "walk", counted)
    source = 'def note(job):\n    job.set_note("Still going through it")\n    return ("file", 1)\n'
    assert server_copy.copy_in(source, server_copy.HISTORY_MODULES[0])
    assert sum(isinstance(node, ast.Module) for node in walked) == 1


#: The words a Photo Set's origin is stored as, one of them a word no sentence may say.
_ORIGINS = "origin IN ('manual','folder','archive', 'stash_library')"
_SENTENCE = "The picture is in an archive, so Sift skipped the picture."


@pytest.mark.parametrize("held", [_ORIGINS, f"CHECK ({_ORIGINS})", f"label NOT {_ORIGINS[7:]}"])
def test_the_values_a_column_may_hold_are_not_copy(held: str) -> None:
    source = f'_WAS = "{held}"\nSAID = "{_SENTENCE}"'

    said = {one.text for one in server_copy.copy_in(source, "src/sift/x.py")}

    assert said == {_SENTENCE}, "the stored values are left out, and the sentence beside is read"
    found = vocabulary.offences("plainer_words", _SENTENCE)
    assert [word for word, _instead in found] == ["archive"], "and the sentence is refused"
