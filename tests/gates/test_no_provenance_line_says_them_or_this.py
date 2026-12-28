# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every line of provenance names its things: never a pronoun, never "this file", never no link.

A History line stands on its own in App History, in a fold and in a notice, where a pronoun points
at nothing. The gate has no list of sentences: it starts from the few ways words become a line (the
sentence modules, a slice's `worded`, a receipt's title and detail, an act's payload, a piece) and
follows the code back to every string that reaches one, through locals, helpers and parameters. A
function it cannot follow is a failure, so a new way to say a line cannot go unread.

More checks: every act on every page and in App History is said with marked names, and each name
must stand in the line as a link; a decision's line opens on who did it; a recap's lines hold to
the rule; and so do the client's own words about who made a thing.
"""

from __future__ import annotations

import ast
import builtins
import itertools
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import cast

import pytest

import sift
from sift.kernel.access import sentences as say
from sift.kernel.access.sentences_pieces import Line, Piece
from sift.kernel.ledger import NAMED_KINDS, VERBS
from sift.kernel.vocabulary import Subject, SubjectKind

pytestmark = [pytest.mark.gate, pytest.mark.unit]

ROOT = Path(sift.__file__).parent
CLIENT = ROOT.parents[1] / "frontend" / "src"

#: Third-person words. A line has the thing's name, so none of them has a use in one.
_PRONOUN = re.compile(
    r"\b(them|they|their|theirs|themselves|it|its|itself|he|him|his|she|her|hers"
    r"|they're|they've|it's|it'll|they'll)\b",
    re.IGNORECASE,
)

#: What a line may be about, in the screen's own words. A device and a version of Sift have no
#: name in Sift, so "this device" is the only way to say one.
_NAMED = (
    "person|people|file|files|picture|pictures|video|videos|image|images|site|sites|tag|tags"
    "|song|songs|collection|collections|photo set|photo sets|username|usernames|user|users"
    "|folder|folders|library|libraries|stash-box|stash-boxes|box|download|downloads|guest"
    "|guests|group|swap|swaps|name|names|face|faces|thing|things|one|ones|page|copy|copies"
)
_THIS = re.compile(rf"\b(this|that|these|those) ({_NAMED})\b", re.IGNORECASE)

#: "here" is "on this page" said shorter. A mark's words may say "what happened here": the line.
_HERE = re.compile(r"(?<!what happened )\bhere\b", re.IGNORECASE)

_SQL = re.compile(
    r"\b(SELECT|INSERT|UPDATE|DELETE|WHERE|JOIN|CREATE|ALTER|UNION|ORDER BY|CASE WHEN)\b"
)
#: A pattern that reads an old stored sentence says nothing itself.
_READS = re.compile(r"\(\?|\\[bswd.]|^\^|\$$")

_WHOLE = re.compile(
    r"kernel/access/(sentences|history|worded)[a-z_]*\.py|slices/[a-z_]+/worded\.py"
)

#: What a function that says part of a line answers.
_ANSWERS = re.compile(r"\b(Line|Piece|Part|Said|Worded)\b")

_ANSWERS_WORDS = re.compile(r"\b(str|Line|Piece|Part|Said|Worded)\b")

#: Where an argument is spent and never said.
_SPENT = re.compile(r"^(debug|info|warning|error|exception|critical|compile|splice|fetch_\w+)$")

_CONTAINERS = (str, dict, list, tuple, frozenset, int, bytes)
_BUILT_IN = frozenset(dir(builtins)) | {name for kind in _CONTAINERS for name in dir(kind)}
#: The built-ins that answer a number whatever they are handed: a count of names says none of them.
_NUMBERS = frozenset({"len", "int", "float", "bool", "sum", "min", "max", "abs", "round"})


def refused(text: str) -> str | None:
    """The word a line may not have, or None."""
    for rule in (_PRONOUN, _THIS, _HERE):
        if found := rule.search(text):
            return found.group(0)
    return None


Func = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True, slots=True)
class Said:
    """One string that can reach a line, and where it is written."""

    path: str
    line: int
    text: str


@dataclass(slots=True)
class Module:
    """One module of Sift, with what its names stand for."""

    path: str
    tree: ast.Module
    constants: dict[str, list[ast.expr]] = field(default_factory=dict)
    functions: dict[str, list[Func]] = field(default_factory=lambda: defaultdict(list))
    imported: dict[str, tuple[str, str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for one in self.tree.body:
            for name, value in _bound(one):
                self.constants.setdefault(name, []).append(value)
        for node in ast.walk(self.tree):
            if isinstance(node, Func):
                self.functions[node.name].append(node)
            if isinstance(node, ast.ImportFrom) and node.module:
                for one in node.names:
                    self.imported[one.asname or one.name] = (node.module, one.name)


def _bound(node: ast.AST) -> Iterator[tuple[str, ast.expr]]:
    """Each name a statement gives a value, however it does: assigned, looped over or grown."""
    if isinstance(node, ast.Assign):
        for target in node.targets:
            for one in ast.walk(target):
                if isinstance(one, ast.Name):
                    yield one.id, node.value
    elif isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr):
        if isinstance(node.target, ast.Name) and node.value is not None:
            yield node.target.id, node.value
    elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
        for one in ast.walk(node.target):
            if isinstance(one, ast.Name):
                yield one.id, node.iter
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"append", "extend", "insert"}
        and isinstance(node.func.value, ast.Name)
    ):
        for value in node.args:
            yield node.func.value.id, value


def _name_of(func: ast.expr) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _parameters(func: Func) -> list[str]:
    asked = func.args
    return [one.arg for one in (*asked.posonlyargs, *asked.args)]


class Reader:
    """Follows the words of a line back to every string they can be."""

    def __init__(self, modules: Iterable[Module]) -> None:
        self.modules = list(modules)
        self.by_name = {_dotted(one.path): one for one in self.modules}
        self.said: set[Said] = set()
        self.unread: set[str] = set()
        self._seen: set[int] = set()
        self._ahead: list[tuple[Module, Func | None, ast.expr]] = []
        self._sinks: set[tuple[str, str]] = set()
        self._calls: dict[str, list[tuple[Module, Func | None, ast.Call]]] = defaultdict(list)
        self._classes = {
            node.name
            for one in self.modules
            for node in ast.walk(one.tree)
            if isinstance(node, ast.ClassDef)
        }
        for one in self.modules:
            for call, inside in _calls_in(one.tree):
                self._calls[_name_of(call.func)].append((one, inside, call))

    def read(self) -> Reader:
        for one in self.modules:
            if _WHOLE.fullmatch(one.path):
                for node in _spoken(one.tree):
                    self._say(one, node)
                continue
            borrows = {
                name
                for name, (module, was) in one.imported.items()
                if module.startswith("sift.kernel.access.sentences")
                or (module == "sift.kernel.access" and was == "sentences")
            }
            for name, functions in one.functions.items():
                for func in functions:
                    if name == "worded" or (borrows and _ANSWERS.search(_answer(func))):
                        self._answers(one, func)
            for call, inside in _calls_in(one.tree):
                given = {word.arg: word.value for word in call.keywords if word.arg}
                if {"title", "detail"} <= given.keys() and {"payload", "queue"} & given.keys():
                    self._follow(one, inside, given["title"])
                    self._follow(one, inside, given["detail"])
                if _name_of(call.func) == "Reversal" and len(call.args) == 3:
                    # A receipt handed over whole: its queue, its title and its detail.
                    self._follow(one, inside, call.args[1])
                    self._follow(one, inside, call.args[2])
                if _name_of(call.func) in {"record_event", "record_press"} and "payload" in given:
                    for node in _spoken(given["payload"]):
                        self._say(one, node)
                if _first_name(call.func) in borrows:
                    self._follow(one, inside, call)
        self._onward()
        return self

    def _say(self, module: Module, node: ast.AST) -> None:
        if not isinstance(node, ast.Constant):
            return
        text = str(node.value)
        if not _SQL.search(text) and not _READS.search(text):
            self.said.add(Said(module.path, node.lineno, text))

    def _answers(self, module: Module, func: Func) -> None:
        if id(func) in self._seen:
            return
        self._seen.add(id(func))
        for value, inside in _answered(func, func):
            self._follow(module, inside, value)

    def _follow(self, module: Module, func: Func | None, given: ast.expr) -> None:
        if id(given) not in self._seen:
            self._seen.add(id(given))
            self._ahead.append((module, func, given))

    def _onward(self) -> None:
        while self._ahead:
            module, func, given = self._ahead.pop()
            for node in _spoken(given, calls=True):
                if isinstance(node, ast.Constant):
                    self._say(module, node)
                elif isinstance(node, ast.Name):
                    self._name(module, func, node.id)
                elif isinstance(node, ast.Attribute):
                    self._kept(module, node.attr)
                elif isinstance(node, ast.Call):
                    self._call(module, func, node)

    def _name(self, module: Module, func: Func | None, name: str) -> bool:
        """What a name stands for; False where the code gives it no value."""
        known = False
        if func is not None:
            for node in ast.walk(func):
                for bound, value in _bound(node):
                    if bound == name:
                        self._follow(module, func, value)
                        known = True
            asked = _parameters(func)
            if name in asked or name in {one.arg for one in func.args.kwonlyargs}:
                self._sink(func, name, asked)
                return True
        for value in module.constants.get(name, ()):
            self._follow(module, None, value)
            known = True
        for one, said in self._homes(module, name, name) if not known else ():
            known = True
            if _ANSWERS_WORDS.search(_answer(said)) and not _WHOLE.fullmatch(one.path):
                self._answers(one, said)
        if name in module.imported:
            known = True
            home, was = module.imported[name]
            if (other := self.by_name.get(home)) is not None:
                for value in other.constants.get(was, ()):
                    self._follow(other, None, value)
        return known

    def _kept(self, module: Module, name: str) -> None:
        """What `self` holds under a name: every value the module gives it, and a property's own."""
        for func in (one for many in module.functions.values() for one in many):
            for node in ast.walk(func):
                if isinstance(node, ast.Assign) and any(
                    isinstance(one, ast.Attribute) and one.attr == name for one in node.targets
                ):
                    self._follow(module, func, node.value)
        for func in module.functions.get(name, ()):
            self._answers(module, func)

    def _sink(self, func: Func, name: str, asked: list[str]) -> None:
        """What is handed to a parameter that is said: every caller's own words."""
        if name in {"self", "cls"} or (func.name, name) in self._sinks:
            return
        self._sinks.add((func.name, name))
        place = asked.index(name) if name in asked else None
        if place is not None and asked[0] in {"self", "cls"}:
            place -= 1
        for module, inside, call in self._calls[func.name]:
            if not self._reaches(module, call, func):
                continue
            for word in call.keywords:
                if word.arg == name:
                    self._follow(module, inside, word.value)
            if place is not None and place < len(call.args):
                self._follow(module, inside, call.args[place])

    def _reaches(self, module: Module, call: ast.Call, func: Func) -> bool:
        """Whether a call by this name is to this function, and not to a namesake elsewhere."""
        if func in module.functions.get(func.name, ()):
            return True
        home, was = module.imported.get(_first_name(call.func), ("", ""))
        if not home:
            return isinstance(call.func, ast.Attribute) and any(
                _slice(one.path) == _slice(module.path) and func in one.functions[func.name]
                for one in self.modules
                if func.name in one.functions
            )
        return any(
            one is not None and func in one.functions.get(func.name, ())
            for one in (self.by_name.get(home), self.by_name.get(f"{home}.{was}"))
        )

    def _call(self, module: Module, func: Func | None, call: ast.Call) -> None:
        """What a call says: its answer's words where it answers words, and what it was handed."""
        name, first = _name_of(call.func), _first_name(call.func)
        if isinstance(call.func, ast.Name) and name in _NUMBERS and name not in module.functions:
            return
        found = [] if not name or name in _BUILT_IN else self._homes(module, name, first)
        if found and not any(_ANSWERS_WORDS.search(_answer(one)) for _, one in found):
            return
        for one, inner in found:
            if not _WHOLE.fullmatch(one.path):
                self._answers(one, inner)
        for given in (*call.args, *(word.value for word in call.keywords)):
            self._follow(module, func, given)
        if isinstance(call.func, ast.Attribute):
            self._follow(module, func, call.func.value)
        if found or not isinstance(call.func, ast.Name) or name in _BUILT_IN | self._classes:
            return
        if not self._name(module, func, name) and not _outside(module, first):
            self.unread.add(f"{module.path}:{call.lineno} {name}()")

    def _homes(self, module: Module, name: str, first: str) -> list[tuple[Module, Func]]:
        """The functions a call can mean: this module's, what it imported, or a method by name."""
        if first in module.imported:
            return self._imported(module, first, None if first == name else name)
        found = [(module, func) for func in module.functions.get(name, ())]
        if found or not first:
            return found
        methods = [(one, func) for one in self.modules for func in one.functions.get(name, ())]
        near = [one for one in methods if _slice(one[0].path) == _slice(module.path)]
        return near or methods

    def _imported(self, module: Module, first: str, name: str | None) -> list[tuple[Module, Func]]:
        """What an imported name, or a name inside an imported module, is, through a re-export."""
        home, was = module.imported[first]
        inside = self.by_name.get(f"{home}.{was}")
        near, name = (
            (inside, name) if inside is not None and name else (self.by_name.get(home), was)
        )
        for _step in range(4):
            if near is None or name is None:
                return []
            if name in near.functions:
                return [(near, func) for func in near.functions[name]]
            if name not in near.imported:
                return []
            home, name = near.imported[name]
            near = self.by_name.get(home)
        return []


def _answered(node: ast.AST, inside: Func) -> Iterator[tuple[ast.expr, Func]]:
    """Everything a function answers, each with the function it is written in."""
    for one in ast.iter_child_nodes(node):
        if isinstance(one, ast.Return | ast.Yield) and one.value is not None:
            yield one.value, inside
        yield from _answered(one, one if isinstance(one, Func) else inside)


def _slice(path: str) -> str:
    return "/".join(path.split("/")[:2])


def _answer(func: Func) -> str:
    return "" if func.returns is None else ast.unparse(func.returns)


def _outside(module: Module, first: str) -> bool:
    """Whether a call goes to Python or a library, which hold no sentence of Sift's."""
    home = module.imported.get(first, ("", ""))[0]
    if home:
        return not home.startswith("sift")
    return any(
        first == (one.asname or one.name).split(".")[0]
        for node in ast.walk(module.tree)
        if isinstance(node, ast.Import)
        for one in node.names
    )


def _first_name(func: ast.expr) -> str:
    while isinstance(func, ast.Attribute):
        func = func.value
    return func.id if isinstance(func, ast.Name) else ""


def _dotted(path: str) -> str:
    return "sift." + path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def _calls_in(tree: ast.AST) -> Iterator[tuple[ast.Call, Func | None]]:
    """Each call, with the function it is in."""

    def walk(node: ast.AST, inside: Func | None) -> Iterator[tuple[ast.Call, Func | None]]:
        if isinstance(node, Func):
            inside = node
        if isinstance(node, ast.Call):
            yield node, inside
        for one in ast.iter_child_nodes(node):
            yield from walk(one, inside)

    yield from walk(tree, None)


def _spoken(tree: ast.AST, *, calls: bool = False) -> Iterator[ast.AST]:
    """Each string under a node that can be said, and with `calls` each name and call too: never a
    docstring, a refusal, a comparison, a key or a log line."""
    if isinstance(tree, ast.Constant):
        if isinstance(tree.value, str):
            yield tree
        return
    if isinstance(tree, ast.Expr) and isinstance(tree.value, ast.Constant):
        return
    if isinstance(tree, ast.Raise | ast.Assert | ast.Compare):
        return
    if isinstance(tree, ast.Subscript):
        yield from _spoken(tree.value, calls=calls)
        return
    if isinstance(tree, ast.IfExp):
        yield from _spoken(tree.body, calls=calls)
        yield from _spoken(tree.orelse, calls=calls)
        return
    if isinstance(tree, ast.Dict):
        for value in tree.values:
            yield from _spoken(value, calls=calls)
        return
    if isinstance(tree, Func):
        for one in tree.body:
            yield from _spoken(one, calls=calls)
        return
    if isinstance(tree, ast.Call):
        if _SPENT.match(_name_of(tree.func)):
            return
        if _name_of(tree.func) == "get":
            for one in (tree.func, *tree.args[1:]):
                yield from _spoken(one, calls=calls)
            return
        if calls:
            yield tree
            return
    if calls and isinstance(tree, ast.Attribute) and _first_name(tree) == "self":
        yield tree
        return
    if calls and isinstance(tree, ast.Name):
        yield tree
    for one in ast.iter_child_nodes(tree):
        yield from _spoken(one, calls=calls)


@cache
def _read() -> Reader:
    return Reader(
        Module(path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(encoding="utf-8")))
        for path in sorted(ROOT.rglob("*.py"))
        if not {"tests", "testing"} & set(path.relative_to(ROOT).parts)
    ).read()


def _wrong(said: Iterable[Said]) -> list[str]:
    return [
        f"{one.path}:{one.line} says {found!r}: {one.text!r}"
        for one in sorted(said, key=lambda one: (one.path, one.line))
        if (found := refused(one.text)) is not None
    ]


def test_no_sentence_says_a_pronoun_or_this_thing() -> None:
    wrong = _wrong(_read().said)
    assert not wrong, "a line of provenance names its thing:\n" + "\n".join(wrong)


def test_every_function_that_says_a_line_is_followed() -> None:
    unread = sorted(_read().unread)
    assert not unread, "the gate cannot tell what these say:\n" + "\n".join(unread)


def test_the_two_lines_of_a_person_taken_off_a_file_are_read() -> None:
    """The receipt's line, and the refusal's where no receipt tells it, on either page."""
    read = {(one.path, one.text) for one in _read().said}
    for line in (
        ("slices/people/off_files.py", " removed "),
        ("slices/people/off_files.py", "You removed "),
        ("kernel/access/sentences_people.py", " was marked as not in "),
        ("kernel/access/sentences_sources.py", " was marked as not in "),
    ):
        assert line in read, line


def test_a_line_that_says_the_folder_of_a_file_is_read() -> None:
    """An extra copy deleted and a skipped file asked for again, each with its folder a piece."""
    read = {(one.path, one.text) for one in _read().said}
    for line in (
        ("slices/dedup/queue.py", "The copy "),
        ("slices/dedup/queue.py", " in "),
        ("slices/dedup/service.py", " was deleted from your disk."),
        ("slices/library_roots/queue.py", " from "),
        ("slices/library_roots/queue.py", " in the next scan"),
    ):
        assert line in read, line


def _opens_on(
    module: Module, func: Func | None, value: ast.expr, seen: frozenset[str]
) -> list[str]:
    """What a worded line's first piece can be, as written: followed through a name the function
    binds, a `tuple()` and a helper of the same module."""
    if isinstance(value, ast.Tuple | ast.List) and value.elts:
        if all(isinstance(one, ast.Call) and _name_of(one.func) == "Named" for one in value.elts):
            # Names with no words between them: the kernel says the sentence around them.
            return ["DOER"]
        head = value.elts[0]
        return _opens_on(module, func, head.value if isinstance(head, ast.Starred) else head, seen)
    if isinstance(value, ast.IfExp):
        return [
            *_opens_on(module, func, value.body, seen),
            *_opens_on(module, func, value.orelse, seen),
        ]
    if isinstance(value, ast.Call) and _name_of(value.func) == "tuple" and value.args:
        return _opens_on(module, func, value.args[0], seen)
    if isinstance(value, ast.Call) and (name := _name_of(value.func)) not in seen:
        return [
            found
            for inner in module.functions.get(name, ())
            for answer, inside in _answered(inner, inner)
            for found in _opens_on(module, inside, answer, seen | {name})
        ] or [ast.unparse(value)]
    if isinstance(value, ast.Name) and func is not None and value.id not in seen:
        bound = [
            given for node in ast.walk(func) for name, given in _bound(node) if name == value.id
        ]
        # The first value a name is given is the head of the line; what is appended follows it.
        return _opens_on(module, func, bound[0], seen | {value.id}) if bound else [value.id]
    return [ast.unparse(value)]


def test_every_worded_line_opens_on_who_did_it() -> None:
    """A decision's line names its doer first: the reader ("You"), another User, or Sift."""
    wrong = []
    for module in _read().modules:
        for call, inside in _calls_in(module.tree):
            if _name_of(call.func) != "Worded":
                continue
            for word in call.keywords:
                if word.arg != "said":
                    continue
                for head in _opens_on(module, inside, word.value, frozenset()):
                    if head != "DOER" and not head.startswith(("'Sift ", '"Sift ')):
                        wrong.append(f"{module.path}:{call.lineno} opens on {head}")
    assert not wrong, "a line says who did it first:\n" + "\n".join(wrong)


#: Every phrasing a recap card can say, as a table of rows.
_RECAP_LINES = "slices/insights/recaps_voice_lines.py"


def test_no_recap_line_says_a_pronoun_or_this_thing() -> None:
    """A recap's two lines say what a person, a Site, a tag, a song or a file did in a period,
    and name that thing where the line is about one."""
    # Read from the source: importing the slice would register its tables for every later test.
    table = next(one for one in _read().modules if one.path == _RECAP_LINES)
    lines = [
        (call.lineno, one)
        for call, _inside in _calls_in(table.tree)
        if _name_of(call.func) == "_kind"
        for row in call.args[1:]
        if isinstance(row, ast.Tuple)
        # A row is its key, its story, its headline and the line under.
        for one in row.elts[2:]
        if isinstance(one, ast.Constant) and isinstance(one.value, str)
    ]
    assert len(lines) > 100, "the recap lines are no longer where this reads them"
    wrong = [
        f"{_RECAP_LINES}:{line} says {found!r}: {one.value!r}"
        for line, one in lines
        if (found := refused(re.sub(r"\{\w+\}", "Mara", one.value))) is not None
    ]
    assert not wrong, "a recap line names its thing:\n" + "\n".join(wrong)


def test_the_line_this_gate_was_written_for_is_refused() -> None:
    """The shapes History lines had before they named their things."""
    for text in (
        "Sift recognized them in {file}",
        "Sift learned to recognize this person from {count}",
        "The parent of this Site was edited",
        "A face here was marked as not {person}",
        "Sift moved {file} and kept its name",
    ):
        assert refused(text), text
    assert refused("Sift recognized {person} in {file}, {sure}% sure") is None


_PLANTED = """
def names() -> list[str]:
    return ["the scan finds them"]


def {name}() -> None:
    record(title="Kept", detail={detail}, payload={{}})
"""


def _planted(detail: str) -> set[str]:
    """What the reader gathers for a receipt whose detail is written this way."""
    source = _PLANTED.format(name="kept", detail=detail)
    return {
        one.text
        for one in Reader([Module("slices/planted/service.py", ast.parse(source))]).read().said
    }


def test_a_count_of_names_says_none_of_them() -> None:
    """A number is all that leaves `len` and its like, however the count is then worded."""
    for detail in (
        'f"{len(names())} files kept"',
        '"Kept " + str(len(names()))',
        "str(max(1, len(names())))",
    ):
        assert "the scan finds them" not in _planted(detail), detail


def test_names_handed_on_as_words_are_still_read() -> None:
    for detail in ("names()[0]", '", ".join(names())', 'f"Kept {names()}"', "str(names())"):
        assert "the scan finds them" in _planted(detail), detail


#: Each page with a History of its own, and how its lines are read.
PAGES = {
    "asset": say.VANTAGE_FILE,
    "person": say.VANTAGE_PERSON,
    "site": say.VANTAGE_ENTITY,
    "tag": say.VANTAGE_ENTITY,
    "collection": say.VANTAGE_ENTITY,
    "photo_set": say.VANTAGE_ENTITY,
    "song": say.VANTAGE_ENTITY,
}

#: What an act can be about that has a name of its own.
KINDS = sorted(NAMED_KINDS)


def _marked(kind: str, which: str) -> Piece:
    return Piece(f"Marked {which}", kind=kind, id=f"{kind}-{which}")


#: The acts of a swap itself, which name no thing of the library.
_OF_A_SESSION = frozenset(
    {"swap_started", "swap_ended", "swap_waiting", "swap_port", "swap_undone"}
)

#: A swap's end records its device and never the User who pressed, so its line names the device.
_OF = {"device": "ABCD-EFGH"}


def _faults(line: Line, *named: Piece) -> list[str]:
    """What is wrong with one line said with marked names: a refused word, a name with no way to
    the thing, or a name left out."""
    text = say.text_of(line)
    wrong = [f"says {found!r}"] if (found := refused(text)) else []
    bare = "".join(one.text for one in line if one.kind is None and not one.rest)
    if "Marked" in bare:
        wrong.append("says a name that is not a link")
    wrong += [f"never says {one.text!r}" for one in named if one.text not in text]
    if "wren" not in text.casefold() and _OF["device"] not in text:
        wrong.append("never says who did it")
    return wrong


@pytest.mark.parametrize("page", sorted(PAGES))
def test_every_act_on_a_page_says_the_page_s_thing_by_name_and_links_the_other(page: str) -> None:
    own = _marked(page, "own")
    wrong: dict[str, list[str]] = {}
    # A deleted file has no page.
    verbs = sorted(VERBS - {"deleted"} if page == "asset" else VERBS)
    for verb, kind, from_object in itertools.product(verbs, KINDS, (False, True)):
        other = _marked(kind, "other")
        thing = own if from_object else other
        line = say.event_said(
            verb,
            by="wren",
            here=PAGES[page],
            own=own,
            about_kind=page,
            object_kind=thing.kind,
            object_id=thing.id,
            object_name=thing.text,
            subjects=[
                Subject(cast("SubjectKind", one.kind), one.id or "", one.text)
                for one in ([other] if from_object else [])
            ],
            from_object=from_object,
            payload=_OF,
        ).pieces
        # A swap's start and end are about a session, a request for one is about the thing
        # asked for; an act read off its object may have used none.
        asked = () if from_object or verb in _OF_A_SESSION else (own,)
        if faults := _faults(line, *asked):
            wrong[f"{verb} {kind} {from_object}: {say.text_of(line)}"] = faults
    assert not wrong, "\n".join(f"{line}  <- {why}" for line, why in wrong.items())


def test_every_act_in_app_history_links_what_it_names() -> None:
    wrong: dict[str, list[str]] = {}
    for verb, kind, object_kind in itertools.product(sorted(VERBS), KINDS, KINDS):
        subject, thing = _marked(kind, "subject"), _marked(object_kind, "object")
        one = say.feed_line(
            verb,
            by="wren",
            subjects=[(kind, subject)],
            object_kind=object_kind,
            object_piece=thing,
            payload=_OF,
        )
        many = say.feed_folded(
            verb,
            by="wren",
            acts=2,
            subjects=[(kind, subject)],
            object_kind=object_kind,
            objects=[thing],
            payload=_OF,
        )
        for line in (one.pieces, many.pieces):
            if faults := _faults(line):
                wrong[f"{verb} {kind} {object_kind}: {say.text_of(line)}"] = faults
    assert not wrong, "\n".join(f"{line}  <- {why}" for line, why in wrong.items())


#: The client's comments and styles, which no screen says.
_UNSAID = re.compile(r"<!--.*?-->|/\*.*?\*/|(?<![:'\"\w])//[^\n]*|<style.*?</style>", re.DOTALL)
#: A quoted string.
_STRING = r"(?<!case )'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\]|\\.)*)`"
_SCRIPT_WORDS = re.compile(_STRING)
#: A quoted string, or the words between two tags.
_CLIENT_WORDS = re.compile(_STRING + r"|[>}]([^<>{}=;()]*[a-z][^<>{}=;()]*)[<{]")
#: A component's code, where "a > 1 ? `words ${" is a comparison and never the end of a tag.
_SCRIPT = re.compile(r"<script[^>]*>.*?</script>", re.DOTALL)
_QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"|`([^`]*)`")
#: How the client's own words about who or what made a thing begin.
_MADE = re.compile(
    r"^\s*(Created|Named|Added|Shared|Filled in|Found|Confirmed|Linked|Matched|Tagged|Filed|Imported"
    r"|Recognized|Uploaded|Downloaded|Chosen|Renamed|Moved|Removed|Kept) (by|from|before|on)\b"
)
#: A swap's receipt, which History opens. With the modules named for History, every sentence of
#: these is read.
_RECEIPT = "['SwapReceipt']"
#: A swap has no name for "this swap" to stand in for.
_THIS_SWAP = re.compile(r"\b[Tt]his (swap|exchange)\b")


def _client_words(said: str, name: str) -> Iterator[re.Match[str]]:
    """Each string of a client module: in its code the quoted ones, in its markup those and the
    words between two tags."""
    if name.endswith(".ts"):
        yield from _SCRIPT_WORDS.finditer(said)
        return
    at = 0
    for code in _SCRIPT.finditer(said):
        yield from _CLIENT_WORDS.finditer(said, at, code.start())
        yield from _SCRIPT_WORDS.finditer(said, code.start(), code.end())
        at = code.end()
    yield from _CLIENT_WORDS.finditer(said, at)


def _client_wrong(source: str, name: str = "") -> list[tuple[int, str]]:
    """Each refused string of one client module, with its line."""
    draws = "history" in name.lower() or _RECEIPT in source
    said = _UNSAID.sub(lambda gone: re.sub(r"[^\n]", " ", gone[0]), source)
    wrong: list[tuple[int, str]] = []
    for found in _client_words(said, name):
        text = next(one for one in found.groups() if one is not None)
        if _MADE.search(text) and said[found.end() - 1] == "{":
            # The name follows in braces: the strings there finish the sentence.
            rest = re.split(r"[<\n]", said[found.end() :], maxsplit=1)[0]
            text = " ".join([text.strip(), *("".join(one) for one in _QUOTED.findall(rest))])
        words = _THIS_SWAP.sub("", re.sub(r"\$\{[^{}]*\}", "X", text))
        if ((draws and " " in text) or _MADE.search(text)) and refused(words):
            wrong.append((said.count("\n", 0, found.start()) + 1, text.strip()))
    return wrong


def test_the_client_s_own_words_about_who_made_a_thing_hold_to_the_rule() -> None:
    assert _client_wrong("const said = 'Named from its download page';") == [
        (1, "Named from its download page")
    ]
    assert _client_wrong("{#if one}Named from {site ? site : 'its download page'}{/if}")
    # A comparison before a template is code, and the words after it are still read.
    assert _client_wrong(
        "const a = n > 1 ? `${n} times` : null;\nconst b = `Created by its Site`;", "words.ts"
    ) == [(2, "Created by its Site")]
    wrong = [
        f"{path.relative_to(CLIENT).as_posix()}:{line} says {text!r}"
        for path in sorted(CLIENT.rglob("*"))
        if path.suffix in {".ts", ".svelte"}
        and ".test." not in path.name
        and path.name != "schema.d.ts"
        and "generated" not in path.parts
        for line, text in _client_wrong(path.read_text(encoding="utf-8"), path.name)
    ]
    assert not wrong, "a line of provenance names its thing:\n" + "\n".join(wrong)
