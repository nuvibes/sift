# SPDX-License-Identifier: AGPL-3.0-or-later
"""No SQL reads a User's own words or sort keys but beside the rows of the files they are shown.

A file taken from a User leaves both for a page after the write (`viewer_leftover`), so a read of
either alone could find, count or place a file that is no longer theirs. The texts are read as
`test_kept_counts_are_read_in_one_place` reads them, one spliced together put together first.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from functools import cache

import pytest

from sift.kernel.access import viewer_orders, viewer_words
from sift.kernel.access.repository import assets
from tests.gates.test_kept_counts_are_read_in_one_place import (
    _MARKER,
    SOURCE,
    UNKNOWN,
    _constants,
    _docstrings,
    _text,
)

pytestmark = [pytest.mark.gate, pytest.mark.unit]

#: The modules that keep the two tables: they write them, clear them and check them.
KEEPERS = {
    "kernel/access/viewer_leftover.py": "what a take leaves, cleared a page at a time",
    "kernel/access/viewer_orders.py": "the sort keys",
    "kernel/access/viewer_words.py": "the words, and the one read of them, `matches`",
}

#: The statements that read either table, each driven by or joined to the User's rows.
READERS = {
    "kernel/access/repository/assets.py": "a page of a wall, in one of the User's own orders",
    "kernel/access/repository/read_their_shuffles.py": "the front of a shuffle, off its own index",
}

#: What other modules take from the keepers: the read of the words with its join, a User's slot, the
#: stamp that says the words changed, the names of the sort keys' indexes, and how a shuffle's key
#: is spread. No text of a row.
TAKEN = {"INDEXES", "SLOT_OF", "SPREAD", "STANDS_ON", "matches"}

_ORDERS = re.compile(r"\bviewer_order_keys\b")
_WORDS = re.compile(r"\bviewer_words_(?:\d+|\0|step_\w+)?")
_THEIR_ROWS = re.compile(r"JOIN viewer_assets v ON v\.asset_id = a\.id AND v\.user_id = :viewer")
#: How a search asks for the rows: of nothing while no file is waiting for its words to go.
_WHILE_ANY_IS_LEFT = (
    "WHERE (NOT EXISTS (SELECT 1 FROM viewer_leftover LIMIT 1)"
    " OR EXISTS (SELECT 1 FROM viewer_assets v WHERE v.asset_id = w.asset_id AND v.user_id = "
)
_TAKES = re.compile(r"\bviewer_(?:words|orders)\.(\w+)")


def _names_one(text: str) -> bool:
    shown = _MARKER.sub(UNKNOWN, text)
    return bool(_ORDERS.search(shown) or _WORDS.search(shown))


def named_in(source: str) -> Iterator[tuple[int, str]]:
    """Each text of a module naming either table, with its line."""
    tree = ast.parse(source)
    constants, within = _constants(tree), _docstrings(tree)
    for node in ast.walk(tree):
        if id(node) in within or not isinstance(node, ast.Constant | ast.JoinedStr | ast.BinOp):
            continue
        within.update(id(child) for child in ast.walk(node) if child is not node)
        text = _text(node, constants)
        if _names_one(text):
            yield node.lineno, text


@cache
def _read() -> dict[str, list[tuple[int, str]]]:
    found = {}
    for path in sorted(SOURCE.rglob("*.py")):
        name = path.relative_to(SOURCE).as_posix()
        if "tests" in path.parts or name.startswith("testing/"):
            continue
        if texts := list(named_in(path.read_text(encoding="utf-8"))):
            found[name] = texts
    return found


def test_a_statement_that_reads_either_table_is_one_of_the_few_known() -> None:
    known = KEEPERS | READERS
    guilty = [
        f"src/sift/{name}:{line}  {' '.join(text.split())[:90]}"
        for name, texts in _read().items()
        if name not in known
        for line, text in texts
    ]
    assert not guilty, (
        "these name a User's own words or sort keys, which hold files taken from them until a page"
        " clears them. Search through `viewer_words.matches`, or join `viewer_assets` for the User"
        " and add the module to READERS here:\n  " + "\n  ".join(guilty)
    )
    assert [name for name in known if name not in _read()] == []


def test_each_order_of_a_users_own_joins_the_files_they_are_shown() -> None:
    (only,) = _read()["kernel/access/repository/assets.py"]
    assert "FROM viewer_order_keys k" in only[1]
    drives = {name: drive for name, drive in assets._DRIVES.items() if _names_one(drive[0])}
    assert len(drives) >= len(viewer_orders.INDEXES)
    for name, (_from, joins) in drives.items():
        assert _THEIR_ROWS.search(joins), f"{name} walks the sort keys alone"


def test_a_search_of_a_users_own_words_joins_the_files_they_are_shown() -> None:
    for slot in range(1, viewer_words.SLOTS + 1):
        for indexed, short in ((True, False), (False, True), (True, True)):
            asked = " ".join(viewer_words.matches(slot, indexed=indexed, short=short).split())
            assert f"FROM {viewer_words.table(slot)} w" in asked
            assert _WHILE_ANY_IS_LEFT in asked, asked
            assert f"viewer_word_slots s WHERE s.slot = {slot})" in asked


def test_nothing_else_of_the_keepers_is_taken_by_another_module() -> None:
    guilty = {
        f"src/sift/{name}: {taken}"
        for path in sorted(SOURCE.rglob("*.py"))
        if "tests" not in path.parts
        and (name := path.relative_to(SOURCE).as_posix()) not in KEEPERS
        and not name.startswith("testing/")
        for taken in _TAKES.findall(path.read_text(encoding="utf-8"))
        if taken not in TAKEN
        # Making and checking the tables, a write's part and no answer to anybody.
        and taken not in {"rebuild", "differences", "keep_true", "initialize", "VERSION"}
    }
    assert not guilty, f"a text of the words or the sort keys read somewhere new: {guilty}"


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ('READ = "SELECT asset_id FROM viewer_order_keys WHERE user_id = ?"', True),
        ('SLOT = 1\nREAD = f"SELECT asset_id FROM viewer_words_{SLOT} f"', True),
        ('READ = "SELECT asset_id FROM viewer_" + "words_3"', True),
        ('READ = "SELECT 1 FROM viewer_words_{{SLOT}}"', True),
        ('READ = "SELECT slot FROM viewer_word_slots"', False),
        ('"""viewer_order_keys, told of in a docstring."""', False),
    ],
)
def test_a_read_is_found_however_it_is_put_together(source: str, found: bool) -> None:
    assert bool(list(named_in(source))) is found
