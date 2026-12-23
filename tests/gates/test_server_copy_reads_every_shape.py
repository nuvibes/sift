# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server's copy reader finds words by their shape alone (`server_copy._worded_in`): each shape
it reads, and each that only looks like one."""

from __future__ import annotations

import ast

import pytest

from tests.gates import server_copy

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
