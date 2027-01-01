# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import unicodedata

UNPRINTABLE = frozenset({*range(0x20), 0x7F})

# quirk: Python cannot encode a lone surrogate as UTF-8, so binding one to SQLite raises
SURROGATES = frozenset(range(0xD800, 0xE000))

# quirk: Unicode's direction overrides and isolates reorder the text that follows them
INVISIBLE = frozenset(
    {0x200B, 0x2060, 0xFEFF, 0x00AD, *range(0x202A, 0x202F), *range(0x2066, 0x206A)}
)


QUOTE = '"'


def printable(text: str) -> str:
    composed = unicodedata.normalize("NFC", text)
    return "".join(
        character
        for character in composed
        if ord(character) not in UNPRINTABLE
        and ord(character) not in SURROGATES
        and ord(character) not in INVISIBLE
    )


def clean_name(value: str, *, what: str) -> str:
    if QUOTE in value:
        raise ValueError(f"{what} cannot contain a double quote \u2014 the search box uses it")
    cleaned = printable(value).strip()
    if not cleaned:
        raise ValueError(f"{what} cannot be blank")
    return cleaned


def clean_stored_text(value: str) -> str:
    return printable(value)


def clean_token_text(value: str) -> str:
    return printable(value).replace(QUOTE, "")


def stripped_or_none(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def non_empty_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
