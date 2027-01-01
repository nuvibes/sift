# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import datetime
import itertools
import re
from collections.abc import Iterator
from typing import NamedTuple

from release_common import ROOT, ReleaseFailed, _version_key

UNRELEASED = "Unreleased"


_SECTION = re.compile(r"^##(?!#)\s*(?P<title>.*?)\s*$")


_VERSION_TITLE = re.compile(
    r"^(?P<version>\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)(?:\s+-\s+(?P<date>\d{4}-\d{2}-\d{2}))?$"
)


_FENCE = re.compile(r"^\s{0,3}(```|~~~)")


_PART = re.compile(r"^###(?!#)")


_AREA = re.compile(r"^\*\*[^*]+\*\*\s*$")


_NOTE = re.compile(r"^[-*+]\s")


_KNOWN_LIMITS = re.compile(r"^###\s+Known limits\s*$")


_LINK_DEFINITION = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*\S")


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


_CODE_SPAN = re.compile(r"(`+).+?\1")


_UNDRAWN = (
    (re.compile(r"<[A-Za-z/!?][^>\n]*>"), "an HTML tag, which the Updates screen shows as text"),
    (re.compile(r"^\s{0,3}\|"), "a table, which the Updates screen shows as rows of pipes"),
    (re.compile(r"^\s{0,3}>"), "a quote, which the Updates screen shows with its marker"),
)


class ChangelogSection(NamedTuple):
    title: str
    date: str | None
    body: str


def _lines(text: str) -> Iterator[tuple[str, bool]]:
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
    heading: str
    lines: list[str]
    ends: list[int]

    def first(self, count: int) -> str:
        return "\n".join(self.lines[: self.ends[count - 1]]).strip("\n")


def _areas(notes: str) -> list[_Area]:
    areas: list[_Area] = []
    heading = ""
    lines: list[str] = []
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
    return len(notes) + notes.count("\n")


def _shown(areas: list[_Area], kept: list[int], page: str) -> str:
    blocks: list[str] = []
    heading = ""
    for one, count in zip(areas, kept, strict=True):
        if count and one.heading != heading:
            blocks.append(heading := one.heading)
        if count:
            blocks.append(one.first(count))
    more = sum(len(one.ends) for one in areas) - sum(kept)
    named = page.removeprefix("https://").rstrip("/")
    rest = f"The full list at [{named}]({page}) has {more} more change{'s' * (more != 1)}."
    return "\n\n".join([*blocks, rest])


def updates_notes(notes: str) -> str:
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
    source = ROOT / "src" / "sift" / "slices" / "update_notify" / "service.py"
    found = re.search(r"^MAX_NOTES_CHARS = ([\d_]+)$", source.read_text(encoding="utf-8"), re.M)
    if found is None:
        raise ReleaseFailed(f"{source} no longer declares MAX_NOTES_CHARS.")
    return int(found.group(1))


def notes_for(version: str, sections: list[ChangelogSection], *, dated: bool) -> str:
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
    return any(
        one.title in (version, UNRELEASED) and release_notes(one.body).strip() for one in sections
    )
