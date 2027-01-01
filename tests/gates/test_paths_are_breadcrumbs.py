# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.gates import client_source, vocabulary

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]

DOCUMENTS = ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "ARCHITECTURE.md")

SCREENS = (
    "Settings",
    "Organize",
    "Browse",
    "People",
    "Sites",
    "Collections",
    "Photo Sets",
    "Tags",
    "Loops",
    "Theater",
    "Downloads",
    "Swaps",
    "Activity",
    "Insights",
    "Favorites",
    "Hidden",
)

_BREADCRUMB = re.compile(r"\b(?:" + "|".join(SCREENS) + r") > \S")

_TICKED = re.compile(r"`[^`]*`")


def documents() -> list[Path]:
    found = [REPO / name for name in DOCUMENTS if (REPO / name).is_file()]
    return found + sorted((REPO / "docs").rglob("*.md"))


def offences_in(text: str) -> list[tuple[int, str, str]]:
    found: list[tuple[int, str, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for match, instead in vocabulary.offences("paths", line):
            found.append((number, match, instead))
        for crumb in _BREADCRUMB.finditer(_TICKED.sub("", line)):
            found.append((number, crumb.group(0), "the breadcrumb in code ticks"))
    return found


_NOT_TEXT = re.compile(r"<(script|style)\b[^>]*>[\s\S]*?</\1>|<!--[\s\S]*?-->")
_BLOCK_TAG = re.compile(
    r"</?(?:p|div|li|ul|ol|h[1-6]|br|section|header|footer|table|tr|td|th|dd|dt|dl)\b[^>]*>",
    re.IGNORECASE,
)
_INLINE = re.compile(r"<[^>]*>|\{[#:/@][^}]*\}")


def sentences_in_markup(source: str) -> list[str]:
    text = _BLOCK_TAG.sub("\0", _NOT_TEXT.sub("", source))
    runs = (" ".join(_INLINE.sub("", run).split()) for run in text.split("\0"))
    return [run for run in runs if run]


def markup_offences(source: str) -> list[tuple[str, str]]:
    joined = "\n".join(sentences_in_markup(source))
    return [(found, instead) for found, instead in vocabulary.offences("paths", joined)]


def test_the_client_names_every_place_by_its_breadcrumb_across_its_tags() -> None:
    client = REPO / "frontend" / "src"
    read = [
        path for path in client_source(client, ".svelte") if "routes/design/" not in path.as_posix()
    ]
    assert len(read) > 300, f"read only {len(read)} components, which cannot be right"
    wrong = [
        f"    {path.relative_to(REPO).as_posix()}: {found!r} -> {instead}"
        for path in read
        for found, instead in markup_offences(path.read_text(encoding="utf-8"))
    ]
    assert not wrong, (
        f"\n{len(wrong)} places on screen named another way than their breadcrumb, read across"
        " the tags inside the sentence, for example Settings > Faces:\n\n" + "\n".join(wrong) + "\n"
    )


def test_a_place_split_by_a_link_tag_is_found() -> None:
    shipped = (
        "<p>turn on Recognize faces in your library, in Settings under\n"
        '<SettingLink section="faces" setting={FACES_KEY}>Faces</SettingLink>.</p>'
    )
    assert markup_offences(shipped)
    assert not markup_offences(
        '<p>turn it on in <SettingLink section="faces">Settings > Faces</SettingLink>.</p>'
    )


def test_the_documents_name_every_place_by_its_breadcrumb() -> None:
    wrong = [
        f"    {path.relative_to(REPO).as_posix()}:{line}  {found!r} -> {instead}"
        for path in documents()
        for line, found, instead in offences_in(path.read_text(encoding="utf-8"))
    ]
    assert not wrong, (
        f"\n{len(wrong)} places named another way than their breadcrumb in code ticks, for example"
        " `Settings > Tasks and Activity > Import tasks`:\n\n" + "\n".join(wrong) + "\n"
    )


def test_the_documents_are_read() -> None:
    names = {path.name for path in documents()}
    assert {"README.md", "CHANGELOG.md"} <= names


@pytest.mark.parametrize(
    "line",
    [
        "Open **Settings -> Folders** and add a folder.",
        "Open Settings > Folders and add a folder.",
        "- **Settings > Privacy** can hide your profile folder.",
        "It is in Settings, under Tasks.",
        "Turn it on under Playback's Repeat row.",
        "Add the folder under Folders in Settings first.",
    ],
)
def test_a_place_named_another_way_is_found(line: str) -> None:
    assert offences_in(line), line


@pytest.mark.parametrize(
    "line",
    [
        "Open `Settings > Folders` and add a folder.",
        "- `Settings > Privacy` can hide your profile folder.",
        "Faces to confirm are in `Organize > Faces > Needs your input`.",
        "Sift reads the folders you add, and nothing else.",
        "A score > 0.5 is kept.",
    ],
)
def test_a_breadcrumb_in_ticks_and_ordinary_prose_pass(line: str) -> None:
    assert not offences_in(line), line
