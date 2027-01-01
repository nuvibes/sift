# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from tests.gates import server_copy, vocabulary

BASELINE = Path(__file__).resolve().parent / "data" / "history_ratchets.json"

_NOTE = (
    "History words counted per file (tests/gates/history_ratchets.py). Each number may only FALL. "
    "Record a fall with: python -m tests.gates.history_ratchets --record"
)

UNNAMED = re.compile(r"\b(?:a file|something|someone|somebody)\b", re.IGNORECASE)


def history_word_patterns() -> list[tuple[re.Pattern[str], str, str]]:
    return [
        (re.compile(vocabulary.word_pattern(word), re.IGNORECASE), word, instead)
        for word, instead, where in vocabulary.scoped_wrong_words()
        if where == vocabulary.scope("history_screens")
    ]


def history_words_in(text: str) -> list[tuple[str, str]]:
    return [
        (match.group(0), instead)
        for pattern, _word, instead in history_word_patterns()
        for match in pattern.finditer(text)
    ]


INSIGHTS = "src/sift/slices/insights/"
INSIGHTS_OWN = frozenset({"session"})


def insights_words_in(text: str) -> list[tuple[str, str]]:
    return [one for one in history_words_in(text) if one[0].lower() not in INSIGHTS_OWN]


def unnamed_words_in(text: str) -> list[tuple[str, str]]:
    return [
        (match.group(0), "the thing's name, or the line in the passive")
        for match in UNNAMED.finditer(text)
    ]


BYTES = re.compile(r"\bbytes\b", re.IGNORECASE)


def raw_figures_in(text: str) -> list[tuple[str, str]]:
    return [(match.group(0), "a size in KB, MB or GB") for match in BYTES.finditer(text)]


CHECKS: dict[str, Callable[[str], list[tuple[str, str]]]] = {
    "history_words": history_words_in,
    "unnamed_words": unnamed_words_in,
    "raw_figures": raw_figures_in,
}


def found_in(one: server_copy.Copy, check: str) -> list[tuple[str, str]]:
    if check == "history_words" and one.path.startswith(INSIGHTS):
        return insights_words_in(one.text)
    return CHECKS[check](one.text)


def counts(copy: Sequence[server_copy.Copy], check: str) -> dict[str, int]:
    found: Counter[str] = Counter()
    for one in copy:
        hits = len(found_in(one, check))
        if hits:
            found[one.path] += hits
    return dict(sorted(found.items()))


def where(copy: Sequence[server_copy.Copy], check: str, paths: set[str]) -> list[str]:
    return [
        f"    {one.path}:{one.line}  {found!r} -> {instead}\n        {one.text.strip()[:100]}"
        for one in copy
        if one.path in paths
        for found, instead in found_in(one, check)
    ]


def compare(now: dict[str, int], recorded: dict[str, int]) -> tuple[list[str], list[str]]:
    rises, falls = [], []
    for path in sorted(set(now) | set(recorded)):
        today, allowed = now.get(path, 0), recorded.get(path, 0)
        if today > allowed:
            rises.append(f"{path}: {today}, recorded {allowed}")
        elif today < allowed:
            falls.append(f"{path}: {today}, recorded {allowed}")
    return rises, falls


def recorded(check: str) -> dict[str, int]:
    data: dict[str, dict[str, int]] = json.loads(BASELINE.read_text(encoding="utf-8"))
    return data.get(check, {})


def held(check: str, copy: Sequence[server_copy.Copy]) -> str | None:
    now = counts(copy, check)
    rises, falls = compare(now, recorded(check))
    if rises:
        risen = {line.split(":", 1)[0] for line in rises}
        return (
            f"\n{check}: a file says more of it than was recorded.\n\n  "
            + "\n  ".join(rises)
            + "\n\n"
            + "\n".join(where(copy, check, risen)[:40])
            + "\n"
        )
    if falls:
        return (
            f"\n{check}: the count FELL. Record it so it cannot be given back:\n"
            "    python -m tests.gates.history_ratchets --record\n\n  " + "\n  ".join(falls)
        )
    return None


def _record() -> int:
    copy = server_copy.history_copy()
    now = {check: counts(copy, check) for check in CHECKS}
    if BASELINE.exists():
        rose = [
            f"{check} {line}"
            for check in CHECKS
            for line in compare(now[check], recorded(check))[0]
        ]
        if rose:
            print(  # nosemgrep: sift-no-print-or-raw-logger
                "Not recorded: these ROSE, and a rise is fixed, not recorded:\n  "
                + "\n  ".join(rose)
            )
            return 1
    BASELINE.write_text(
        json.dumps({"_note": _NOTE, **now}, indent="\t") + "\n", encoding="utf-8", newline="\n"
    )
    totals = ", ".join(f"{check} {sum(now[check].values())}" for check in CHECKS)
    print(f"recorded {BASELINE.name}: {totals}")  # nosemgrep: sift-no-print-or-raw-logger
    return 0


if __name__ == "__main__":
    sys.exit(_record() if "--record" in sys.argv else 2)
