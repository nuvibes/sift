# SPDX-License-Identifier: AGPL-3.0-or-later
"""No row on Activity says an exception's class name or one of Sift's ids.

A failure is stored under its class's name, which is what somebody chasing the fault needs. Every
exception Sift defines is stored here as the queue stores it and read through each function a row's
words come from, so a new one is held the day it is written.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import HTTPException

import sift.main  # noqa: F401 (imported so every feature's exceptions exist)
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobHeld
from sift.kernel.jobs.failure_words import in_one_line, in_plain_words, tools_words
from sift.kernel.jobs.job_line import stored
from sift.kernel.jobs.retrying import written_for_a_person

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"


def _defined(of: type[BaseException] = Exception) -> Iterator[type[BaseException]]:
    for one in of.__subclasses__():
        if one.__module__.split(".")[0] == "sift" and ".tests." not in one.__module__:
            yield one
        yield from _defined(one)


EVERY = sorted(set(_defined()), key=lambda one: (one.__module__, one.__name__))


def test_the_exceptions_are_found() -> None:
    assert len(EVERY) > 100


@pytest.mark.parametrize("kind", EVERY, ids=lambda one: f"{one.__module__}.{one.__name__}")
def test_a_row_says_neither_its_class_nor_an_id(kind: type[BaseException]) -> None:
    an_id = new_id()
    words = f"row {an_id} was refused by the {'x' * 40}"
    error = kind.__new__(kind, words)
    if isinstance(error, HTTPException):  # its words are made from a status and a detail
        HTTPException.__init__(error, 409, words)
    if written_for_a_person(error):
        # A sentence is shown as written; what may stand in one is held where it is raised, below.
        assert in_one_line(stored(error)) == str(error)
        return
    for said in (stored(error), f"{stored(error)}\n  {stored(error)}"):
        for shown in (in_one_line(said), in_plain_words(said), tools_words(said.splitlines()[0])):
            assert kind.__name__ not in shown
            assert an_id not in shown


def _names_shown_as_written() -> set[str]:
    return {one.__name__ for one in EVERY if getattr(one, "for_a_person", False) is True} | {
        one.__name__ for one in EVERY if issubclass(one, JobHeld)
    }


def _ids_in(node: ast.AST) -> list[str]:
    """The ids an f-string anywhere under this node puts into words."""
    found = []
    for part in ast.walk(node):
        if isinstance(part, ast.FormattedValue):
            value = part.value
            name = (
                value.id
                if isinstance(value, ast.Name)
                else value.attr
                if isinstance(value, ast.Attribute)
                else ""
            )
            if name == "id" or name.endswith("_id"):
                found.append(ast.unparse(value))
    return found


def _raised_with_an_id(source: str, names: set[str]) -> list[tuple[int, str]]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            called = ast.unparse(node.exc.func).rpartition(".")[2]
            if called in names:
                found += [(node.lineno, one) for one in _ids_in(node.exc)]
    return found


def test_a_sentence_shown_as_written_is_raised_with_no_id_in_it() -> None:
    names = _names_shown_as_written()
    assert {"FolderIsGone", "JobFailedPermanently", "RootUnreachable"} <= names
    raised = [
        f"{path.relative_to(SOURCE).as_posix()}:{line}: {{{what}}}"
        for path in sorted(SOURCE.rglob("*.py"))
        if "tests" not in path.parts
        for line, what in _raised_with_an_id(path.read_text(encoding="utf-8"), names)
    ]
    assert raised == [], "a row would show one of Sift's ids:\n" + "\n".join(raised)


def test_the_check_sees_an_id_in_a_raised_sentence() -> None:
    source = 'raise walking.FolderIsGone(f"folder {folder_id} was removed")\n'
    assert _raised_with_an_id(source, {"FolderIsGone"}) == [(1, "folder_id")]
    assert _raised_with_an_id(source, {"Other"}) == []
    assert sys.modules["sift.main"]
