# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every statement that reads an alias of a person or a Site holds one that came out of Hidden.

A merge leaves the name that goes as an alias, and that name may have been in a User's Hidden. A
statement that returns an alias, or finds somebody by one, carries `alias_sources.alias_held`, as
`{{HELD}}` or in the condition `not_by_held_alias`. The statements that tell nobody anything are in
`READS_WITHIN`, each with its reason; a new one fails until it holds the alias or is put there.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "sift"

_TABLE = re.compile(r"\b(?:people_aliases|site_aliases)\b")
#: A read of either table, beside a write of it, an index or its own declaration.
_READS = re.compile(r"\b(?:FROM|JOIN)\s+(?:people_aliases|site_aliases)\b(?:\s+(?:AS\s+)?(\w+))?")
_DELETES = re.compile(r"\bDELETE\s+FROM\s+(?:people_aliases|site_aliases)\b")
_HOLDS = re.compile(r"NOT \{\{(?:\w+_)?HELD\}\}")

#: Where the rule itself is, and where a merge writes the two tables.
RULE = "kernel/access/alias_sources.py"

#: What reads an alias and tells nobody of it: the file, words its statement holds, and why.
READS_WITHIN: tuple[tuple[str, str, str], ...] = (
    (
        "kernel/access/catalog/people.py",
        "SELECT COUNT(*) AS total FROM people_aliases",
        "asks whether a person has anything at all, before an undone person is removed",
    ),
    (
        "kernel/access/catalog/take_back.py",
        "json_group_array(a.alias) FROM people_aliases",
        "compared with what a stash-box said, to take its filings back",
    ),
    (
        "kernel/access/catalog/take_back.py",
        "json_group_array(a.alias) FROM site_aliases",
        "compared with what a stash-box said, to take its filings back",
    ),
    (
        "kernel/access/constraints.py",
        "FROM people_aliases al WHERE al.person_id = p.id",
        "is the condition that a held alias finds nothing: it is handed which are held",
    ),
    (
        "kernel/access/constraints.py",
        "FROM site_aliases al WHERE al.site_id = s.id",
        "is the condition that a held alias finds nothing: it is handed which are held",
    ),
    (
        "kernel/access/creator_studios.py",
        "SELECT alias FROM site_aliases",
        "tells a creator's own studio by its names, when the library is opened",
    ),
    (
        "kernel/access/creator_studios.py",
        "alias_sort, added_at, merged_from FROM site_aliases",
        "copies the rows, with where each came from, for the Undo to put back",
    ),
    (
        "kernel/access/filter_parts.py",
        "JOIN people_aliases al ON al.person_id = ap.person_id",
        "the index's joins, and the ones `not_by_held_alias` lists a held alias's files by as a search is asked",
    ),
    (
        "kernel/access/filter_parts.py",
        "JOIN site_aliases pa ON pa.site_id = ac.site_id",
        "the index's joins, and the ones `not_by_held_alias` lists a held alias's files by as a search is asked",
    ),
    (
        "kernel/access/history_removals.py",
        "SELECT person_id AS id, alias FROM people_aliases",
        "matched with a box's words to find what an old line took off; the names are not said",
    ),
    (
        "kernel/access/history_removals.py",
        "SELECT site_id AS id, alias FROM site_aliases",
        "matched with a box's words to find what an old line took off; the names are not said",
    ),
    (
        "slices/faces/store_people.py",
        "SELECT person_id FROM people_aliases WHERE alias = ?",
        "an alias somebody else has is left out of what a file of fingerprints gives",
    ),
    (
        "slices/faces/store_people.py",
        "SELECT alias, person_id FROM people_aliases WHERE alias COLLATE NOCASE IN (?*)",
        "files the faces a swap or a folder brought under whoever answers to its name",
    ),
    (
        "slices/people/merge.py",
        "WHERE person_id = ? AND merged_from IS NULL",
        "leaves out every alias a merge left, for an event everybody reads",
    ),
    (
        "slices/people/merge.py",
        "SELECT 1 FROM people_aliases",
        "asks whether the one kept has the name already, inside the merge",
    ),
    (
        "slices/people/site_merge.py",
        "SELECT 1 FROM site_aliases",
        "asks whether the one kept has the name already, inside the merge",
    ),
    (
        "slices/people/service_statements.py",
        "SELECT person_id, alias FROM people_aliases",
        "what a stash-box's answer is compared with; what is shown of it is held at its route",
    ),
    (
        "slices/people/service_statements.py",
        "{{HELD}} AS held FROM site_aliases",
        "says which are held from whoever saves, so the save keeps those and tells nothing",
    ),
    (
        "slices/search/schema.py",
        "SELECT person_id AS id, alias AS name FROM people_aliases",
        "a step that ran once, over names a search kept",
    ),
    (
        "slices/stash_boxes/ledger.py",
        "SELECT a.alias FROM site_aliases",
        "the name a box is asked about, never shown",
    ),
    (
        "slices/suggestions/misfiled.py",
        "SELECT person_id, alias FROM people_aliases",
        "compared with the names of folders on the disk",
    ),
    (
        "slices/suggestions/store.py",
        "UNION SELECT alias FROM people_aliases WHERE person_id = :person",
        "compared with a folder's own name by a pass that runs for nobody; the names are not said",
    ),
)


def _statements(path: Path) -> list[str]:
    """Every string a file holds but its docstrings, a run of f-string parts as one."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    within = {
        id(part)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for part in ast.walk(node)
        if part is not node
    }
    said = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    texts = []
    for node in ast.walk(tree):
        if id(node) in within or id(node) in said:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts.append(node.value)
        elif isinstance(node, ast.JoinedStr):
            texts.append(
                "".join(
                    str(part.value) if isinstance(part, ast.Constant) else "{}"
                    for part in node.values
                )
            )
    return texts


def _of_one_read(statement: str, start: int) -> str:
    """The statement from one read of the table to the next read of either, or its end."""
    following = _READS.search(statement, start + 1)
    return statement[start : following.start() if following else None]


def readers(source: Path = SOURCE) -> list[tuple[str, str]]:
    """Each statement, by its file, that reads an alias without the rule in it."""
    found = []
    for path in sorted(source.rglob("*.py")):
        name = path.relative_to(source).as_posix()
        if "tests" in path.parts or name.startswith("testing/") or name == RULE:
            continue
        for text in _statements(path):
            statement = " ".join(_DELETES.sub("", text).split())
            found += [
                (name, statement)
                for read in _READS.finditer(statement)
                if not _HOLDS.search(_of_one_read(statement, read.start()))
            ]
    return found


def _is_within(name: str, statement: str) -> bool:
    return any(name == file and words in statement for file, words, _why in READS_WITHIN)


def test_every_read_of_an_alias_holds_one_that_came_out_of_hidden() -> None:
    told = sorted({(name, said) for name, said in readers() if not _is_within(name, said)})
    assert not told, (
        "these statements read an alias without `alias_sources.alias_held`, so the name of somebody"
        " in Hidden comes back once a merge leaves it as an alias. Splice it in, with `reader` for"
        " what it binds, or add the statement to READS_WITHIN with why it tells nobody: "
        + "; ".join(f"{name}: {said[:160]}" for name, said in told)
    )


def test_every_reader_named_here_is_there() -> None:
    held = readers()
    gone = [
        f"{file}: {words}"
        for file, words, _why in READS_WITHIN
        if not any(name == file and words in said for name, said in held)
    ]
    assert not gone, "take these off READS_WITHIN: " + "; ".join(gone)


def test_the_search_finds_a_read_and_passes_one_that_holds(tmp_path: Path) -> None:
    (tmp_path / "reads.py").write_text(
        '"""SELECT alias FROM people_aliases."""\n'
        'A = "SELECT alias FROM people_aliases WHERE person_id = ?"\n'
        'B = f"SELECT 1 FROM site_aliases sa WHERE {A}"\n'
        'C = "SELECT al.alias FROM people_aliases al WHERE NOT {{HELD}}"\n'
        'D = "DELETE FROM people_aliases WHERE id = ?"\n'
        'E = "SELECT 1 FROM people_aliases al WHERE NOT {{HELD}} UNION SELECT 2 FROM site_aliases"\n',
        encoding="utf-8",
    )
    found = [said for _name, said in readers(tmp_path)]
    assert len(found) == 3
    assert found[0].startswith("SELECT alias") and found[1].startswith("SELECT 1 FROM site_aliases")
    assert "UNION" in found[2]


def test_the_tables_are_the_ones_the_rule_is_for() -> None:
    from sift.kernel.access.alias_sources import TABLES

    assert {table for table, _owner in TABLES.values()} == {"people_aliases", "site_aliases"}
    assert all(_TABLE.search(table) for table, _owner in TABLES.values())
