# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every History sentence names the one thing it is about and links it, and counts several.

Every act the ledger can hold is said about every kind of thing it can name, with one and with
several, by the feed's builders and the pages'. Nothing here is a list of sentences: the acts are
`ledger.VERBS` and the kinds are `SubjectKind`, so a new one is walked the day it is written.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from typing import cast, get_args

import pytest

from sift.kernel.access import sentences as say
from sift.kernel.access.sentences_failed import FAILED
from sift.kernel.access.sentences_ledger import LINKED_KINDS, Said
from sift.kernel.access.sentences_pieces import Piece, text_of, thing
from sift.kernel.access.sentences_things import KIND_WORDS, ONLY_ONE
from sift.kernel.ledger import VERBS
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.slices.workbench.router import _ADDRESS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

KINDS = sorted(get_args(SubjectKind))

#: The kinds with nowhere to go, and why each has nowhere.
NO_ADDRESS = {
    "shoot": "retired: only old lines name one",
    "box": "a stash-box is a row in Settings with no address of its own",
    "grant": "the whole library, which is every page",
    "run": "a run's report opens from the line itself",
    "swap": "a swap is over when its line is written, and has no page",
    "backup": "a backup is a file on disk",
    "database_file": "a database file is a file on disk",
    "computer": "the computer Sift runs on",
}

#: A kind said before a count: "the group 2 groups of guests".
_KIND_THEN_COUNT = re.compile(
    r"\b(?:the (?:"
    + "|".join(sorted({one for one, _many in KIND_WORDS.values()} | {"group"}, key=len)[::-1])
    + r")|guest) \d"
)
_ONE_OF = {
    kind: re.compile(rf"\b1 {re.escape(one)}\b") for kind, (one, _many) in KIND_WORDS.items()
}
#: The page's own thing left without its kind, as nothing before it in the line names one.
_NAMELESS = re.compile(r"(?i)\b(?:to|from|under|into|on|for|of|named|linked) (?:it|them|theirs)\b")
_COUNT = re.compile(r"\b2 ([\w -]+)")


def named(kind: str, which: str) -> Piece:
    """A thing with a name no sentence has in its own words, linked."""
    return thing(LINKED_KINDS.get(kind, kind), f"{kind}-{which}", f"Q{kind}{which}Z", href="/x")


def faults(said: Said, given: list[tuple[str, Piece]], *, page: bool = False) -> Iterator[str]:
    """What is wrong with one line about these things. A page's line links only the kinds a page
    can be about something with (`LINKED_KINDS`); its counts are the thread's own to open."""
    words = text_of(said.pieces)
    if "{" in words or "}" in words:
        yield "a slot was left in"
    if _KIND_THEN_COUNT.search(words):
        yield "a kind is said before a count"
    if page and _NAMELESS.search(words):
        yield "the page's own thing is said as a pronoun"
    of_kind = {kind: [one for each, one in given if each == kind] for kind, _one in given}
    for kind, things in of_kind.items():
        if len(things) == 1 and kind in _ONE_OF and _ONE_OF[kind].search(words):
            yield f"the one {kind} is counted, not named"
        if page and kind not in LINKED_KINDS:
            continue
        if any(one.kind is None and things[0].text in one.text for one in said.pieces):
            yield f"the {kind} is named and not linked"
    if not page and (counted := _COUNT.search(words)):
        listed = {one.text for group in said.groups for one in group.things}
        for kind, things in of_kind.items():
            many = KIND_WORDS.get(kind, ("", ""))[1]
            if len(things) < 2 or not many or not counted[1].startswith(many):
                continue
            if any(one.text not in listed and one.text not in words for one in things):
                yield f"a count of {many} opens to nothing"


def _report(found: dict[str, str]) -> str:
    return "\n".join(f"{line}: {why}" for line, why in itertools.islice(found.items(), 25))


def test_the_feed_names_one_and_counts_several() -> None:
    found: dict[str, str] = {}
    walked = 0
    for verb, kind, object_kind in itertools.product(sorted(VERBS), KINDS, [None, *KINDS]):
        subjects = [(kind, named(kind, which)) for which in "ab"]
        objects = [] if object_kind is None else [named(object_kind, which) for which in "op"]
        about = [(object_kind, one) for one in objects[:1]] if object_kind else []
        lines = {
            "one": (
                say.feed_line(
                    verb,
                    by="You",
                    subjects=subjects[:1],
                    object_kind=object_kind,
                    object_piece=objects[0] if objects else None,
                ),
                [*subjects[:1], *about],
            ),
            "one, folded": (
                say.feed_folded(
                    verb,
                    by="You",
                    acts=2,
                    subjects=subjects[:1],
                    subject_counts={kind: 1},
                    object_kind=object_kind,
                    objects=objects[:1],
                ),
                [*subjects[:1], *about],
            ),
            "several": (
                say.feed_folded(
                    verb,
                    by="You",
                    acts=2,
                    subjects=subjects,
                    subject_counts={kind: 2},
                    object_kind=object_kind,
                    objects=objects[:1],
                ),
                # Of two things of one kind, only the subjects are the count's.
                [*subjects, *(one for one in about if one[0] != kind)],
            ),
            "several of both": (
                say.feed_folded(
                    verb,
                    by="You",
                    acts=4,
                    subjects=subjects,
                    subject_counts={kind: 2},
                    object_kind=object_kind,
                    objects=objects,
                    objects_total=len(objects),
                ),
                [*subjects, *((object_kind, one) for one in objects if object_kind != kind)],
            ),
        }
        for how, (line, given) in lines.items():
            walked += 1
            for why in faults(line, given):
                found.setdefault(f"{verb} {kind} {object_kind} ({how}) {text_of(line.pieces)}", why)
    assert walked == len(VERBS) * len(KINDS) * (len(KINDS) + 1) * 4
    assert not found, f"{len(found)} lines\n{_report(found)}"


@pytest.mark.parametrize("page", sorted(say.THIS))
def test_a_page_names_the_other_thing_and_never_counts_it(page: str) -> None:
    """Both ways round: the page's own thing as what the act was about, and as what it was done
    with."""
    here = {"asset": say.VANTAGE_FILE, "person": say.VANTAGE_PERSON}.get(page, say.VANTAGE_ENTITY)
    found: dict[str, str] = {}
    for verb, kind, from_object in itertools.product(sorted(VERBS), KINDS, (False, True)):
        other = named(kind, "o")
        about = Subject(cast("SubjectKind", kind), other.id or "", other.text)
        line = say.event_said(
            verb,
            by="You",
            here=here,
            about_kind=None if page == "asset" else page,
            object_kind=page if from_object else kind,
            object_id="p-1" if from_object else other.id,
            object_name="the page" if from_object else other.text,
            subjects=[about] if from_object else [Subject("asset", "a-1", "the file.mp4")],
            from_object=from_object,
        )
        for why in faults(line, [(kind, other)], page=True):
            found.setdefault(f"{verb} {kind} {from_object} {text_of(line.pieces)}", why)
    assert not found, f"{len(found)} lines\n{_report(found)}"


def test_every_kind_has_an_address_or_a_reason_it_has_none() -> None:
    elsewhere = {"username", "saved_filter", "setting", "recap", "folder"}
    addressed = set(_ADDRESS) | elsewhere
    assert not addressed & set(NO_ADDRESS)
    assert sorted(set(KINDS) - addressed - set(NO_ADDRESS)) == []


def test_every_kind_with_a_page_is_linked_by_the_pages_too() -> None:
    assert sorted(set(_ADDRESS) - set(LINKED_KINDS)) == []


@pytest.mark.parametrize(
    "failed", [None, say.Failures(6, (say.Failure("It couldn't be read.", times=6),))]
)
@pytest.mark.parametrize("ended", [{}, {"stopped": True}, {"outcome": "canceled"}])
def test_a_count_of_failures_always_opens_to_something(
    failed: say.Failures | None, ended: dict[str, object]
) -> None:
    line = say.feed_line(
        "ran",
        by="Sift",
        subjects=[("run", Piece("Generate"))],
        payload={"seconds": 120, "files": 8, "jobs_failed": 6, **ended},
        ran=say.RunFiles(failed),
    )
    assert "6 failed" in text_of(line.pieces)
    assert line.groups and all(one.kind == FAILED and one.words for one in line.groups)


@pytest.mark.parametrize("new", [{}, {"new": 0}, {"new": 1}])
@pytest.mark.parametrize("ended", [{}, {"stopped": True}])
def test_a_run_over_one_file_names_it_and_counts_nothing(
    new: dict[str, object], ended: dict[str, object]
) -> None:
    file = named("asset", "a")
    failed = say.Failures(1, (say.Failure("It couldn't be read.", files=(file,), of_files=1),))
    for one in (None, failed):
        line = say.feed_line(
            "ran",
            by="You",
            subjects=[("run", Piece("Scan"))],
            payload={"seconds": 20, "files": 1, **new, **ended},
            ran=say.RunFiles(one, file),
        )
        assert list(faults(line, [("asset", file)])) == []
        assert [piece for piece in line.pieces if piece.id] == [file]
        assert not re.search(r"\b1 (?:file|new|failed)\b", text_of(line.pieces))


def test_a_rename_of_files_names_one_and_opens_several_to_both_names() -> None:
    files = [("asset", named("asset", which)) for which in "ab"]
    was = {piece.id: f"old-{piece.id}" for _kind, piece in files}
    one = say.feed_line("renamed", by="You", subjects=files[:1], payload={"was": was})
    assert list(faults(one, files[:1])) == []
    assert f"old-{files[0][1].id} to {files[0][1].text}" in text_of(one.pieces)
    several = say.feed_line("renamed", by="You", subjects=files, payload={"was": was})
    assert "2 files" in text_of(several.pieces)
    (group,) = several.groups
    assert [thing.text for thing in group.things] == [
        f"old-{piece.id} to {piece.text}" for _kind, piece in files
    ]


def test_the_kinds_with_no_count_are_the_only_ones_with_no_words() -> None:
    assert set(KINDS) - set(KIND_WORDS) == set(ONLY_ONE)
