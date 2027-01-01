# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import re
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "src" / "sift"

DISPLAY_ARGUMENTS = frozenset(
    {
        "consequence",
        "detail",
        "help",
        "hint",
        "label",
        "message",
        "placeholder",
        "reason",
        "summary",
        "title",
    }
)

COPY_ARGUMENTS = DISPLAY_ARGUMENTS | frozenset(
    {
        "advice",
        "automatic_label",
        "choice_labels",
        "cookies_why",
        "content",
        "counts",
        "decision",
        "disclosure",
        "doing",
        "done",
        "empty",
        "explain",
        "folder_help",
        "folder_label",
        "failed",
        "group_title",
        "heading",
        "lead",
        "meaning",
        "note",
        "named",
        "noun",
        "press",
        "pressed_title",
        "problem",
        "purpose",
        "question",
        "refusal",
        "section",
        "sentence",
        "skip_reason",
        "tail",
        "verb",
        "verb_one",
        "what",
        "when_help",
        "when_label",
        "why",
    }
)

COPY_TABLE_ARGUMENTS = frozenset({"choice_notes"})

SENTENCE_ONLY_ARGUMENTS = frozenset({"what", "reason"})

NOT_COPY_ARGUMENTS = frozenset({"description", "seen"})

SENTENCE_CALLS = frozenset({"PlanLine", "Skipped", "Reached", "say"})

COPY_NAMES = frozenset({"title", "detail", "label", "help", "group_title", "question", "check"})

NOT_COPY_CONSTANTS = frozenset(
    {
        "src/sift/slices/importing/router.py:JOBS_AT_ONCE",
        "src/sift/kernel/db_damage.py:_DAMAGE_WORDS",
        "src/sift/kernel/media_refusals.py:READ_FAILED_PHRASES",
        "src/sift/kernel/access/merged.py:NOT_FOLLOWED",
        "src/sift/slices/download/sources/fetcher.py:NOT_FOR_SIFTS_OWN_FETCH",
        "src/sift/kernel/jobs/job_context.py:_NO_WORKSPACES",
        "src/sift/kernel/jobs/job_context.py:_NO_CAPABILITIES",
    }
)

HELD: dict[tuple[str, str], str] = {
    (
        "src/sift/kernel/ingress.py",
        " : constructs IngressResult; only the ingress gate may mint one",
    ): "a complaint the ingress gate prints in a test run",
    (
        "src/sift/kernel/ingress.py",
        " : calls  () without importing verify_ingress",
    ): "a complaint the ingress gate prints in a test run",
    (
        "src/sift/kernel/ingress.py",
        " : has its own media extension list; import ALLOWED_MEDIA instead",
    ): "a complaint the ingress gate prints in a test run",
    (
        "src/sift/kernel/public_net.py",
        "403 Blocked by Sift: not a public address",
    ): "an HTTP status line, answered to a downloader and matched in its output",
    ("src/sift/kernel/subprocess.py", "where SIFT_ _PATH says"): "names a variable by its spelling",
    ("src/sift/kernel/subprocess_confine.py", "output on a share"): "a reason in the log",
    (
        "src/sift/logbundle.py",
        "facts.txt: unreadable",
    ): "a line of the log zip's own list: a file and its state",
    (
        "src/sift/wiring/folder_names.py",
        "remove  face-on-file  face-in-zip  right-copy  answer  folder -> person",
    ): "the column names over a table in a terminal",
    ("src/sift/slices/people/site_merge.py", "other names"): "a stored count's key",
    (
        "src/sift/slices/search/filter_facets.py",
        "unnamed_face takes the ID of one person",
    ): "names a filter by what was typed",
}

COPY_MODULES = (
    "src/sift/kernel/access/sentences.py",
    "src/sift/kernel/access/sentences_downloads.py",
    "src/sift/kernel/access/sentences_edited.py",
    "src/sift/kernel/access/sentences_failed.py",
    "src/sift/kernel/access/sentences_feed.py",
    "src/sift/kernel/access/sentences_file.py",
    "src/sift/kernel/access/sentences_folded.py",
    "src/sift/kernel/access/sentences_gone.py",
    "src/sift/kernel/access/sentences_ledger.py",
    "src/sift/kernel/access/sentences_lines.py",
    "src/sift/kernel/access/sentences_means.py",
    "src/sift/kernel/access/sentences_people.py",
    "src/sift/kernel/access/sentences_pieces.py",
    "src/sift/kernel/access/sentences_songs.py",
    "src/sift/kernel/access/sentences_sources.py",
    "src/sift/kernel/access/sentences_swaps.py",
    "src/sift/kernel/access/sentences_things.py",
    "src/sift/kernel/access/sentences_who.py",
    "src/sift/slices/download/sources/failures.py",
)

HISTORY_MODULES = (
    "src/sift/kernel/access/sentences.py",
    "src/sift/kernel/access/sentences_downloads.py",
    "src/sift/kernel/access/sentences_edited.py",
    "src/sift/kernel/access/sentences_failed.py",
    "src/sift/kernel/access/sentences_feed.py",
    "src/sift/kernel/access/sentences_file.py",
    "src/sift/kernel/access/sentences_folded.py",
    "src/sift/kernel/access/sentences_gone.py",
    "src/sift/kernel/access/sentences_ledger.py",
    "src/sift/kernel/access/sentences_lines.py",
    "src/sift/kernel/access/sentences_means.py",
    "src/sift/kernel/access/sentences_people.py",
    "src/sift/kernel/access/sentences_pieces.py",
    "src/sift/kernel/access/sentences_songs.py",
    "src/sift/kernel/access/sentences_sources.py",
    "src/sift/kernel/access/sentences_swaps.py",
    "src/sift/kernel/access/sentences_things.py",
    "src/sift/kernel/access/sentences_who.py",
    "src/sift/kernel/access/history.py",
    "src/sift/kernel/access/history_line.py",
    "src/sift/kernel/access/history_reads.py",
    "src/sift/kernel/access/history_actors.py",
    "src/sift/kernel/access/history_boxes.py",
    "src/sift/kernel/access/history_unshown.py",
    "src/sift/kernel/access/history_receipts.py",
    "src/sift/kernel/access/history_folds.py",
    "src/sift/kernel/access/history_faces.py",
    "src/sift/kernel/access/history_ledger.py",
    "src/sift/kernel/access/history_sources.py",
    "src/sift/kernel/access/history_passes.py",
    "src/sift/kernel/access/history_presses.py",
    "src/sift/kernel/access/history_person.py",
    "src/sift/kernel/access/history_entity.py",
    "src/sift/kernel/access/history_members.py",
    "src/sift/kernel/access/history_events.py",
    "src/sift/slices/workbench/router.py",
    "src/sift/kernel/access/worded.py",
    "src/sift/slices/insights/statements.py",
    "src/sift/slices/insights/recaps.py",
    "src/sift/slices/insights/statements_cards.py",
    "src/sift/slices/insights/together.py",
    "src/sift/slices/insights/definitions.py",
    "src/sift/slices/insights/recaps_cards.py",
    "src/sift/slices/insights/recaps_voice.py",
    "src/sift/slices/insights/recaps_voice_facts.py",
    "src/sift/slices/insights/recaps_voice_lines.py",
)

STATEMENT_MODULES = (
    "src/sift/slices/insights/statements.py",
    "src/sift/slices/insights/recaps.py",
    "src/sift/slices/insights/statements_cards.py",
    "src/sift/slices/insights/together.py",
    "src/sift/slices/insights/definitions.py",
    "src/sift/slices/insights/recaps_cards.py",
    "src/sift/slices/insights/recaps_voice.py",
    "src/sift/slices/insights/recaps_voice_facts.py",
    "src/sift/slices/insights/recaps_voice_lines.py",
)

WORDED = "worded.py"

LINE_CALLS: dict[str, tuple[tuple[int, ...] | None, frozenset[str]]] = {
    "said": (None, frozenset()),
    "Piece": ((0,), frozenset({"text"})),
    "Act": ((0, 1), frozenset({"line", "alone", "counted"})),
    "_fill": ((0,), frozenset()),
    "_active": ((1, 2), frozenset()),
    "Said": ((0,), frozenset()),
    "capitalized": ((0,), frozenset()),
    "counted_line": ((1,), frozenset({"counted"})),
    "thing": ((2,), frozenset({"name"})),
}

LINE_PIECES = frozenset({"Worded", "Reversal", "append", "extend", *LINE_CALLS})

PIECE = "piece"

SUBSTITUTED = "+sub"

WORD_TABLE_MODULES = (
    "src/sift/kernel/access/sentences.py",
    "src/sift/kernel/access/sentences_downloads.py",
    "src/sift/kernel/access/sentences_edited.py",
    "src/sift/kernel/access/sentences_failed.py",
    "src/sift/kernel/access/sentences_feed.py",
    "src/sift/kernel/access/sentences_file.py",
    "src/sift/kernel/access/sentences_folded.py",
    "src/sift/kernel/access/sentences_gone.py",
    "src/sift/kernel/access/sentences_ledger.py",
    "src/sift/kernel/access/sentences_lines.py",
    "src/sift/kernel/access/sentences_means.py",
    "src/sift/kernel/access/sentences_people.py",
    "src/sift/kernel/access/sentences_pieces.py",
    "src/sift/kernel/access/sentences_songs.py",
    "src/sift/kernel/access/sentences_sources.py",
    "src/sift/kernel/access/sentences_swaps.py",
    "src/sift/kernel/access/sentences_things.py",
    "src/sift/kernel/access/sentences_who.py",
)

SAVED_TITLE_VIAS = frozenset({"title", "detail", "assign:title", "assign:detail"})

RECEIPT_CALL = "record_on"

NOTE_CALL = "set_note"


WORDED_VIA = "words"


def is_history_module(where: str) -> bool:
    return where in HISTORY_MODULES or where.endswith(f"/{WORDED}")


def says_captions(where: str) -> bool:
    return is_history_module(where) and where not in STATEMENT_MODULES


BUILTIN_EXCEPTIONS = frozenset(
    {
        "AssertionError",
        "AttributeError",
        "ConnectionError",
        "Exception",
        "FileExistsError",
        "FileNotFoundError",
        "IndexError",
        "KeyError",
        "IsADirectoryError",
        "LookupError",
        "NotADirectoryError",
        "NotImplementedError",
        "OSError",
        "PermissionError",
        "RuntimeError",
        "TimeoutError",
        "TypeError",
        "ValueError",
    }
)

INTERNAL_EXCEPTIONS = frozenset(
    {
        "AccessError",
        "AlignmentError",
        "ConstraintError",
        "DatabaseError",
        "FFmpegError",
        "FieldError",
        "LedgerError",
        "MigrationError",
        "ScheduleError",
        "SubprocessError",
        "UnknownJobType",
        "WebpError",
    }
)

_REFUSAL = re.compile(
    r"^(?:HTTPException|Not[A-Z]\w*|No[A-Z]\w*|TooMany\w*|\w*(?:Refused|Rejected|Error|NotFound"
    r"|NotAllowed|Invalid|Missing|Report|Unavailable|Conflict|Taken)|_?[Rr]efused?|_bad|_?[Aa]nswer)$"
)

_LOG_CALLS = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "print", "log"}
)

_SENTENCE = re.compile(r"^\s*[A-Za-z].*\s")
_CODE = re.compile(r"[{}<>=;\\|`]|\w/\w|%[a-zA-Z]|^\s*[a-z_]+\.[a-z_]+")
_PROSE_MARKS = re.compile(r"(?<=\w); (?=\w)| > (?=[A-Z])")
_SQL = re.compile(
    r"^\s*(?:SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|WITH|PRAGMA|REPLACE|FROM|WHERE|JOIN"
    r"|LEFT|AND|OR|ORDER|GROUP|CASE|WHEN|VALUES|SET|ON|IN|NOT|EXISTS|UNION|LIMIT)\b"
)
_STORED_VALUES = re.compile(r"\bIN\s*\(\s*'[^']*'(?:\s*,\s*'[^']*')*\s*\)")


@dataclass(frozen=True)
class Copy:
    path: str
    line: int
    text: str
    via: str


_PLACEHOLDER = re.compile(r"\{[\w ]*(?::,)?\}")


def _statement_shaped(words: str) -> bool:
    return bool(_CODE.search(words) or _SQL.match(words) or _STORED_VALUES.search(words))


def sentence_shaped(text: str) -> bool:
    words = _PROSE_MARKS.sub(" ", _PLACEHOLDER.sub(" ", text))
    return bool(_SENTENCE.match(words)) and not _statement_shaped(words)


_A_LETTER = re.compile(r"[A-Za-z]")


_SQL_WORDS = re.compile(
    r"\b(?:SELECT|FROM|WHERE|AS|THEN|END|JOIN|NULL|COALESCE|EXISTS|CASE|WHEN)\b"
)
_LETTERS = re.compile(r"[A-Za-z']+")


def prose_shaped(text: str) -> bool:
    words = _LETTERS.findall(text)
    return (
        sentence_shaped(text)
        and text.lstrip()[:1].isupper()
        and len(words) >= 3
        and sum(word.islower() for word in words) >= 0.6 * len(words)
        and not _SQL_WORDS.search(text)
    )


_AROUND = " \n.,:;%()'\"\u2026\u2014"

_PHRASE = re.compile(
    r"(?:[A-Za-z]|\d[\d,]* (?=[a-z]{3}))[\w'-]*(?:[,.:;!?%)\"']*[ \n]+[(\"']*[A-Za-z0-9][\w'.,-]*)+"
)
_LABEL = re.compile(r"[A-Z][a-z]+(?:-[a-z]+)*")

_PHRASE_CODE = re.compile(
    r"[{}<>=\\|`*#$@\[\]]|%(?=\w)|\w/\w|\w_\w|[a-z]\.[a-z]|(?:^|\s)-"
    r"|\b(?:[A-Z]+ BY|AND|OR|NOT|IN|IS|ELSE|ON)\b"
)


_RATE = re.compile(r"\b(?:KB|MB|tasks)/(?:s|min)\b")


def _is_code(text: str) -> bool:
    text = _RATE.sub("a rate", text)
    return bool(_PHRASE_CODE.search(text) or _SQL.match(text) or _SQL_WORDS.search(text))


def phrase_shaped(text: str) -> bool:
    words = _PLACEHOLDER.sub(" ", text)
    if _is_code(words):
        return False
    words = words.strip(_AROUND)
    return bool(_LABEL.fullmatch(words) or _PHRASE.fullmatch(words))


def word_shaped(text: str) -> bool:
    words = _PROSE_MARKS.sub(" ", _PLACEHOLDER.sub(" ", text))
    return bool(_A_LETTER.search(words)) and not _statement_shaped(words)


def _line_words(call: ast.Call) -> Iterator[ast.expr]:
    positions, names = LINE_CALLS[_callee(call)]
    for at, argument in enumerate(call.args):
        if positions is None or at in positions:
            yield argument
    for keyword in call.keywords:
        if keyword.arg in names:
            yield keyword.value


def _words_in(node: ast.AST) -> Iterator[tuple[int, str]]:
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.Compare | ast.Subscript):
            continue
        if isinstance(current, ast.keyword) and current.arg in NOT_COPY_ARGUMENTS:
            continue
        if isinstance(current, ast.keyword) and current.arg in SENTENCE_ONLY_ARGUMENTS:
            text = _text_of(current.value)
            if text is not None and prose_shaped(text):
                yield current.value.lineno, text
            continue
        if isinstance(current, ast.expr):
            text = _text_of(current)
            if text is not None:
                yield current.lineno, text
                continue
        if isinstance(current, ast.Dict):
            stack.extend(reversed([value for value in current.values if value is not None]))
            continue
        if isinstance(current, ast.Call) and _callee(current) in LINE_CALLS:
            stack.extend(reversed(list(_line_words(current))))
            continue
        stack.extend(reversed(list(ast.iter_child_nodes(current))))


def _text_of(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else " "
            for part in node.values
        )
    return None


def _strings_in(node: ast.AST) -> Iterator[tuple[int, str]]:
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.expr):
            text = _text_of(current)
            if text is not None:
                yield current.lineno, text
                continue
        stack.extend(reversed(list(ast.iter_child_nodes(current))))


def _callee(call: ast.Call) -> str:
    function = call.func
    if isinstance(function, ast.Attribute):
        return function.attr
    if isinstance(function, ast.Name):
        return function.id
    return ""


@lru_cache(maxsize=32)
def _nodes(tree: ast.AST, *kinds: type[ast.AST]) -> list[ast.AST]:
    return [node for node in _nodes(tree) if type(node) in kinds] if kinds else [*ast.walk(tree)]


def _docstrings(tree: ast.Module) -> set[int]:
    found: set[int] = set()
    for node in _nodes(tree, ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def _log_subtrees(tree: ast.Module) -> set[int]:
    found: set[int] = set()
    for node in _nodes(tree, ast.Call):
        if isinstance(node, ast.Call) and _callee(node) in _LOG_CALLS:
            found.update(id(inner) for inner in ast.walk(node))
    return found


def _target_name(target: ast.expr) -> str | None:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _not_copy_constants(tree: ast.Module, where: str) -> set[int]:
    found: set[int] = set()
    for node in _nodes(tree, ast.Assign, ast.AnnAssign):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(f"{where}:{_target_name(one)}" in NOT_COPY_CONSTANTS for one in targets):
                found.update(id(inner) for inner in ast.walk(node))
    return found


def copy_in(source: str, where: str) -> list[Copy]:
    try:
        tree = ast.parse(source)
    except SyntaxError:  # pragma: no cover
        return []
    skip = _docstrings(tree) | _log_subtrees(tree) | _not_copy_constants(tree, where)
    seen: dict[tuple[int, str], str] = {}
    found: list[Copy] = []
    helpers = _helpers(tree)

    def emit(line: int, text: str, via: str) -> None:
        if (line, text) in seen or not text.strip() or (where, text) in HELD:
            return
        seen[(line, text)] = via
        found.append(Copy(where, line, text, via))

    for node in _nodes(tree, ast.Call, ast.Assign, ast.AnnAssign):
        if id(node) in skip:
            continue
        if isinstance(node, ast.Call):
            callee = _callee(node)
            for keyword in node.keywords:
                if keyword.arg in COPY_ARGUMENTS or (
                    keyword.arg == "name" and callee == "register_handler"
                ):
                    only_sentences = keyword.arg in SENTENCE_ONLY_ARGUMENTS
                    for line, text in _strings_in(keyword.value):
                        if not only_sentences or prose_shaped(text):
                            emit(line, text, keyword.arg)
                    if not only_sentences:
                        for line, text in _helped(keyword.value, helpers):
                            emit(line, text, f"{keyword.arg}:helper")
                elif keyword.arg in COPY_TABLE_ARGUMENTS:
                    for line, text in _words_in(keyword.value):
                        emit(line, text, keyword.arg)
            if callee in SENTENCE_CALLS:
                for line, text in _strings_in(node.args[0]) if node.args else ():
                    emit(line, text, f"call:{callee}")
            if _is_warnings_append(node):
                for line, text in _strings_in(node.args[0]):
                    emit(line, text, "warning")
            if (
                _REFUSAL.match(callee)
                and callee not in BUILTIN_EXCEPTIONS
                and callee not in INTERNAL_EXCEPTIONS
            ):
                for argument in node.args:
                    for line, text in _strings_in(argument):
                        if sentence_shaped(text):
                            emit(line, text, f"refusal:{callee}")
        elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                name = _target_name(target)
                if name is None:
                    continue
                if name in COPY_NAMES or name.lstrip("_").isupper():
                    for line, text in _words_in(node.value):
                        if sentence_shaped(text):
                            emit(line, text, f"assign:{name}")
                if name in COPY_NAMES and isinstance(node.value, ast.Constant):
                    word = _text_of(node.value)
                    if word is not None and word_shaped(word) and not _KEY.fullmatch(word):
                        emit(node.value.lineno, word, f"assign:{name}")

    for line, text, via in _notes_in(tree, skip):
        if sentence_shaped(text):
            emit(line, text, via)
    for call in _nodes(tree, ast.Call):
        if id(call) not in skip and isinstance(call, ast.Call) and _callee(call) == NOTE_CALL:
            for argument in call.args[:1]:
                for line, text in _helped(argument, helpers):
                    emit(line, text, "note:helper")

    worded = any(_leads_a_line(node) for node in _nodes(tree, ast.Call, ast.Return))
    for function in _nodes(tree, ast.FunctionDef, ast.AsyncFunctionDef) if worded else ():
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef) and _words_a_line(function):
            for line, text in _pieces_in(function, skip):
                emit(line, text, PIECE)

    for line, text in _prose_in(tree, skip | _programming_errors(tree)):
        emit(line, text, "prose")

    if is_history_module(where):
        for node in _nodes(tree, ast.Call):
            if id(node) in skip or not isinstance(node, ast.Call):
                continue
            if _callee(node) in LINE_CALLS:
                for argument in _line_words(node):
                    for line, text in _words_in(argument):
                        if word_shaped(text):
                            emit(line, text, f"line:{_callee(node)}")
    if where in WORD_TABLE_MODULES:
        for node in _nodes(tree, ast.Dict):
            if id(node) in skip or not isinstance(node, ast.Dict):
                continue
            for value in node.values:
                for line, text in _words_in(value):
                    if word_shaped(text):
                        emit(line, text, "table")

    if where in COPY_MODULES or is_history_module(where):
        keys = {id(key) for node in _nodes(tree) if isinstance(node, ast.Dict) for key in node.keys}
        compared = {
            id(inner)
            for node in _nodes(tree)
            if isinstance(node, ast.Compare)
            for inner in ast.walk(node)
        } | {
            id(inner)
            for node in _nodes(tree)
            if isinstance(node, ast.Subscript)
            for inner in ast.walk(node.slice)
        }
        pieces = {
            id(part)
            for node in _nodes(tree)
            if isinstance(node, ast.JoinedStr)
            for part in node.values
        }
        excluded = skip | keys | compared | pieces
        for node in _nodes(tree):
            if not isinstance(node, ast.Constant | ast.JoinedStr):
                continue
            if id(node) in excluded:
                continue
            written = _text_of(node)
            if written is not None and sentence_shaped(written):
                emit(node.lineno, written, "module")

    for node in _nodes(tree, ast.JoinedStr):
        if isinstance(node, ast.JoinedStr) and id(node) not in skip:
            read_as = seen.get((node.lineno, _text_of(node) or ""))
            if read_as is not None:
                for line, text in _substituted(node):
                    emit(line, text, f"{read_as}{SUBSTITUTED}")

    for line, text in _worded_in(tree, skip | _programming_errors(tree) | _raised_notes(tree)):
        emit(line, text, WORDED_VIA)
    return sorted(found, key=lambda one: (one.line, one.text))


_KEY = re.compile(r"[a-z0-9_.:/-]+")


def _substituted(joined: ast.JoinedStr) -> Iterator[tuple[int, str]]:
    stack = _substituted_values(joined)
    while stack:
        current = stack.pop()
        text = _text_of(current)
        if text is not None:
            if word_shaped(text):
                yield current.lineno, text
            if isinstance(current, ast.JoinedStr):
                stack.extend(_substituted_values(current))
        elif isinstance(current, ast.IfExp):
            stack.extend((current.body, current.orelse))
        elif isinstance(current, ast.BoolOp):
            stack.extend(current.values)
        elif isinstance(current, ast.Call) and _callee(current) == "get" and len(current.args) == 2:
            stack.append(current.args[1])


def _substituted_values(joined: ast.JoinedStr) -> list[ast.expr]:
    return [part.value for part in joined.values if isinstance(part, ast.FormattedValue)]


def _helpers(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }


def _helped(
    value: ast.expr, helpers: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
) -> Iterator[tuple[int, str]]:
    if not (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id in helpers
    ):
        return
    for argument in [*value.args, *(keyword.value for keyword in value.keywords)]:
        text = _text_of(argument)
        if text is not None and word_shaped(text):
            yield argument.lineno, text
    for returned in ast.walk(helpers[value.func.id]):
        if isinstance(returned, ast.Return) and returned.value is not None:
            yield from _pieces([returned.value], set())


def _words_a_line(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(_leads_a_line(node) for node in ast.walk(function))


def _leads_a_line(node: ast.AST) -> bool:
    if isinstance(node, ast.Return):
        first = node.value.elts[:1] if isinstance(node.value, ast.Tuple) else []
        return any(isinstance(one, ast.Name) and one.id == "DOER" for one in first)
    return isinstance(node, ast.Call) and _callee(node) == "Worded"


def _pieces_in(
    function: ast.FunctionDef | ast.AsyncFunctionDef, skip: set[int]
) -> Iterator[tuple[int, str]]:
    yield from _pieces(function.body[1:] if _has_docstring(function) else function.body, skip)


def _pieces(nodes: list[ast.stmt] | list[ast.expr], skip: set[int]) -> Iterator[tuple[int, str]]:
    stack: list[ast.AST] = list(nodes)
    while stack:
        current = stack.pop()
        if id(current) in skip or isinstance(current, ast.Compare | ast.Subscript):
            continue
        if isinstance(current, ast.Call) and _callee(current) not in LINE_PIECES:
            continue
        if isinstance(current, ast.Call) and _callee(current) in LINE_CALLS:
            stack.extend(_line_words(current))
            continue
        if isinstance(current, ast.Dict):
            stack.extend(value for value in current.values if value is not None)
            continue
        if isinstance(current, ast.expr):
            text = _text_of(current)
            if text is not None:
                if word_shaped(text):
                    yield current.lineno, text
                if isinstance(current, ast.JoinedStr):
                    yield from _substituted(current)
                continue
        stack.extend(ast.iter_child_nodes(current))


def _has_docstring(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    first = function.body[0] if function.body else None
    return isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)


def _is_warnings_append(call: ast.Call) -> bool:
    function = call.func
    return (
        isinstance(function, ast.Attribute)
        and function.attr == "append"
        and isinstance(function.value, ast.Name)
        and function.value.id == "warnings"
        and bool(call.args)
    )


@lru_cache(maxsize=2)
def _programming_errors(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in _nodes(tree, ast.Call, ast.keyword):
        if isinstance(node, ast.Call) and _callee(node) in BUILTIN_EXCEPTIONS | INTERNAL_EXCEPTIONS:
            found.update(id(inner) for inner in ast.walk(node))
        if isinstance(node, ast.keyword) and node.arg in NOT_COPY_ARGUMENTS:
            found.update(id(inner) for inner in ast.walk(node))
    return found


@lru_cache(maxsize=2)
def _excluded(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in _nodes(tree, ast.Dict, ast.Compare, ast.Subscript, ast.JoinedStr, ast.Expr):
        if isinstance(node, ast.Dict):
            found.update(id(key) for key in node.keys if key is not None)
        elif isinstance(node, ast.Compare):
            found.update(id(inner) for inner in ast.walk(node))
        elif isinstance(node, ast.Subscript):
            found.update(id(inner) for inner in ast.walk(node.slice))
        elif isinstance(node, ast.JoinedStr):
            found.update(id(part) for part in node.values)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant | ast.JoinedStr):
            found.add(id(node.value))
    return found


_NAMED_CALLS = frozenset(
    {"compile", "encode", "endswith", "execute", "executemany", "executescript", "find"}
    | {"getLogger", "header", "join", "Literal", "query", "register_function", "replace", "run"}
    | {"scalar", "span", "split", "startswith", "strftime", "strip", "sub", "TypeVar"}
)


def _named_not_worded(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in _nodes(
        tree,
        ast.arg,
        ast.AnnAssign,
        ast.FunctionDef,
        ast.AsyncFunctionDef,
        ast.Assign,
        ast.Call,
        ast.keyword,
    ):
        if isinstance(node, ast.arg | ast.AnnAssign) and node.annotation is not None:
            found.update(id(inner) for inner in ast.walk(node.annotation))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.returns is not None:
            found.update(id(inner) for inner in ast.walk(node.returns))
        elif isinstance(node, ast.Assign) and _target_name(node.targets[0]) in (
            "__all__",
            "_fields_",
        ):
            found.update(id(inner) for inner in ast.walk(node.value))
        if isinstance(node, ast.Call) and _callee(node) in _NAMED_CALLS:
            found.update(id(argument) for argument in node.args)
        elif isinstance(node, ast.Call) and _callee(node) == "APIRouter":
            found.update(id(inner) for inner in ast.walk(node))
        elif isinstance(node, ast.Call) and _callee(node) in ("get", "setdefault", "cast"):
            found.update(id(argument) for argument in node.args[:1])
        elif isinstance(node, ast.keyword) and node.arg in SENTENCE_ONLY_ARGUMENTS:
            found.update(id(inner) for inner in ast.walk(node))
    return found


def _prose_in(tree: ast.Module, skip: set[int]) -> Iterator[tuple[int, str]]:
    excluded = skip | _excluded(tree)
    for node in _nodes(tree, ast.Constant, ast.JoinedStr):
        if isinstance(node, ast.Constant | ast.JoinedStr) and id(node) not in excluded:
            text = _text_of(node)
            if text is not None and prose_shaped(text):
                yield node.lineno, text


_ANSWERED = frozenset({"HTTPException", "Unreadable"})


def _raised_notes(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in _nodes(tree, ast.Raise):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            if ast.unparse(node.exc.func).split(".")[-1] in _ANSWERED:
                continue
            for inner in ast.walk(node.exc):
                text = _text_of(inner) if isinstance(inner, ast.expr) else None
                if text and not text.strip()[:1].isupper() and text.rstrip()[-1:] not in ".!?":
                    found.update(id(one) for one in ast.walk(inner))
    return found


def _is_count(test: ast.expr) -> bool:
    if isinstance(test, ast.Compare):
        return any(isinstance(one, ast.Constant) and one.value == 1 for one in test.comparators)
    return isinstance(test, ast.Name) and test.id in ("one", "single", "alone")


_PLAIN_WORD = re.compile(r"[('\"]*(?:[A-Z]?[a-z]+(?:['-][a-z]+)*|[AI])['\"]*[.,:;?!)]*['\"]?")

_COMMENTED = re.compile(r"^\s*--|\bTABLE\b|\\[.(]")


def _whole_sentence(text: str) -> bool:
    if _COMMENTED.search(text):
        return False
    words = text.split()
    plain = sum(bool(_PLAIN_WORD.fullmatch(word)) for word in words)
    return len(words) >= 6 and plain >= 0.7 * len(words) and words[-1].rstrip("'\")")[-1:] in ".!?"


def _word_beside_a_value(node: ast.expr) -> bool:
    if isinstance(node, ast.JoinedStr):
        text = "\0".join(
            part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else ""
            for part in node.values
        )
    else:
        text = _PLACEHOLDER.sub("\0", _text_of(node) or "")
    return not _is_code(text) and bool(
        re.search(r"\0[.,%)\"']* [(\"']?[A-Za-z]{2,}|(?:^|[ (])[A-Za-z]+:? [\"']?\0", text)
    )


def _worded_in(tree: ast.Module, skip: set[int]) -> Iterator[tuple[int, str]]:
    never = skip | _excluded(tree)
    excluded = never | _named_not_worded(tree)
    for node in _nodes(tree, ast.IfExp, ast.Constant, ast.JoinedStr):
        if isinstance(node, ast.IfExp) and _is_count(node.test):
            for arm in (node.body, node.orelse):
                text = _text_of(arm)
                if text is not None and id(arm) not in excluded and word_shaped(text):
                    yield arm.lineno, text
        if not isinstance(node, ast.Constant | ast.JoinedStr) or id(node) in never:
            continue
        text = _text_of(node)
        if text is None or (id(node) in excluded and not _whole_sentence(text)):
            continue
        if _whole_sentence(text) or phrase_shaped(text) or _word_beside_a_value(node):
            yield node.lineno, text
            if isinstance(node, ast.JoinedStr):
                yield from _substituted(node)


def unplaced(source: str) -> list[tuple[int, str, str]]:
    tree = ast.parse(source)
    skip = _docstrings(tree) | _log_subtrees(tree) | _excluded(tree)
    notes = _raised_notes(tree) - skip
    read = {(one.line, one.text) for one in copy_in(source, "")}
    found = []
    for node in _nodes(tree):
        if isinstance(node, ast.Call) and _callee(node) in BUILTIN_EXCEPTIONS | INTERNAL_EXCEPTIONS:
            for inner in ast.walk(node):
                if isinstance(inner, ast.Constant | ast.JoinedStr) and id(inner) not in skip:
                    text = _text_of(inner)
                    if text is not None and prose_shaped(text):
                        found.append((inner.lineno, text, _callee(node)))
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            for argument in [*node.exc.args, *(one.value for one in node.exc.keywords)]:
                text = _text_of(argument)
                if text is None or (argument.lineno, text) in read:
                    continue
                if id(argument) in notes and (
                    phrase_shaped(text) or _word_beside_a_value(argument)
                ):
                    found.append((argument.lineno, text, _callee(node.exc)))
    return found


def _notes_in(tree: ast.Module, skip: set[int]) -> Iterator[tuple[int, str, str]]:
    noted = (
        isinstance(call, ast.Call) and _callee(call) == NOTE_CALL for call in _nodes(tree, ast.Call)
    )
    if not any(noted):
        return
    helpers = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    for function in _nodes(tree, ast.FunctionDef, ast.AsyncFunctionDef):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for call in ast.walk(function):
            if id(call) in skip or not isinstance(call, ast.Call) or _callee(call) != NOTE_CALL:
                continue
            said = [*call.args[:1], *(k.value for k in call.keywords if k.arg == "note")]
            for argument in said:
                for line, text in _strings_in(argument):
                    yield line, text, "note"
                if (
                    isinstance(argument, ast.Call)
                    and isinstance(argument.func, ast.Name)
                    and argument.func.id in helpers
                ):
                    helper = helpers[argument.func.id]
                    for returned in ast.walk(helper):
                        if isinstance(returned, ast.Return) and returned.value is not None:
                            for line, text in _strings_in(returned.value):
                                yield line, text, f"note:{helper.name}"
                if isinstance(argument, ast.Name):
                    for assigned in ast.walk(function):
                        if isinstance(assigned, ast.Assign) and any(
                            isinstance(target, ast.Name) and target.id == argument.id
                            for target in assigned.targets
                        ):
                            for line, text in _strings_in(assigned.value):
                                yield line, text, f"note:{argument.id}"


def server_files() -> list[Path]:
    return sorted(
        path
        for path in SERVER.rglob("*.py")
        if "tests" not in path.parts
        and "testing" not in path.parts
        and not path.name.startswith("test_")
        and path.name != "schema.py"
    )


def server_copy(only: Collection[str] | None = None) -> list[Copy]:
    found: list[Copy] = []
    for path in server_files():
        where = path.relative_to(REPO).as_posix()
        if only is not None and where not in only:
            continue
        found.extend(copy_in(path.read_text(encoding="utf-8"), where))
    return found


def writes_a_receipt(source: str) -> bool:
    try:
        tree = ast.parse(source)
    except SyntaxError:  # pragma: no cover
        return False
    return any(
        isinstance(node, ast.Call) and _callee(node) == RECEIPT_CALL for node in ast.walk(tree)
    )


def history_copy() -> list[Copy]:
    found: list[Copy] = []
    for path in server_files():
        where = path.relative_to(REPO).as_posix()
        found.extend(history_copy_in(path.read_text(encoding="utf-8"), where))
    return found


def history_copy_in(source: str, where: str) -> list[Copy]:
    if is_history_module(where):
        return copy_in(source, where)
    copy = copy_in(source, where)
    pieces = [one for one in copy if one.via == PIECE]
    if writes_a_receipt(source):
        saved = pieces + [
            one for one in copy if one.via.removesuffix(SUBSTITUTED) in SAVED_TITLE_VIAS
        ]
        known = {(one.line, one.text) for one in saved}
        return saved + [
            one
            for one in _substituted_into_titles(source, where)
            if (one.line, one.text) not in known
        ]
    return pieces


def _substituted_into_titles(source: str, where: str) -> list[Copy]:
    tree = ast.parse(source)
    found: list[Copy] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        used: set[str] = set()
        for call in ast.walk(function):
            if isinstance(call, ast.Call) and _callee(call) == RECEIPT_CALL:
                for keyword in call.keywords:
                    if keyword.arg in ("title", "detail"):
                        used.update(
                            name.id
                            for name in ast.walk(keyword.value)
                            if isinstance(name, ast.Name)
                        )
        for node in ast.walk(function):
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in used:
                    found.extend(
                        Copy(where, line, text, f"saved:{target.id}")
                        for line, text in _words_in(node.value)
                        if sentence_shaped(text)
                    )
    return found
