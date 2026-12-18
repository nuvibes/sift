# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copy gate (`scripts/check_copy.py`), held to the faults it exists to catch.

Each part in front of a case whose answer is known: the changelog stops at the first published
section, a line written for Vale maps back to its source, a rise fails and a fall is noticed, an
unplaced server sentence is listed and a log line is not, and every copy rule catches its example
and passes its passing sentence, in Python here and in Vale when Vale is installed.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import check_copy  # noqa: E402
import check_docs  # noqa: E402
import copy_extract  # noqa: E402

from tests.gates import server_copy, vocabulary  # noqa: E402

pytestmark = [pytest.mark.gate, pytest.mark.unit]

CHANGELOG = """# Changelog

Intro.

## Unreleased

- **New.** One.

## 0.2.5 - 2027-01-01

- **Also read.** Two.

## 0.2.4 - 2026-10-10

- **Published.** Various improvements.
"""


def test_the_changelog_is_read_from_unreleased_to_the_last_published_release() -> None:
    offset, lines = copy_extract.changelog_slice(CHANGELOG)
    assert offset == 4 and lines[0] == "## Unreleased"
    assert "- **Also read.** Two." in lines
    assert not any("Published" in line for line in lines)
    assert copy_extract.changelog_slice("# Changelog\n") == (0, [])


def test_a_line_written_for_vale_maps_back_to_its_source() -> None:
    pieces = [
        copy_extract.Piece(
            "frontend/src/lib/a.svelte", 12, "First  string,\n split.", "client-rest"
        ),
        copy_extract.Piece("frontend/src/lib/a.svelte", 30, "   ", "client-rest"),
        copy_extract.Piece("frontend/src/lib/a.svelte", 40, "Second.", "client-rest"),
    ]
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "a.copy.txt"
        written = copy_extract._write_pieces(path, pieces)
        lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "First string, split." and lines[2] == "Second."
    first, second = written.at(1), written.at(3)
    assert first is not None and second is not None
    assert (first.line, second.line) == (12, 40)
    assert written.at(2) is None
    whole = copy_extract.Written(source="CHANGELOG.md", offset=4, lines=["## Unreleased", "x"])
    found = whole.at(2)
    assert found is not None and (found.path, found.line, found.text) == ("CHANGELOG.md", 6, "x")


def _finding(path: str, level: str, rule: str = "Sift.Fluff") -> check_copy.Finding:
    return check_copy.Finding(path, 1, rule, level, "text", "server")


def test_any_error_or_warning_fails_and_a_suggestion_never_does() -> None:
    """Held at zero: one warning anywhere fails, listed by its file. A suggestion, and a settings
    row's shape (counted by the settings gates), never fail this one."""
    quiet = [_finding("a.py", "suggestion"), _finding("a.py", "error", "row.help_words")]
    assert check_copy.gate(quiet, []) == []
    complaints = check_copy.gate([*quiet, _finding("b.py", "warning")], [])
    assert complaints[0].startswith("copy: 1 errors and warnings")
    assert complaints[1].strip().startswith("b.py:1 | Sift.Fluff | warning")
    assert check_copy.gate([_finding("c.py", "error")], [])
    assert check_copy.gate([], ["docs missed 'x'"]) == [
        "the copy rules read differently in Vale: docs missed 'x'"
    ]


def test_an_unplaced_server_sentence_is_listed_and_a_log_line_is_not() -> None:
    source = '''
def f(log, x):
    """Docstring with plenty of words in it."""
    log.warning("This goes to the log only, never a screen.")
    if x:
        raise ValueError("The value you gave is not one Sift knows.")
    return Field(description="The field is described for the API reader.", label="A label here")
'''
    found = copy_extract.unknown_in(source, "src/sift/x.py")
    assert len(found) == 1 and "| unknown | ValueError |" in found[0] and ":6 |" in found[0]


def test_the_server_reader_reads_a_sentence_wherever_it_sits() -> None:
    """A returned sentence and a refusal of Sift's own are copy; a field's docstring, an API
    description, a sweep's name, SQL and a builtin exception's message are not."""
    source = '''
class Row:
    size: int
    """How big the row is, in bytes: the one number kept."""


def said(x):
    if x:
        raise _refused("That folder isn't one Sift watches.")
    count(what="every folder")
    query = "SELECT a AS name FROM files WHERE the rows are kept"
    Field(description="What the API says about this field and its use.")
    warnings.append("The GPU runtime isn't installed yet on this device.")
    return "Sift couldn't read that file just now."
'''
    read = {one.text for one in server_copy.copy_in(source, "src/sift/x.py")}
    assert read == {
        "That folder isn't one Sift watches.",
        "The GPU runtime isn't installed yet on this device.",
        "Sift couldn't read that file just now.",
    }


def test_a_registered_setting_is_its_own_area() -> None:
    spans = copy_extract._registrations(
        'register_setting(\n    key="a",\n    label="Hide my files",\n)\nother(label="x")\n'
    )
    assert spans == [(1, 4)]


def test_vale_reads_every_copy_rule_over_the_code_s_copy() -> None:
    config = copy_extract.vale_config(Path("styles"))
    for meta in vocabulary.copy_rules().values():
        assert f"Sift.{meta['vale']} = YES" in config
    assert "[*CHANGELOG.unreleased" + ".md]\nBasedOnStyles = SiftChangelog" in config


def test_every_copy_rule_catches_its_example_and_passes_its_passing_sentence() -> None:
    proof = copy_extract.proof_lines()
    assert len(proof) == 2 * sum(len(vocabulary.load()[name]) for name in vocabulary.copy_rules())
    for where, pattern, passes in vocabulary.every_pass():
        assert not pattern.search(passes), where
    examples = {where for where, _, _ in vocabulary.every_example()}
    assert {where for where, _, _ in vocabulary.every_pass()} <= examples


@pytest.mark.skipif(check_docs.vale_binary() is None, reason="Vale is not installed here")
def test_vale_reads_each_rule_as_python_does() -> None:
    """The proof `check_copy.py` runs every time, and a planted miss it must report."""
    with tempfile.TemporaryDirectory() as scratch:
        _, misses = check_copy.written_out(Path(scratch), set())
    assert misses == []
    written = copy_extract.Written()
    written.pieces[1] = copy_extract.Piece("proof", 0, "Rest assured.", "Sift.Fluff", "caught")
    written.pieces[3] = copy_extract.Piece("proof", 0, "Nothing.", "Sift.Fluff", "passes")
    assert copy_extract.proof_misses(written, [(3, "Sift.Fluff")]) == [
        "Sift.Fluff missed 'Rest assured.'",
        "Sift.Fluff caught 'Nothing.'",
    ]


#: The narrowed docs rules, each with a sentence it must still catch and one it must now pass.
NARROWED: tuple[tuple[str, str, str], ...] = (
    (
        "Sift.ColonAsides",
        "- Send it privately: the link works once.",
        "- **What gets downloaded**: the video quality.",
    ),
    ("Sift.Controls", "Leave it checked to keep the copy.", "Sift checked the folder again."),
    ("Sift.Passive", "The file is moved to the trash.", "Sift is licensed under the AGPL."),
    ("Sift.Passive", "The file is moved to the trash.", "Nothing is sent to anyone."),
    ("Sift.Passive", "The file is moved to the trash.", "Your key is stored nowhere else."),
    ("Sift.SecondPerson", "Open Sift on this computer.", "Open Sift on this device."),
)


@pytest.mark.skipif(check_docs.vale_binary() is None, reason="Vale is not installed here")
@pytest.mark.parametrize(("check", "caught", "passes"), NARROWED)
def test_a_narrowed_docs_rule_still_catches_its_fault(check: str, caught: str, passes: str) -> None:
    with tempfile.TemporaryDirectory() as scratch:
        page = Path(scratch) / ("page" + ".md")
        page.write_text(f"{caught}\n\n{passes}\n", encoding="utf-8")
        alerts = check_copy.run_vale(check_copy.SITE / ".vale.ini", [str(page)], check_copy.SITE)
    lines = {
        int(str(hit["Line"])) for hits in alerts.values() for hit in hits if hit["Check"] == check
    }
    assert lines == {1}
