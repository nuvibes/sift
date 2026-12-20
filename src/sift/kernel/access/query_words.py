# SPDX-License-Identifier: AGPL-3.0-or-later
"""The words of a typed query as the patterns the word index, LIKE and GLOB take."""

from __future__ import annotations

import json

from sift.kernel.text import printable

#: The trigram index holds runs of three characters, so a shorter term is not in it.
MIN_TEXT_TERM = 3


def fts_match(text: str | None) -> str | None:
    """Free text as an FTS5 match of quoted literals; short terms go to `fts_contains`, as dropping
    one would widen the search, and control characters go, as a NUL ends FTS5's string."""
    if text is None:
        return None
    terms = [term for term in _terms(text) if len(term) >= MIN_TEXT_TERM]
    if not terms:
        return None
    return " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)


def fts_contains(text: str | None) -> str | None:
    """The terms too short for the index, as LIKE bodies with their wildcards escaped."""
    if text is None:
        return None
    terms = [_like(term) for term in _terms(text) if len(term) < MIN_TEXT_TERM]
    if not terms:
        return None
    return json.dumps(terms)


def fts_patterns(text: str | None) -> tuple[str | None, str | None]:
    """`fts_match`'s terms folded as the index folds: LIKE where every case is ASCII, else GLOB."""
    terms = [term for term in _terms(text or "") if len(term) >= MIN_TEXT_TERM]
    likes = [_like(term) for term in terms if all(_cases(one).isascii() for one in term)]
    globs = [
        "*" + "".join(_glob_char(one) for one in term) + "*"
        for term in terms
        if not all(_cases(one).isascii() for one in term)
    ]
    return (json.dumps(likes) if likes else None, json.dumps(globs) if globs else None)


#: Capitals whose lowercase is a common letter but which `upper()` never gives back.
_OTHER_CAPITALS = {
    "k": "\u212a",
    "\u00e5": "\u212b",
    "\u03c9": "\u2126",
    "\u03b8": "\u03f4",
    "\u00df": "\u1e9e",
}


def _cases(char: str) -> str:
    """Every case of a character."""
    lower = char.lower() if len(char.lower()) == 1 else char
    cases = {lower, lower.upper(), lower.title(), _OTHER_CAPITALS.get(lower, lower)}
    return "".join(sorted(one for one in cases if len(one) == 1 and one.lower() == lower)) or char


def _glob_char(char: str) -> str:
    """A character as GLOB reads it, every case of it allowed."""
    cases = _cases(char)
    return f"[{cases}]" if len(cases) > 1 or char in "*?[" else char


def _terms(text: str) -> list[str]:
    """The words of a query, with everything that is not text taken out of them."""
    return [cleaned for cleaned in (_printable(term) for term in text.split()) if cleaned]


def _like(term: str) -> str:
    """A term as a LIKE pattern body, with the wildcards made literal. A NUL goes: LIKE reads a
    pattern only up to one, which would cut what was typed short, and no stored text holds one
    (`kernel/text.py`)."""
    return term.replace("\x00", "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


#: The read side of `kernel/text.py`'s rule, so nothing stored is stripped from a query.
_printable = printable


def like_anywhere(term: str) -> str:
    """A term as a LIKE pattern matching anywhere, with its wildcards escaped."""
    return f"%{_like(term)}%"
