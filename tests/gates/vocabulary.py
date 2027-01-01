# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

VOCABULARY = Path(__file__).resolve().parent / "data" / "vocabulary.json"


@dataclass(frozen=True)
class Rule:
    list_name: str
    pattern: re.Pattern[str]
    instead: str
    example: str

    def found_in(self, text: str) -> list[str]:
        return [match.group(0) for match in self.pattern.finditer(text)]


@cache
def load() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(VOCABULARY.read_text(encoding="utf-8"))
    return loaded


def compile_pattern(entry: dict[str, Any]) -> re.Pattern[str]:
    flags = 0 if entry.get("case") else re.IGNORECASE
    return re.compile(entry["pattern"], flags)


def rules(list_name: str) -> tuple[Rule, ...]:
    return tuple(
        Rule(
            list_name=list_name,
            pattern=compile_pattern(entry),
            instead=entry.get("instead") or entry.get("american") or "",
            example=entry["example"],
        )
        for entry in load()[list_name]
    )


RATCHETED: tuple[str, ...] = ()

HELD_AT_ZERO = (
    "spelling",
    "typography",
    "plainer_words",
    "capital_names",
    "paths",
    "retired_words",
    "insider_phrases",
    "contractions",
    "phrasing",
    "lower_case_names",
)


def word_pattern(word: str) -> str:
    head = r"\b" if word[:1].isalnum() or word[:1] == "_" else ""
    tail = r"\b" if word[-1:].isalnum() or word[-1:] == "_" else ""
    return f"{head}{re.escape(word)}{tail}"


def wrong_words() -> dict[str, str]:
    return {entry["word"]: entry["instead"] for entry in load()["wrong_words"]}


def scope(name: str) -> tuple[str, ...]:
    found: list[str] = load()["scopes"][name]
    return tuple(found)


def scoped_wrong_words() -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    return tuple(
        (entry["word"], entry["instead"], scope(entry["scope"]))
        for entry in load()["scoped_wrong_words"]
    )


def sign_in_screens() -> tuple[str, ...]:
    return tuple(load()["sign_in"]["screens"])


def sign_in_words() -> tuple[str, ...]:
    return tuple(load()["sign_in"]["words"])


def allowed_sentences() -> tuple[str, ...]:
    return tuple(load()["allowed_sentences"]["phrases"])


def proper_names() -> frozenset[str]:
    return frozenset(load()["proper_names"]["words"])


def proper_phrases() -> tuple[str, ...]:
    return tuple(load()["proper_names"]["phrases"])


_A_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\u2019./+-]*")


def is_a_name(word: str) -> bool:
    names = proper_names()
    if word in names or word.isupper():
        return True
    if word.endswith(("'s", "\u2019s")) and len(word) > 2:
        return is_a_name(word[:-2])
    stem = word[:-1]
    return word.endswith("s") and len(stem) >= 2 and (stem in names or stem.isupper())


def not_sentence_case(label: str) -> list[str]:
    judged = label
    for phrase in proper_phrases():
        judged = judged.replace(phrase, "")
    return [
        word for word in _A_WORD.findall(judged)[1:] if word[0].isupper() and not is_a_name(word)
    ]


def banned_everywhere() -> tuple[dict[str, Any], ...]:
    return tuple(load()["banned_everywhere"]["entries"])


def verbs(where: str = "") -> tuple[str, ...]:
    table = load()["verbs"]
    return tuple(
        one["verb"]
        for one in (*table["allowed"], *table["also_allowed"])
        if "scope" not in one or any(fragment in where for fragment in scope(one["scope"]))
    )


def verb_replacements() -> tuple[Rule, ...]:
    return tuple(
        Rule("verbs", compile_pattern(entry), entry["instead"], entry["example"])
        for entry in load()["verbs"]["replaces"]
    )


def starts_with_a_verb(label: str, where: str = "") -> bool:
    words = re.sub(r"^[^A-Za-z]+", "", label).lower()
    for verb in verbs(where):
        lowered = verb.lower()
        if words == lowered or words.startswith(lowered + " ") or words.startswith(lowered + ","):
            return True
    return False


def retired_heading_pairs() -> tuple[tuple[str, str], ...]:
    return tuple((one["old"], one["now"]) for one in load()["retired_headings"])


def every_example() -> list[tuple[str, re.Pattern[str], str]]:
    data = load()
    found: list[tuple[str, re.Pattern[str], str]] = []
    for list_name in (*RATCHETED, *HELD_AT_ZERO):
        for entry in data[list_name]:
            found.append(
                (f"{list_name}: {entry['pattern']}", compile_pattern(entry), entry["example"])
            )
    for entry in data["verbs"]["replaces"]:
        found.append(
            (f"verbs.replaces: {entry['pattern']}", compile_pattern(entry), entry["example"])
        )
    for entry in data["banned_everywhere"]["entries"]:
        found.append(
            (
                f"banned_everywhere: {entry['name']}",
                re.compile(entry["pattern"], re.IGNORECASE),
                entry["example"],
            )
        )
    for where, entry in _copy_rule_entries():
        found.append((f"{where}: {entry['pattern']}", compile_pattern(entry), entry["example"]))
    return found


def copy_rules() -> dict[str, dict[str, str]]:
    return {name: meta for name, meta in load()["copy_rules"].items() if not name.startswith("_")}


def row_shape() -> dict[str, Any]:
    return dict(load()["row_shape"])


ROW_PATTERN_LISTS = ("label_opening", "person", "help_opening", "help_negation")


def _copy_rule_entries() -> list[tuple[str, dict[str, Any]]]:
    data = load()
    found = [(name, entry) for name in copy_rules() for entry in data[name]]
    shape = row_shape()
    found += [(f"row_shape.{name}", entry) for name in ROW_PATTERN_LISTS for entry in shape[name]]
    return found


def every_pass() -> list[tuple[str, re.Pattern[str], str]]:
    return [
        (f"{where}: {entry['pattern']}", compile_pattern(entry), entry["passes"])
        for where, entry in _copy_rule_entries()
    ]


def row_faults(kind: str, text: str) -> list[str]:
    shape = row_shape()
    words = len(re.findall(shape["word"], text))
    found: list[str] = []

    def hits(name: str) -> bool:
        return any(compile_pattern(entry).search(text) for entry in shape[name])

    if kind == "label":
        if words > shape["label_words"]:
            found.append("label_words")
        if text.rstrip().endswith((".", "?", "!")):
            found.append("label_sentence")
        if hits("label_opening"):
            found.append("label_opening")
    else:
        if words > shape["help_words"]:
            found.append("help_words")
        if len(re.findall(shape["sentence_end"], text.strip())) > shape["help_sentences"]:
            found.append("help_sentences")
        if hits("help_opening"):
            found.append("help_opening")
        if hits("help_negation"):
            found.append("help_negation")
    if hits("person"):
        found.append("person")
    return found


CHECKS = ("wrong_words", *RATCHETED)


@cache
def _wrong_word_rules() -> tuple[Rule, ...]:
    return tuple(
        Rule(
            "wrong_words",
            re.compile(word_pattern(word), re.IGNORECASE),
            instead,
            word,
        )
        for word, instead in wrong_words().items()
    )


@cache
def _rules_for(check: str) -> tuple[Rule, ...]:
    return _wrong_word_rules() if check == "wrong_words" else rules(check)


def offences(check: str, text: str) -> list[tuple[str, str]]:
    if any(allowed in text for allowed in allowed_sentences()):
        return []
    return [(found, rule.instead) for rule in _rules_for(check) for found in rule.found_in(text)]
