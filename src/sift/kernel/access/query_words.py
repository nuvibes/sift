# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from sift.kernel.text import printable

MIN_TEXT_TERM = 3


def fts_match(text: str | None) -> str | None:
    # quirk: FTS5's trigram index finds nothing for a term under three characters
    if text is None:
        return None
    terms = [term for term in _terms(text) if len(term) >= MIN_TEXT_TERM]
    if not terms:
        return None
    return " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)


def fts_contains(text: str | None) -> str | None:
    if text is None:
        return None
    terms = [_like(term) for term in _terms(text) if len(term) < MIN_TEXT_TERM]
    if not terms:
        return None
    return json.dumps(terms)


def fts_patterns(text: str | None) -> tuple[str | None, str | None]:
    terms = [term for term in _terms(text or "") if len(term) >= MIN_TEXT_TERM]
    likes = [_like(term) for term in terms if all(_cases(one).isascii() for one in term)]
    globs = [
        "*" + "".join(_glob_char(one) for one in term) + "*"
        for term in terms
        if not all(_cases(one).isascii() for one in term)
    ]
    return (json.dumps(likes) if likes else None, json.dumps(globs) if globs else None)


_OTHER_CAPITALS = {
    "k": "\u212a",
    "\u00e5": "\u212b",
    "\u03c9": "\u2126",
    "\u03b8": "\u03f4",
    "\u00df": "\u1e9e",
}


def _cases(char: str) -> str:
    lower = char.lower() if len(char.lower()) == 1 else char
    cases = {lower, lower.upper(), lower.title(), _OTHER_CAPITALS.get(lower, lower)}
    return "".join(sorted(one for one in cases if len(one) == 1 and one.lower() == lower)) or char


def _glob_char(char: str) -> str:
    cases = _cases(char)
    return f"[{cases}]" if len(cases) > 1 or char in "*?[" else char


def _terms(text: str) -> list[str]:
    return [cleaned for cleaned in (_printable(term) for term in text.split()) if cleaned]


def _like(term: str) -> str:
    return term.replace("\x00", "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_printable = printable


def like_anywhere(term: str) -> str:
    return f"%{_like(term)}%"
