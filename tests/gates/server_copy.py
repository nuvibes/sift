# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every string the SERVER writes for a person to read, found by where it is written.

## Why a reader of its own

About a third of what Sift says on screen is written in Python, and the client's copy gates
cannot see it. `test_one_word_per_thing.py` reads the settings registry and
`scripts/check_display_dashes.py` reads ten argument names; everything else (History sentences,
Organize cards, task names, tidy titles, download failure lines, refusals, record labels) is found
here, so a word refused on every client screen is refused in these too.

## What counts as copy, and why each rule is shaped the way it is

Parsed, never pattern-matched: a sentence can be split over lines, joined from adjacent literals or
built as an f-string, and every one of those reads normally on screen. An f-string is read with each
substitution replaced by a space, because what it substitutes is data, not words anybody chose.

1. **A keyword argument whose purpose is to be read** (`COPY_ARGUMENTS`): every string inside the
   value, one word or many: `label="Faces"` is copy. `name=` counts only on `register_handler`,
   where it is a task's name on Activity; everywhere else `name` is an identifier.
2. **An assignment to a copy name** (`COPY_NAMES`, e.g. a tidying's `title`) or to an UPPER_CASE
   constant, when the value is sentence-shaped. The constants are where shared sentences live
   (`VAULT_LOCKED`, `KEPT_LOCAL_NOTE`); a constant holding SQL or a user agent is not sentence-shaped.
3. **A refusal a person reads**: a string argument of a domain exception (a CamelCase callee ending
   in `Refused`, `Rejected`, `Error`, `NotFound` ... or starting `Not`/`No`) or `HTTPException`,
   when sentence-shaped. The builtins (`ValueError`, `RuntimeError` ...) are programming errors
   nobody is meant to read and are left out.
4. **Every sentence-shaped string in a copy module** (`COPY_MODULES`): the files whose whole job is
   sentences (History's sentence table and the download failure table), where copy is returned
   from functions and kept in dictionaries rather than passed by name. The modules that say a
   History line (`HISTORY_MODULES`, and every area's `worded.py`) are read the same way.
5. **The words of a History line, whatever their shape**: a line is built as
   pieces, and a piece is often one word ("Undone", "something"), which rule 4 refuses for having
   no space in it. So in a History module every argument of a line-builder call (`LINE_CALLS`) is
   read as words, and in the sentence module every string a table holds as a VALUE is too.
6. **A saved decision title** (`history_copy`): the `title` and `detail` a receipt writer saves,
   which a decision card and a History line fall back to for a row that recorded nothing else.
   Found by the rules above; `history_copy` is where they are gathered for the History word table.
7. **The words a value is built from**: the strings an f-string read as copy substitutes (the
   arms of `{'it' if one else 'they'}`, an `or` fallback, a `.get` default); the returns of a
   module's own helper handed to a copy argument or a note (`decision=_kept_for(days)`), and the
   words handed to that helper (`set_note(_files(n, "Indexed"))`); and a one-word value assigned
   to a copy name (`title = "Quarantine"`), which rule 2 refuses for having no space in it.
8. **A decision's line, wherever it is worded** (`LINE_PIECES`): every piece of words in a
   function that builds a `Worded` or a line of pieces led by `DOER`, a History line by another
   name, so the History word table reads it in any module.
9. **A sentence anywhere else** (`prose_shaped`): a string that starts with a capital and is mostly
   lower-case words, three or more, wherever it sits: a returned sentence, a sentence a helper
   builds, a raised refusal of any class Sift defines, a CLI's answer. Code rarely holds a sentence
   like that for any reader but a person, so it is read as copy unless it is ruled out below.
10. **Words told by their shape alone** (`_worded_in`): what the rules above leave, wherever it
   sits: a phrase too short to be a sentence, a piece that carries on from the one before it, an
   f-string that puts a word beside a value, a word's one-or-many form, and a label of one word.

`what=` and `reason=` name a sweep, a key or a sentence depending on the call, so only a value that
starts with a capital and reads as a sentence is copy there, in a call or inside an assignment.

A dict's KEYS are never read, by any rule: a key is what a table is looked up by, not what it says.

Never read: docstrings, comments, anything handed to a log call or `print` (a log line is for
whoever reads the log), a `description=` (the API's documentation, read by a developer tool), a
`seen=` (the evidence a Site's catalog entry keeps of what a tool said, in the tool's words), and
the message of a builtin or internal exception (`BUILTIN_EXCEPTIONS`, `INTERNAL_EXCEPTIONS`): a
programming error, and neither is a raise's message with no capital and no full stop. Whether one
of those reaches a screen depends on who catches it, so `unplaced` lists the ones that read as words
for a person to judge.

## What it cannot see

A string built at runtime from two constants in different files is read as its two halves, and a
sentence assembled by a helper with no copy-shaped name is missed. The settings registry is also
read at runtime by the gates that import it, which covers its half of that gap.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "src" / "sift"

#: The argument names `scripts/check_display_dashes.py` reads on its own. Kept as its own set so
#: the dash check can tell that surface from the wider one this reader adds.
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

#: Every keyword argument whose value is read by a person: the ones the tree passes
#: sentence-shaped values to. `description` is deliberately absent: it is
#: the API's own documentation, read by a developer tool rather than on a screen.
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

#: Keyword arguments given a table whose VALUES are read by a person and whose keys are what they
#: are looked up by: a setting's note under each of its choices, keyed by the choice.
COPY_TABLE_ARGUMENTS = frozenset({"choice_notes"})

#: Arguments that name a sweep, a key or a sentence, depending on the call: read only as a sentence.
SENTENCE_ONLY_ARGUMENTS = frozenset({"what", "reason"})

#: Never a screen's words: the API's own documentation (`description=`, read by a developer tool) and
#: the evidence a Site's catalog entry keeps of what a tool said (`seen=`, the tool's words).
NOT_COPY_ARGUMENTS = frozenset({"description", "seen"})

#: Calls whose first argument is a line a person reads: a dry run's line, a skip or a milestone.
SENTENCE_CALLS = frozenset({"PlanLine", "Skipped", "Reached", "say"})

#: Names an assignment gives to copy, whatever their case: a tidying's `title` and `detail`.
COPY_NAMES = frozenset({"title", "detail", "label", "help", "group_title", "question", "check"})

#: UPPER_CASE constants that hold words no screen shows, by `path:name`, each with why.
NOT_COPY_CONSTANTS = frozenset(
    {
        # The key the ledger files the worker count under: stored, looked up, never drawn.
        "src/sift/slices/importing/router.py:JOBS_AT_ONCE",
        # SQLite's own error text, matched against what the driver raised, never said.
        "src/sift/kernel/db_damage.py:_DAMAGE_WORDS",
        # A tool's own words for a read that failed, matched against what it said, never said.
        "src/sift/kernel/media_refusals.py:READ_FAILED_PHRASES",
        # Why a merge leaves each store alone, read by its test.
        "src/sift/kernel/access/merged.py:NOT_FOLLOWED",
        # Why the fetch skips each policy value, read by its test.
        "src/sift/slices/download/sources/fetcher.py:NOT_FOR_SIFTS_OWN_FETCH",
        # What a worker pool built without its parts tells whoever built it.
        "src/sift/kernel/jobs/job_context.py:_NO_WORKSPACES",
        "src/sift/kernel/jobs/job_context.py:_NO_CAPABILITIES",
    }
)

#: A string the rules cannot read, or should not, by `(path, text)`, each with why. The text is as
#: the reader sees it, a substitution read as a space.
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

#: The files whose sentence-shaped strings are all copy.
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

#: THE MODULES THAT SAY A HISTORY LINE, read whole like a copy module.
#:
#: One builder per act lives in `sentences.py`, but the readers beside it still write words of
#: their own into a line (a fold's "in ", the feed's "A deleted user", a decision worded when
#: shown), and a rule that read only the sentence module passed a retired word through any of
#: them. Every area's own `worded.py` (a decision's line, worded from what it recorded) is one of
#: these by its name: see `is_history_module`.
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
    # Insights: every statement the page says, and the recaps' cards, which add three phrases of
    # their own (the top Site, the busiest hour, the closing line). Built with History's own `said`
    # and `thing` and drawn by History's component, so the History word table holds them, but they
    # are SENTENCES, not captions: see `STATEMENT_MODULES`.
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

#: THE HISTORY MODULES THAT SAY A SENTENCE RATHER THAN A CAPTION.
#:
#: A History line is a caption: "Sift cannot download from ..." is how a record reads, so the
#: screen's contractions rule stands aside for it (`test_copy_vocabulary.NOT_ON_HISTORY_LINES`). An
#: Insights statement is read as a sentence, ends in a full stop and says "you" ("That's 12 hours
#: fewer than July."), so it keeps every rule, contractions included. Named here so that reading
#: these modules as History (the word table, the stand-in words) does not quietly take them OUT of
#: the one rule a statement is written to.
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

#: The file name every area's decision wording is written in (`kernel.workbench.Words`).
WORDED = "worded.py"

#: THE CALLS A HISTORY LINE IS BUILT FROM, and which of their arguments are its words: positions,
#: then keyword names. `None` is every positional argument.
#:
#: WHATEVER THEIR SHAPE, and that is why this is a rule of its own. A line is pieces, and a piece is
#: often ONE word ("Undone", "something", ", a file of theirs"), which the sentence rule above
#: refuses for having no space in it. `thing` names a thing, so only its words (the third argument)
#: are read: its kind and id are identifiers.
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

#: THE CALLS A DECISION'S LINE IS PUT TOGETHER WITH, in any module: what they are handed is its
#: pieces. Any other call in such a function (a `Named`, a lookup, a test) is read for nothing.
LINE_PIECES = frozenset({"Worded", "Reversal", "append", "extend", *LINE_CALLS})

#: What a decision's piece is read as, in any module (`history_copy_in`).
PIECE = "piece"

#: The suffix a word read inside a substitution carries after the rule that read its f-string.
SUBSTITUTED = "+sub"

#: THE MODULES WHOSE TABLES ARE WORDS: every string a dict holds as a VALUE is copy, whatever its
#: shape: a mark's tooltip ("Renamed"), a vantage word ("this file"), a copy's verb ("trimmed"). The
#: one module whose job is words; its keys are identifiers and stay unread. Its kind-to-kind table
#: (`LINKED_KINDS`) is read too, which costs nothing: an identifier is no word any list refuses.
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

#: THE WORDS A SAVED DECISION TITLE IS WRITTEN WITH, in a module that writes a receipt.
#:
#: A decision's title is saved when it is taken and is what a decision card and a History line
#: fall back to for every row that recorded nothing else, so the words a receipt writer passes as
#: its `title` and `detail` are History words, read by the History word table
#: (`test_history_says_the_word_table.py`), not only by the general copy checks.
SAVED_TITLE_VIAS = frozenset({"title", "detail", "assign:title", "assign:detail"})

#: The call that writes a receipt (`kernel.workbench.Recorder.record_on`).
RECEIPT_CALL = "record_on"

#: THE CALL A RUNNING TASK SAYS WHAT IT IS DOING WITH (`JobContext.set_note`), drawn on Activity.
#:
#: Read in the three shapes the tree hands it a sentence: a string written into the call; a call to
#: a helper in the same module whose RETURNS are the sentences (`_swept`,
#: `_handed_out`); and a local name assigned in the same function (`set_note(note)`). A module
#: constant (`MEASURING_FIRST`) is read already, by the upper-case assignment rule. Without it a
#: note could say "still going through the library..." with three full stops while the ellipsis
#: check held the server at zero.
NOTE_CALL = "set_note"


#: What rule 10's strings are read under.
WORDED_VIA = "words"


def is_history_module(where: str) -> bool:
    """Whether one module (by its path from the repository root) says History lines."""
    return where in HISTORY_MODULES or where.endswith(f"/{WORDED}")


def says_captions(where: str) -> bool:
    """Whether one module says History CAPTIONS: the register a record is written in, which the
    screen's contractions rule stands aside for. A statement module is read as History and is not
    one of these: see `STATEMENT_MODULES`."""
    return is_history_module(where) and where not in STATEMENT_MODULES


#: Exceptions nobody is meant to read: a programming error, not a refusal.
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

#: Sift's own exceptions that are raised by code FOR code (a setting declared wrongly, a broken
#: invariant, a tool's exit status) and reach a log rather than a screen. Judged by reading their
#: messages ("expected true or false", "  is not a condition", "webpinfo failed:  "), not traced to
#: every caller, so a class here that does reach a screen is a gap in this reader.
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
        # A task type no handler answers: a mistake in the code, met by its author.
        "UnknownJobType",
        "WebpError",
    }
)

#: A domain exception's name, or a class built to carry a sentence.
_REFUSAL = re.compile(
    r"^(?:HTTPException|Not[A-Z]\w*|No[A-Z]\w*|TooMany\w*|\w*(?:Refused|Rejected|Error|NotFound"
    r"|NotAllowed|Invalid|Missing|Report|Unavailable|Conflict|Taken)|_?[Rr]efused?|_bad|_?[Aa]nswer)$"
)

#: Calls whose arguments are for a log, not a screen.
_LOG_CALLS = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "print", "log"}
)

#: What a sentence looks like: a letter first, a space, and no character code needs and prose does
#: not use. SQL is refused by its opening keyword; a path or a user agent by a slash between words.
_SENTENCE = re.compile(r"^\s*[A-Za-z].*\s")
_CODE = re.compile(r"[{}<>=;\\|`]|\w/\w|%[a-zA-Z]|^\s*[a-z_]+\.[a-z_]+")
#: Punctuation prose shares with code: a semicolon between words, a breadcrumb's spaced `>`.
_PROSE_MARKS = re.compile(r"(?<=\w); (?=\w)| > (?=[A-Z])")
_SQL = re.compile(
    r"^\s*(?:SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|WITH|PRAGMA|REPLACE|FROM|WHERE|JOIN"
    r"|LEFT|AND|OR|ORDER|GROUP|CASE|WHEN|VALUES|SET|ON|IN|NOT|EXISTS|UNION|LIMIT)\b"
)
#: The values a column may hold, anywhere in a statement or a CHECK: a capital IN, then brackets with
#: quoted values and nothing else. They are stored words, never read by a person.
_STORED_VALUES = re.compile(r"\bIN\s*\(\s*'[^']*'(?:\s*,\s*'[^']*')*\s*\)")


@dataclass(frozen=True)
class Copy:
    """One piece of server copy: where it is written, the words, and which rule found it."""

    path: str
    line: int
    text: str
    via: str


#: A placeholder a sentence is filled in at (`{site}`, `{the subjects}`, `{folders:,}`): a gap in
#: it, not code.
_PLACEHOLDER = re.compile(r"\{[\w ]*(?::,)?\}")


def _statement_shaped(words: str) -> bool:
    """Whether a string is code or part of a statement, by the marks and lists only those hold."""
    return bool(_CODE.search(words) or _SQL.match(words) or _STORED_VALUES.search(words))


def sentence_shaped(text: str) -> bool:
    """Whether a string reads as words for a person rather than as code, SQL or a path."""
    words = _PROSE_MARKS.sub(" ", _PLACEHOLDER.sub(" ", text))
    return bool(_SENTENCE.match(words)) and not _statement_shaped(words)


#: A letter, which is all a piece of a line needs to be words.
_A_LETTER = re.compile(r"[A-Za-z]")


#: SQL written in mid-statement, which no sentence holds in capitals.
_SQL_WORDS = re.compile(
    r"\b(?:SELECT|FROM|WHERE|AS|THEN|END|JOIN|NULL|COALESCE|EXISTS|CASE|WHEN)\b"
)
_LETTERS = re.compile(r"[A-Za-z']+")


def prose_shaped(text: str) -> bool:
    """Whether a string reads as a sentence for a person wherever it sits: a capital first, three
    words or more, most of them lower case, and no SQL."""
    words = _LETTERS.findall(text)
    return (
        sentence_shaped(text)
        and text.lstrip()[:1].isupper()
        and len(words) >= 3
        and sum(word.islower() for word in words) >= 0.6 * len(words)
        and not _SQL_WORDS.search(text)
    )


#: Punctuation and brackets a piece of a sentence starts or ends with, around its words.
_AROUND = " \n.,:;%()'\"\u2026\u2014"

#: Two words or more, or one written as a label.
_PHRASE = re.compile(
    r"(?:[A-Za-z]|\d[\d,]* (?=[a-z]{3}))[\w'-]*(?:[,.:;!?%)\"']*[ \n]+[(\"']*[A-Za-z0-9][\w'.,-]*)+"
)
_LABEL = re.compile(r"[A-Z][a-z]+(?:-[a-z]+)*")

#: What a phrase that is code has: a mark prose does not use, a dotted or underscored name, a flag,
#: a media type.
_PHRASE_CODE = re.compile(
    r"[{}<>=\\|`*#$@\[\]]|%(?=\w)|\w/\w|\w_\w|[a-z]\.[a-z]|(?:^|\s)-"
    r"|\b(?:[A-Z]+ BY|AND|OR|NOT|IN|IS|ELSE|ON)\b"
)


#: A rate's unit, the one slash prose holds.
_RATE = re.compile(r"\b(?:KB|MB|tasks)/(?:s|min)\b")


def _is_code(text: str) -> bool:
    """Whether a phrase is code or SQL, in capitals anywhere in it."""
    text = _RATE.sub("a rate", text)
    return bool(_PHRASE_CODE.search(text) or _SQL.match(text) or _SQL_WORDS.search(text))


def phrase_shaped(text: str) -> bool:
    """Whether a string is a piece of wording: words with a space between, or one label."""
    words = _PLACEHOLDER.sub(" ", text)
    if _is_code(words):
        return False
    words = words.strip(_AROUND)
    return bool(_LABEL.fullmatch(words) or _PHRASE.fullmatch(words))


def word_shaped(text: str) -> bool:
    """Whether a string is words of ANY length (one word included) rather than code or SQL.

    The test for a piece of a History line, which is often a single word; see `LINE_CALLS`.
    """
    words = _PROSE_MARKS.sub(" ", _PLACEHOLDER.sub(" ", text))
    return bool(_A_LETTER.search(words)) and not _statement_shaped(words)


def _line_words(call: ast.Call) -> Iterator[ast.expr]:
    """The arguments of one line-builder call that are its words. See `LINE_CALLS`."""
    positions, names = LINE_CALLS[_callee(call)]
    for at, argument in enumerate(call.args):
        if positions is None or at in positions:
            yield argument
    for keyword in call.keywords:
        if keyword.arg in names:
            yield keyword.value


def _words_in(node: ast.AST) -> Iterator[tuple[int, str]]:
    """Every whole string under `node`, less the identifiers a line is built WITH: a dict's keys (a
    slot name, a kind), what a comparison compares and what a subscript looks up, at any depth."""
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
            # A line built inside a line: only ITS words: a `thing`'s kind and id are not.
            stack.extend(reversed(list(_line_words(current))))
            continue
        stack.extend(reversed(list(ast.iter_child_nodes(current))))


def _text_of(node: ast.expr) -> str | None:
    """The words of a string expression, a substitution read as a space. None if not a string."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else " "
            for part in node.values
        )
    return None


def _strings_in(node: ast.AST) -> Iterator[tuple[int, str]]:
    """Every whole string expression under `node`, an f-string read once rather than per piece."""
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
    """`ast.walk`'s nodes of these kinds (all, for none named) in its order, the tree walked once
    however many rules ask. Keyed by the tree itself, which it holds: no other tree can match."""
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
    """Every node inside a log or print call, so nothing in one is read as copy."""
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
    """Every node of an assignment `NOT_COPY_CONSTANTS` names, so no rule reads it."""
    found: set[int] = set()
    for node in _nodes(tree, ast.Assign, ast.AnnAssign):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(f"{where}:{_target_name(one)}" in NOT_COPY_CONSTANTS for one in targets):
                found.update(id(inner) for inner in ast.walk(node))
    return found


def copy_in(source: str, where: str) -> list[Copy]:
    """Every piece of copy in one Python module. `where` is its path from the repository root."""
    try:
        tree = ast.parse(source)
    except SyntaxError:  # pragma: no cover - ruff would have failed first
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
                    # A table's KEYS are what it is looked up by, never what it says: the stale
                    # phrases `sentences.STALE_IN_A_TITLE` replaces are its keys, and read as copy
                    # they counted the very words the table exists to take off the screen.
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
        # What a comparison compares and what a subscript looks up are keys, never words shown.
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
        # The literal pieces of an f-string are read as the f-string, never again on their own.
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

    # The words an f-string read as copy substitutes are copy too, under the rule that read it.
    for node in _nodes(tree, ast.JoinedStr):
        if isinstance(node, ast.JoinedStr) and id(node) not in skip:
            read_as = seen.get((node.lineno, _text_of(node) or ""))
            if read_as is not None:
                for line, text in _substituted(node):
                    emit(line, text, f"{read_as}{SUBSTITUTED}")

    # Last, so a string another rule reads keeps that rule's name.
    for line, text in _worded_in(tree, skip | _programming_errors(tree) | _raised_notes(tree)):
        emit(line, text, WORDED_VIA)
    return sorted(found, key=lambda one: (one.line, one.text))


#: A key, a kind or a path, which a one-word value under a copy name can also be.
_KEY = re.compile(r"[a-z0-9_.:/-]+")


def _substituted(joined: ast.JoinedStr) -> Iterator[tuple[int, str]]:
    """The words an f-string substitutes: a conditional's arms, an `or` fallback, a `.get` default,
    at any depth, and never what is compared, looked up or called for anything else."""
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
    """The module's own functions, by name."""
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }


def _helped(
    value: ast.expr, helpers: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
) -> Iterator[tuple[int, str]]:
    """When `value` calls one of the module's own helpers: the words it is handed and the words
    it returns, whatever their shape, as a copy argument's own value is read."""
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
    """Whether a function puts a decision's line together: it builds a `Worded`, or returns
    pieces led by `DOER`."""
    return any(_leads_a_line(node) for node in ast.walk(function))


def _leads_a_line(node: ast.AST) -> bool:
    if isinstance(node, ast.Return):
        first = node.value.elts[:1] if isinstance(node.value, ast.Tuple) else []
        return any(isinstance(one, ast.Name) and one.id == "DOER" for one in first)
    return isinstance(node, ast.Call) and _callee(node) == "Worded"


def _pieces_in(
    function: ast.FunctionDef | ast.AsyncFunctionDef, skip: set[int]
) -> Iterator[tuple[int, str]]:
    """Every piece of words in a function that puts a decision's line together: rule 8. A
    comparison, a lookup, a docstring and every call but `LINE_PIECES` are read for nothing."""
    yield from _pieces(function.body[1:] if _has_docstring(function) else function.body, skip)


def _pieces(nodes: list[ast.stmt] | list[ast.expr], skip: set[int]) -> Iterator[tuple[int, str]]:
    """The words in some code that a value is built from, read the way `_pieces_in` says."""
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
    """`warnings.append("...")`: a list of warnings a screen draws (the hardware report)."""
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
    """Every node inside a builtin or internal exception's call, or a `description=`."""
    found: set[int] = set()
    for node in _nodes(tree, ast.Call, ast.keyword):
        if isinstance(node, ast.Call) and _callee(node) in BUILTIN_EXCEPTIONS | INTERNAL_EXCEPTIONS:
            found.update(id(inner) for inner in ast.walk(node))
        if isinstance(node, ast.keyword) and node.arg in NOT_COPY_ARGUMENTS:
            found.update(id(inner) for inner in ast.walk(node))
    return found


@lru_cache(maxsize=2)
def _excluded(tree: ast.AST) -> set[int]:
    """A dict's keys, what a comparison compares and what a subscript looks up, and the literal
    pieces of an f-string: never words on their own."""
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
            found.add(id(node.value))  # a field's docstring: a bare string statement
    return found


#: Calls whose strings are names a program reads: a query, a header, a process, a file's own bytes.
_NAMED_CALLS = frozenset(
    {"compile", "encode", "endswith", "execute", "executemany", "executescript", "find"}
    | {"getLogger", "header", "join", "Literal", "query", "register_function", "replace", "run"}
    | {"scalar", "span", "split", "startswith", "strftime", "strip", "sub", "TypeVar"}
)


def _named_not_worded(tree: ast.AST) -> set[int]:
    """Every string handed to a call that names something (`_NAMED_CALLS`), or to `what=` and
    `reason=`, which name a sweep as often as they say a sentence; the key a lookup is given; and
    a type written as a string, and a list of a module's or a structure's own names."""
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
    """Rule 7: every prose-shaped string not ruled out."""
    excluded = skip | _excluded(tree)
    for node in _nodes(tree, ast.Constant, ast.JoinedStr):
        if isinstance(node, ast.Constant | ast.JoinedStr) and id(node) not in excluded:
            text = _text_of(node)
            if text is not None and prose_shaped(text):
                yield node.lineno, text


#: What a raise of these says goes out in the answer: `Unreadable` is the reason inside Search's own
#: sentence, and an `HTTPException` is a refusal's detail.
_ANSWERED = frozenset({"HTTPException", "Unreadable"})


def _raised_notes(tree: ast.AST) -> set[int]:
    """Every message a `raise` carries that is written as a note rather than a sentence: no capital
    and no full stop, and is not `_ANSWERED`. `unplaced` lists them."""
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
    """`n == 1`, `n != 1`, `n > 1`, or a name that says it: which form of a word to write."""
    if isinstance(test, ast.Compare):
        return any(isinstance(one, ast.Constant) and one.value == 1 for one in test.comparators)
    return isinstance(test, ast.Name) and test.id in ("one", "single", "alone")


#: A word of a sentence, with the punctuation and quotes around it.
_PLAIN_WORD = re.compile(r"[('\"]*(?:[A-Z]?[a-z]+(?:['-][a-z]+)*|[AI])['\"]*[.,:;?!)]*['\"]?")

#: A query's own comment, a table's statement and a pattern hold sentences no screen shows.
_COMMENTED = re.compile(r"^\s*--|\bTABLE\b|\\[.(]")


def _whole_sentence(text: str) -> bool:
    """Six words or more, nearly all of them plain, and a stop at the end: words for a person even
    with a code mark or a query's verb among them ("the name=value line your browser shows.")."""
    if _COMMENTED.search(text):
        return False
    words = text.split()
    plain = sum(bool(_PLAIN_WORD.fullmatch(word)) for word in words)
    return len(words) >= 6 and plain >= 0.7 * len(words) and words[-1].rstrip("'\")")[-1:] in ".!?"


def _word_beside_a_value(node: ast.expr) -> bool:
    """A string with a word and a space beside what it substitutes: `f"{n} files"`, `", {n} times"`."""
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
    """Rule 10: every string whose shape says it is words, not ruled out."""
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
    """`(line, text, exception)`: the prose a builtin or internal exception carries, which reaches a
    screen only if something catches it and shows it, and the notes any other raise carries
    (`_raised_notes`) that no rule of `copy_in` reads. Listed for a person, never counted."""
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
    """Every string a task's progress note can be, in the shapes `NOTE_CALL` names."""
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
    """Every server module that can put words on a screen: not a test, a fixture or a schema."""
    return sorted(
        path
        for path in SERVER.rglob("*.py")
        if "tests" not in path.parts
        and "testing" not in path.parts
        and not path.name.startswith("test_")
        # A schema module is DDL and migration steps from end to end: a column list, never a line.
        and path.name != "schema.py"
    )


def server_copy(only: Collection[str] | None = None) -> list[Copy]:
    """Every piece of server copy in the tree, or in the files named in `only`."""
    found: list[Copy] = []
    for path in server_files():
        where = path.relative_to(REPO).as_posix()
        if only is not None and where not in only:
            continue
        found.extend(copy_in(path.read_text(encoding="utf-8"), where))
    return found


def writes_a_receipt(source: str) -> bool:
    """Whether a module CALLS `record_on`: writes a decision's receipt, and so its saved title."""
    try:
        tree = ast.parse(source)
    except SyntaxError:  # pragma: no cover - ruff would have failed first
        return False
    return any(
        isinstance(node, ast.Call) and _callee(node) == RECEIPT_CALL for node in ast.walk(tree)
    )


def history_copy() -> list[Copy]:
    """Every word a History screen can say that the SOURCE holds: the History modules whole, and
    the saved title and detail of every decision a receipt writer takes (`SAVED_TITLE_VIAS`).

    What it cannot see is a title built by a helper with no copy-shaped name in another module, and
    a title already saved in somebody's library: the first is the general limit of this reader, the
    second is data, which `sentences.today_words` rewrites when it is drawn.
    """
    found: list[Copy] = []
    for path in server_files():
        where = path.relative_to(REPO).as_posix()
        found.extend(history_copy_in(path.read_text(encoding="utf-8"), where))
    return found


def history_copy_in(source: str, where: str) -> list[Copy]:
    """One module's History words: all its copy if it says History lines, its saved titles if it
    writes a receipt, and nothing otherwise. See `history_copy`."""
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
    """The words of a local name that a receipt's `title` or `detail` substitutes, in the same
    function: `freed = f" That freed {n} bytes."` read into `detail=f"... {freed} ..."`.

    An f-string reads its substitutions as a space (they are data), and a phrase a writer builds
    into a local first is data by that rule, except that here it is the writer's own words,
    saved into the title for good. Read as `saved:<name>`.
    """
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
