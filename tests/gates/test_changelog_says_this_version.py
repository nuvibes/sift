# SPDX-License-Identifier: AGPL-3.0-or-later
"""The changelog says what this version carries, in a shape the release script can publish.

A version's section of CHANGELOG.md is its release notes, on the release page and on the Updates
screen: whole, or its first notes and a link to the rest where it is long. So the version `pyproject.toml` declares needs a section of its own, or changes waiting
under Unreleased for the release that will carry them. The reading is `scripts/release.py`'s own,
so this gate and the script that publishes cannot disagree about what the file says.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "sift_release_changelog_gate", REPO / "scripts" / "release.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release = _load()


def _declared_version() -> str:
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    return str(pyproject["project"]["version"])


def _sections() -> list[Any]:
    return list(release.read_changelog((REPO / "CHANGELOG.md").read_text(encoding="utf-8")))


def test_the_changelog_is_in_shape() -> None:
    """Unreleased first, then versions newest first, each once, each heading readable."""
    sections = _sections()
    assert any(one.title != release.UNRELEASED for one in sections), "CHANGELOG.md has no version"


def test_this_version_is_described() -> None:
    version = _declared_version()
    assert release.changelog_covers(version, _sections()), (
        f"pyproject.toml declares {version} and CHANGELOG.md says nothing about it: write a "
        f"`## {version}` section, or list the changes under `## {release.UNRELEASED}`"
    )


def test_every_section_reads_the_same_on_the_updates_screen() -> None:
    """Each section is publishable as it stands: nothing the Updates screen would draw otherwise."""
    for section in _sections():
        release.release_notes(section.body)


_REST = re.compile(
    r"The full list at \[(?P<words>[^\]]+)\]\((?P<page>\S+)\) has (?P<more>\d+) more changes?\."
)


def _notes_by_area(text: str) -> dict[tuple[str, str], list[str]]:
    """The notes under each `### ` heading and bold line, in order, each as it is written."""
    areas: dict[tuple[str, str], list[str]] = {}
    heading = area = ""
    for chunk in re.split(r"^(?=### |\*\*[^*\n]+\*\*$)", text, flags=re.M):
        first = chunk.partition("\n")[0]
        heading, area = (first, "") if first.startswith("### ") else (heading, first)
        if notes := re.findall(r"^- .*(?:\n  .*)*", chunk, re.M):
            areas[heading, area] = notes
        else:
            assert not area, f"{area} is left with nothing under it"
    return areas


def _size(notes: str) -> int:
    """The notes with every line ending as two characters, the most GitHub can send."""
    return len(notes.replace("\n", "\r\n"))


def _assert_shortened_by_the_rule(full: str, shown: str) -> None:
    """What the Updates screen gets: under its limit, whole notes only, and the rest linked."""
    assert _size(shown) <= release.notes_limit()
    if _size(full) <= release.notes_limit():
        assert shown == full
        return
    body, _, last = shown.rpartition("\n\n")
    rest = _REST.fullmatch(last)
    assert rest is not None, f"the notes end with {last!r}, not with the link to the full list"
    assert rest["page"] == release.full_list_page()
    before, after = _notes_by_area(full), _notes_by_area(body)
    assert list(after) == list(before), "an area or a heading is missing or moved"
    headings = [line for line in full.splitlines() if line.startswith("### ")]
    assert [line for line in body.splitlines() if line.startswith("### ")] == headings
    for area, notes in after.items():
        assert notes == before[area][: len(notes)], f"{area}: not its first notes"
        if len(notes) < len(before[area]):
            # Two characters more: the count in the last line can lose a digit and its plural.
            following = _size("\n" + before[area][len(notes)])
            assert _size(shown) + following + 2 > release.notes_limit(), f"{area}: one more fits"
    limits = "### Known limits"
    if limits in full:
        assert body[body.index(limits) :] == full[full.index(limits) :]
    left = sum(map(len, before.values())) - sum(map(len, after.values()))
    assert left == int(rest["more"]) > 0


def test_every_section_reaches_the_updates_screen_in_whole_notes() -> None:
    for section in _sections():
        full = release.release_notes(section.body)
        _assert_shortened_by_the_rule(full, release.updates_notes(full))


def test_the_full_list_is_the_docs_page_the_changelog_is_published_on() -> None:
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert release.full_list_page() == project["urls"]["Documentation"] + "whats-new/"
    page = (REPO / "docs-site/src/content/docs/whats-new.md").read_text(encoding="utf-8")
    assert "\n## " in page


# --- the rules above, each shown able to fail ----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("## 0.1.2\n\n- a\n\n## 0.1.10\n\n- b\n", "below"),
        ("## 0.1.2\n\n- a\n\n## 0.1.2\n\n- b\n", "below"),
        ("## 0.1.2\n\n- a\n\n## Unreleased\n\n- b\n", "goes first"),
        ("## Next\n\n- a\n", "headed 'Next'"),
        ("## 0.1.2 - 2026-13-40\n\n- a\n", "not a date"),
        ("## 0.1.2" + " -- " + "2026-01-02\n\n- a\n", "headed"),
    ],
)
def test_a_changelog_out_of_shape_is_refused(text: str, said: str) -> None:
    with pytest.raises(release.ReleaseFailed, match=said):
        release.read_changelog(text)


def test_a_heading_inside_code_is_not_a_section() -> None:
    sections = release.read_changelog("## 0.1.2\n\n```\n## not a section\n```\n")
    assert [one.title for one in sections] == ["0.1.2"]


@pytest.mark.parametrize(
    "line",
    [
        "- the <b>new</b> screen",
        "| Site | Username |",
        "> a quote",
    ],
)
def test_notes_the_updates_screen_would_draw_differently_are_refused(line: str) -> None:
    with pytest.raises(release.ReleaseFailed, match="Updates screen"):
        release.release_notes(f"### What changed for you\n\n{line}\n")


def test_notes_keep_what_the_screen_draws_and_drop_what_no_page_shows() -> None:
    body = (
        "\n### Fixed\n\n- **Theater** keeps `<root>` as it is\n<!-- a note to editors -->\n\n\n\n"
        "```\n<kept in code>\n```\n[0.1.2]: https://example.com/compare\n"
    )
    assert release.release_notes(body) == (
        "### Fixed\n\n- **Theater** keeps `<root>` as it is\n\n```\n<kept in code>\n```"
    )


def _long(notes: dict[str, int], limits: int = 2) -> str:
    """Notes past the limit: parts by heading, each with this many notes under two areas."""
    parts = []
    for heading, count in notes.items():
        lines = [
            f"- `{at:09x}` **{heading} {at}.** {'word ' * 40}\n  carried on." for at in range(count)
        ]
        half = count // 2
        parts.append(f"### {heading}\n\n**One**\n\n" + "\n".join(lines[:half] or lines))
        if half:
            parts[-1] += "\n\n**Two**\n\n" + "\n".join(lines[half:])
    kept = "\n".join(f"- limit {at}" for at in range(limits))
    return "\n\n".join([*parts, f"### Known limits\n\nSlow:\n\n{kept}\n\nAlso:\n\n- the last"])


def test_long_notes_are_shortened_a_note_at_a_time_from_every_area() -> None:
    full = release.release_notes(
        _long({"Changes": 200, "Additions": 10, "Fixes": 100, "Removals": 1})
    )
    shown = release.updates_notes(full)

    _assert_shortened_by_the_rule(full, shown)
    kept = {area: len(notes) for area, notes in _notes_by_area(shown).items()}
    assert kept["### Removals", "**One**"] == 1 and kept["### Known limits", ""] == 3
    # A long area takes no turn from the ones below it.
    assert kept["### Additions", "**One**"] == kept["### Additions", "**Two**"] == 5
    long = [n for (heading, _), n in kept.items() if heading in ("### Changes", "### Fixes")]
    assert len(long) == 4 and max(long) - min(long) <= 1


def test_no_area_gets_a_second_note_before_every_area_has_its_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    full = release.release_notes(_long({"Changes": 6, "Additions": 6, "Fixes": 6}))
    note = _size(_notes_by_area(full)["### Fixes", "**One**"][0] + "\n")
    # Room for all but eleven of the eighteen: a first note for each of six areas, and one more.
    room = _size(full) - 11 * note + 110
    monkeypatch.setattr(sys.modules["release_changelog"], "notes_limit", lambda: room)

    shown = release.updates_notes(full)

    assert _size(shown) <= room
    assert [len(notes) for notes in _notes_by_area(shown).values()] == [2, 1, 1, 1, 1, 1, 3]


def test_notes_at_the_limit_are_whole_and_one_character_more_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    full = release.release_notes(_long({"Changes": 9, "Fixes": 9}))
    monkeypatch.setattr(sys.modules["release_changelog"], "notes_limit", lambda: _size(full))
    assert release.updates_notes(full) == full
    monkeypatch.setattr(sys.modules["release_changelog"], "notes_limit", lambda: _size(full) - 1)
    shown = release.updates_notes(full)
    assert len(shown) < len(full) and shown.endswith("has 1 more change.")


def test_known_limits_past_the_screen_are_refused_rather_than_cut() -> None:
    with pytest.raises(release.ReleaseFailed, match="Say less in Known limits"):
        release.updates_notes(_long({"Changes": 5}, limits=3000))


def test_a_long_section_is_published_shortened() -> None:
    body = _long({"Changes": 200})
    sections = release.read_changelog(f"## 0.1.2 - 2026-01-02\n\n{body}\n")
    notes = release.notes_for("0.1.2", sections, dated=True)
    _assert_shortened_by_the_rule(release.release_notes(body), notes)
    assert _REST.search(notes)


def test_this_version_is_not_covered_by_an_empty_section_or_an_empty_unreleased() -> None:
    sections = release.read_changelog("## Unreleased\n\n## 0.1.3\n\n## 0.1.2 - 2026-01-02\n\n- a\n")
    assert not release.changelog_covers("0.1.3", sections)
    assert release.changelog_covers("0.1.2", sections)
    waiting = release.read_changelog("## Unreleased\n\n- a\n\n## 0.1.2 - 2026-01-02\n\n- b\n")
    assert release.changelog_covers("0.1.3", waiting)


def test_a_signed_release_needs_a_dated_section_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unreleased describes an unsigned build for this device; a release that can be published
    needs its own section, dated the day it goes out."""
    monkeypatch.setattr(release, "VERSION", "0.1.3")
    changelog = tmp_path / "CHANGELOG.md"

    changelog.write_text("## Unreleased\n\n- a\n\n## 0.1.2 - 2026-01-02\n\n- b\n", encoding="utf-8")
    assert release.check_the_changelog(signed=False, path=changelog) == ""
    with pytest.raises(release.ReleaseFailed, match=r"no section for 0\.1\.3"):
        release.check_the_changelog(signed=True, path=changelog)

    changelog.write_text("## 0.1.3\n\n- a\n", encoding="utf-8")
    with pytest.raises(release.ReleaseFailed, match="has no date"):
        release.check_the_changelog(signed=True, path=changelog)

    changelog.write_text("## 0.1.3 - 2026-01-03\n\n- a\n", encoding="utf-8")
    assert release.check_the_changelog(signed=True, path=changelog) == "- a"

    changelog.write_text("## Unreleased\n\n## 0.1.2 - 2026-01-02\n\n- b\n", encoding="utf-8")
    with pytest.raises(release.ReleaseFailed, match=r"says nothing about 0\.1\.3"):
        release.check_the_changelog(signed=False, path=changelog)


def test_the_release_script_reads_the_changelog_before_it_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if sys.platform != "win32":
        pytest.skip("the release script refuses to build anywhere but Windows")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## Unreleased\n\n## 0.0.1 - 2026-01-02\n\n- a\n", encoding="utf-8")
    built: list[bool] = []
    monkeypatch.setattr(release, "CHANGELOG", changelog)
    monkeypatch.setattr(release, "build", lambda **_kwargs: built.append(True))

    assert release.main(["--no-sign"]) == 1
    assert built == []
