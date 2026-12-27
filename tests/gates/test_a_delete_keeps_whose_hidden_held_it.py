# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every delete of a person, tag, Collection, Site, Photo Set or song keeps whose Hidden held it.

A trigger writes it down as the row goes (`kernel/access/gone_from_hidden.py`), from the hide itself
or from the kept counts of its files. A write that takes the files off first leaves the trigger
nothing to read, and History then names a hidden thing to the reader who hid it. So each statement
that deletes one is placed here: its row goes with its files still on it, or the function that
takes them off first asks `gone_from_hidden.keep`, or its caller does. A new one fails until placed.

A folder, a library folder and a file need no place: their triggers read what is there until they go.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import sift
from sift.kernel.access.gone_from_hidden import THINGS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(sift.__file__).parent

_DELETES = re.compile(
    r"\bDELETE FROM (" + "|".join(sorted(table for table, _s, _c in THINGS.values())) + r")\b"
)

#: Deleted with its files still on it, so the trigger reads them.
WITH_ITS_FILES = {
    ("kernel/access/catalog/people.py", "people"): "its two callers ask first, below",
    ("slices/collections/service.py", "collections"): "one statement, and the cascade after it",
    ("slices/tags_ratings/service.py", "tags"): "one statement, and the cascade after it",
}

#: Each delete after its files are off, and every function that asks before they come off.
ASKED_FIRST: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    ("kernel/access/creator_studios.py", "sites"): (
        ("kernel/access/creator_studios.py", "turn_into_username"),
    ),
    # A shell, whose rows a take-back or an Undo took off it.
    **{
        ("kernel/access/catalog/take_back.py", table): (
            ("slices/stash_boxes/taken_back.py", "_keep_whose_hidden_on"),
            ("slices/swap/receipt.py", "begin"),
        )
        for table in ("people", "sites", "tags")
    },
    ("slices/people/merge.py", "people"): (
        ("slices/people/merge.py", "_one_into"),
        ("kernel/access/merging.py", "mark"),
    ),
    ("slices/people/site_merge.py", "sites"): (
        ("slices/people/site_merge.py", "_one_into"),
        ("kernel/access/merging.py", "mark"),
    ),
    **{
        ("slices/people/deleting.py", table): (("kernel/access/merging.py", "mark_deleting"),)
        for table in ("people", "sites")
    },
    ("slices/photo_sets/service_deleting.py", "photo_sets"): (
        ("slices/photo_sets/service_deleting.py", "begin_delete_on"),
    ),
    ("slices/songs/service.py", "songs"): (
        ("slices/songs/service.py", "fold"),
        ("slices/songs/service.py", "delete"),
        ("kernel/access/merging.py", "mark"),
    ),
}

#: The callers of `remove_person_on`, which take the files off her first.
CALLERS = (
    ("kernel/access/made_person.py", "let_go_of_made_on"),
    ("slices/suggestions/service_undo.py", "take_back"),
)

#: An Undo that lets a person its press made go through `made_person`: what asks before the Undo
#: takes the first file off them.
BEFORE_AN_UNDO = (
    ("kernel/access/made_person.py", "about_to_undo_made_on"),
    ("slices/faces/service_fingerprints.py", "undo_fingerprints"),
)


def deletes() -> set[tuple[str, str]]:
    """Each module that holds a statement deleting one of them, with the table."""
    found: set[tuple[str, str]] = set()
    for path in SOURCE.rglob("*.py"):
        at = path.relative_to(SOURCE).as_posix()
        if "/tests/" in at or at.startswith("testing/"):
            continue
        found |= {(at, table) for table in _DELETES.findall(path.read_text(encoding="utf-8"))}
    return found


def asks(at: str, function: str, call_of: str = "keep") -> bool:
    """Whether that function calls `gone_from_hidden.keep`, or another of that module."""
    tree = ast.parse((SOURCE / at).read_text(encoding="utf-8"))
    return any(
        isinstance(call, ast.Call) and ast.unparse(call.func) == f"gone_from_hidden.{call_of}"
        for one in ast.walk(tree)
        if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)) and one.name == function
        for call in ast.walk(one)
    )


def test_every_delete_of_a_thing_is_placed() -> None:
    placed = set(WITH_ITS_FILES) | set(ASKED_FIRST)
    assert deletes() == placed, (
        "a delete of a person, tag, Collection, Site, Photo Set or song is not placed: if its files"
        " come off before the row goes, call gone_from_hidden.keep before the first does"
    )


def test_every_write_that_takes_the_files_off_first_asks_before_it_does() -> None:
    wanted = {*CALLERS, *BEFORE_AN_UNDO, *(one for each in ASKED_FIRST.values() for one in each)}
    assert not sorted(one for one in wanted if not asks(*one))


def test_a_take_back_asks_before_a_file_s_rows_come_off() -> None:
    source = (SOURCE / "slices/stash_boxes/taken_back.py").read_text(encoding="utf-8")
    (taking,) = [
        ast.unparse(one)
        for one in ast.walk(ast.parse(source))
        if isinstance(one, ast.AsyncFunctionDef) and one.name == "take_off_on"
    ]
    assert 0 < taking.find("_keep_whose_hidden_on(") < taking.index("take_off_filed_on(")


def test_every_caller_of_the_shared_person_delete_is_placed() -> None:
    found = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if "/tests/" not in path.as_posix()
        and re.search(r"await remove_person_on\(", path.read_text(encoding="utf-8"))
    }
    assert found == {at for at, _function in CALLERS}


def test_an_undo_that_puts_one_back_under_its_own_id_and_a_merge_let_go_forget_it() -> None:
    """Else what was kept as it went holds back the lines of a thing that is there."""
    for at, function in (
        ("kernel/access/creator_studios.py", "put_back"),
        ("kernel/access/catalog/take_back.py", "put_back_on"),
        ("kernel/access/merging.py", "let_go"),
    ):
        assert asks(at, function, "forget"), (at, function)
