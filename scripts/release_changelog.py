# SPDX-License-Identifier: AGPL-3.0-or-later
"""CHANGELOG.md read as a release reads it: its sections and the notes each one publishes."""

from __future__ import annotations

import datetime
import itertools
import re
from collections.abc import Iterator
from typing import NamedTuple

from release_common import ROOT, ReleaseFailed, _version_key

#: The section that collects changes before a version carries them.
UNRELEASED = "Unreleased"


_SECTION = re.compile(r"^##(?!#)\s*(?P<title>.*?)\s*$")


_VERSION_TITLE = re.compile(
    r"^(?P<version>\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)(?:\s+-\s+(?P<date>\d{4}-\d{2}-\d{2}))?$"
)


_FENCE = re.compile(r"^\s{0,3}(```|~~~)")


#: What opens a part of the notes, an area inside it, and one note.
_PART = re.compile(r"^###(?!#)")


_AREA = re.compile(r"^\*\*[^*]+\*\*\s*$")


_NOTE = re.compile(r"^[-*+]\s")


#: The part of the notes that is never shortened.
_KNOWN_LIMITS = re.compile(r"^###\s+Known limits\s*$")


_LINK_DEFINITION = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*\S")


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


_CODE_SPAN = re.compile(r"(`+).+?\1")


#: What the Updates screen does not draw: a note written with one of these reads differently there
#: than on the release page. Looked for outside code, where the characters are meant literally.
_UNDRAWN = (
    (re.compile(r"<[A-Za-z/!?][^>\n]*>"), "an HTML tag, which the Updates screen shows as text"),
    (re.compile(r"^\s{0,3}\|"), "a table, which the Updates screen shows as rows of pipes"),
    (re.compile(r"^\s{0,3}>"), "a quote, which the Updates screen shows with its marker"),
)


class ChangelogSection(NamedTuple):
    """One `## ` section: Unreleased or a version, its date if it has one, and its text."""

    title: str
    date: str | None
    body: str


def _lines(text: str) -> Iterator[tuple[str, bool]]:
    """Each line, and whether it belongs to a block of code, its fences included."""
    fence: str | None = None
    for line in text.splitlines():
        opened = _FENCE.match(line)
        yield line, fence is not None or opened is not None
        if opened is not None:
            if fence is None:
                fence = opened.group(1)
            elif opened.group(1) == fence:
                fence = None


def read_changelog(text: str) -> list[ChangelogSection]:
    """Every section in order: Unreleased first, then each version once, newest first."""
    sections: list[ChangelogSection] = []
    title: tuple[str, str | None] | None = None
    lines: list[str] = []
    for line, code in _lines(text):
        if not code and (heading := _SECTION.match(line)) is not None:
            if title is not None:
                sections.append(ChangelogSection(*title, "\n".join(lines)))
            title, lines = _section_title(heading["title"]), []
            continue
        lines.append(line)
    if title is not None:
        sections.append(ChangelogSection(*title, "\n".join(lines)))
    _refuse_out_of_order(sections)
    return sections


def _refuse_out_of_order(sections: list[ChangelogSection]) -> None:
    titles = [one.title for one in sections]
    if UNRELEASED in titles[1:]:
        raise ReleaseFailed(f"CHANGELOG.md has `## {UNRELEASED}` below a version; it goes first.")
    versions = [one for one in titles if one != UNRELEASED]
    for newer, older in itertools.pairwise(versions):
        if _version_key(newer) <= _version_key(older):
            raise ReleaseFailed(
                f"CHANGELOG.md lists {older} below {newer}. Versions run newest first, each once."
            )


def _section_title(title: str) -> tuple[str, str | None]:
    if title == UNRELEASED:
        return UNRELEASED, None
    found = _VERSION_TITLE.match(title)
    if found is None:
        raise ReleaseFailed(
            f"CHANGELOG.md has a section headed {title!r}. A section is `## {UNRELEASED}`, "
            "`## <version>` or `## <version> - <YYYY-MM-DD>`."
        )
    if found["date"] is not None:
        try:
            datetime.date.fromisoformat(found["date"])
        except ValueError:
            raise ReleaseFailed(
                f"CHANGELOG.md dates {found['version']} {found['date']}, which is not a date."
            ) from None
    return found["version"], found["date"]


def release_notes(body: str) -> str:
    """A section's whole text, at any length; what the Updates screen would draw differently is
    refused."""
    kept: list[str] = []
    problems: list[str] = []
    for line, code in _lines(_HTML_COMMENT.sub("", body)):
        if not code:
            if _LINK_DEFINITION.match(line):
                continue
            prose = _CODE_SPAN.sub("", line)
            problems += [f"{why}: {line.strip()}" for rule, why in _UNDRAWN if rule.search(prose)]
        kept.append(line.rstrip())
    if problems:
        raise ReleaseFailed("CHANGELOG.md uses " + "\n  ".join(problems))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip("\n")


class _Area(NamedTuple):
    """The notes under one bold line, or under a `### ` heading that has none. `ends[n - 1]` is
    where the first n notes end in `lines`; other text goes with the note below it, or the last
    note above."""

    heading: str
    lines: list[str]
    ends: list[int]

    def first(self, count: int) -> str:
        return "\n".join(self.lines[: self.ends[count - 1]]).strip("\n")


def _areas(notes: str) -> list[_Area]:
    areas: list[_Area] = []
    heading = ""
    lines: list[str] = []
    #: Where each unindented line outside code stands, and whether it opens a note.
    marks: list[tuple[int, bool]] = []

    def close() -> None:
        ends = [after for (_at, note), (after, _) in itertools.pairwise(marks) if note]
        if ends and not marks[-1][1]:
            ends.pop()
        if any(map(str.strip, lines)):
            areas.append(_Area(heading, [*lines], [*ends, len(lines)]))
        lines.clear()
        marks.clear()

    for line, code in _lines(notes):
        if not code and _PART.match(line):
            close()
            heading = line
            continue
        if not code and _AREA.match(line):
            close()
        if not code and line[:1].strip():
            marks.append((len(lines), _NOTE.match(line) is not None))
        lines.append(line)
    close()
    return areas


def _size(notes: str) -> int:
    """What the notes can take of the limit: GitHub may send a line ending as two characters."""
    return len(notes) + notes.count("\n")


def _shown(areas: list[_Area], kept: list[int], page: str) -> str:
    """The first `kept` notes of each area under their headings, and the line that links the rest."""
    blocks: list[str] = []
    heading = ""
    for one, count in zip(areas, kept, strict=True):
        if count and one.heading != heading:
            blocks.append(heading := one.heading)
        if count:
            blocks.append(one.first(count))
    more = sum(len(one.ends) for one in areas) - sum(kept)
    named = page.removeprefix("https://").rstrip("/")
    # The address is the link's own words: a Sift that draws no link still shows it.
    rest = f"The full list at [{named}]({page}) has {more} more change{'s' * (more != 1)}."
    return "\n\n".join([*blocks, rest])


def updates_notes(notes: str) -> str:
    """The notes the Updates screen shows: whole where they fit, else each area's first notes.

    The areas take turns, one whole note each, until the next one doesn't fit, so a long area cannot
    crowd out the ones below it. Known limits stays whole, and the last line says how many notes
    were left out and where they are."""
    limit = notes_limit()
    if _size(notes) <= limit:
        return notes
    page = full_list_page()
    areas = _areas(notes)
    whole = [len(one.ends) for one in areas]

    kept = [
        every if _KNOWN_LIMITS.match(one.heading) else 0
        for one, every in zip(areas, whole, strict=True)
    ]
    if _size(_shown(areas, kept, page)) > limit:
        raise ReleaseFailed(
            f"Known limits alone is over the {limit} characters the Updates screen keeps. Say less "
            "in Known limits."
        )
    growing = [at for at, every in enumerate(whole) if kept[at] < every]
    while growing:
        for at in tuple(growing):
            longer = [n + (one == at) for one, n in enumerate(kept)]
            fits = _size(_shown(areas, longer, page)) <= limit
            if fits:
                kept = longer
            if not fits or kept[at] == whole[at]:
                growing.remove(at)
    return _shown(areas, kept, page)


def full_list_page() -> str:
    """Where every change is listed, read from the one address the Updates screen links there."""
    source = ROOT / "frontend" / "src" / "lib" / "shell" / "updates.svelte.ts"
    found = re.search(
        r"^export const WHATS_NEW_PAGE = '(https://[^']+)';$",
        source.read_text(encoding="utf-8"),
        re.M,
    )
    if found is None:
        raise ReleaseFailed(f"{source} no longer declares WHATS_NEW_PAGE.")
    return found.group(1)


def notes_limit() -> int:
    """The most release-notes text the backend keeps, read from the backend itself."""
    source = ROOT / "src" / "sift" / "slices" / "update_notify" / "service.py"
    found = re.search(r"^MAX_NOTES_CHARS = ([\d_]+)$", source.read_text(encoding="utf-8"), re.M)
    if found is None:
        raise ReleaseFailed(f"{source} no longer declares MAX_NOTES_CHARS.")
    return int(found.group(1))


def notes_for(version: str, sections: list[ChangelogSection], *, dated: bool) -> str:
    """The notes `version` is published with, refusing a section that is missing, undated or empty."""
    section = next((one for one in sections if one.title == version), None)
    if section is None:
        raise ReleaseFailed(
            f"CHANGELOG.md has no section for {version}. Write `## {version} - <YYYY-MM-DD>` with "
            "what it changes for the people who install it."
        )
    if dated and section.date is None:
        raise ReleaseFailed(
            f"CHANGELOG.md's section for {version} has no date. A release is dated the day it is "
            f"published: `## {version} - YYYY-MM-DD`."
        )
    notes = release_notes(section.body)
    if not notes.strip():
        raise ReleaseFailed(f"CHANGELOG.md's section for {version} is empty.")
    return updates_notes(notes)


def changelog_covers(version: str, sections: list[ChangelogSection]) -> bool:
    """Whether `version` has a section of its own, or changes waiting under Unreleased."""
    return any(
        one.title in (version, UNRELEASED) and release_notes(one.body).strip() for one in sections
    )
