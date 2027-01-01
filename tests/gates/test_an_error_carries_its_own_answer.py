# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest

import sift.main  # noqa: F401
from sift.kernel.refused import Answered

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"


def makers(tree: ast.AST) -> set[str]:
    return {
        made.name
        for made in ast.walk(tree)
        if isinstance(made, ast.FunctionDef | ast.AsyncFunctionDef)
        and made.returns is not None
        and "HTTPException" in ast.unparse(made.returns)
    }


def answered_by_hand(source: str, shared: frozenset[str] = frozenset()) -> list[int]:
    tree = ast.parse(source)
    brought = {
        one.asname or one.name
        for line in ast.walk(tree)
        if isinstance(line, ast.ImportFrom)
        for one in line.names
    }
    answers = {"HTTPException"} | makers(tree) | (shared & brought)
    return [
        raised.lineno
        for handler in ast.walk(tree)
        if isinstance(handler, ast.ExceptHandler)
        for raised in ast.walk(handler)
        if isinstance(raised, ast.Raise)
        and isinstance(raised.exc, ast.Call)
        and ast.unparse(raised.exc.func).rsplit(".", 1)[-1] in answers
    ]


def test_no_route_turns_an_error_into_an_answer() -> None:
    sources = {
        path: path.read_text(encoding="utf-8")
        for path in sorted(SOURCE.rglob("*.py"))
        if "tests" not in path.parts
    }
    shared = frozenset(
        name
        for source in sources.values()
        if "HTTPException" in source
        for name in makers(ast.parse(source))
    )
    assert len(shared) > 5, "the functions that make an answer are no longer found"
    found = [
        f"{path.relative_to(SOURCE).as_posix()}:{line}"
        for path, source in sources.items()
        if "except" in source
        for line in answered_by_hand(source, shared)
    ]
    assert not found, (
        "these catch an error and raise an HTTPException for it, or what a function makes of one."
        " Say the answer once, on the error: derive it from sift.kernel.refused.Answered, with its"
        " status, and with `says` where the raiser's words are not for a person. An error of"
        " Python's or of a library is turned into one of Sift's:\n  " + "\n  ".join(found)
    )


def _every(kind: type[Answered]) -> Iterator[type[Answered]]:
    for one in kind.__subclasses__():
        yield one
        yield from _every(one)


def test_every_error_that_answers_says_a_status() -> None:
    every = [one for one in _every(Answered) if one.__module__.startswith("sift.")]
    assert len(every) > 50, "the errors are no longer found"
    wrong = [
        f"{one.__module__}.{one.__qualname__}"
        for one in every
        if getattr(one, "status", None) not in set(HTTPStatus)
    ]
    assert not wrong, "an error that answers has to say its status"


def test_only_an_answer_made_while_catching_is_found() -> None:
    source = (
        "def route():\n"
        "    if x:\n"
        "        raise HTTPException(404)\n"
        "    try:\n"
        "        act()\n"
        "    except ValueError as error:\n"
        "        log(error)\n"
        "        raise fastapi.HTTPException(400) from error\n"
        "    except OSError:\n"
        "        raise Ours from None\n"
    )
    assert answered_by_hand(source) == [8]


def test_an_answer_made_by_a_function_is_found_too() -> None:
    source = (
        "from elsewhere import _gone, _kept\n"
        "def _refusal(error) -> HTTPException:\n"
        "    return HTTPException(409)\n"
        "def route():\n"
        "    try:\n"
        "        act()\n"
        "    except ValueError as error:\n"
        "        raise _refusal(error) from error\n"
        "    except OSError:\n"
        "        raise _gone() from None\n"
        "    except KeyError:\n"
        "        raise _kept() from None\n"
    )
    assert answered_by_hand(source, frozenset({"_gone", "_not_brought"})) == [8, 10]
