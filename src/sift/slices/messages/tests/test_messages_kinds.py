# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every kind of message has its sentence, and a test that reads it."""

from __future__ import annotations

from pathlib import Path

from sift.kernel.messages import SIGN_IN, WHOLE_LIBRARY, Kind, Stored, Thing
from sift.slices.messages.sentences import SENTENCES, sentence_of

HERE = Path(__file__).parent

#: The sentence a sign-in from outside is told in, where its device is not known.
OUTSIDE = "You signed in from outside your network. If that wasn't you, change your password."


def _said(kind: Kind, about: Thing | None, name: str | None) -> str:
    one = Stored(id="m", kind=kind.value, about=about, at=0, read_at=None)
    return "".join(piece.text for piece in sentence_of(one, name))


def test_every_kind_has_a_sentence_and_a_test_that_reads_it() -> None:
    # The other files: this one names every kind in its sentences' table below.
    others = [path for path in HERE.glob("test_*.py") if path.name != Path(__file__).name]
    tests = "".join(path.read_text("utf-8") for path in others)
    for kind in Kind:
        assert kind in SENTENCES, f"{kind.value} has no sentence"
        assert f"Kind.{kind.name}" in tests, f"{kind.value} is written by no test"


def test_each_kinds_sentence() -> None:
    assert _said(Kind.SHARED, Thing("tag", "t"), "evening swim") == (
        "You were given access to evening swim"
    )
    assert _said(Kind.SHARED, Thing("folder", "f"), None) == "You were given access to a folder"
    assert _said(Kind.SHARED, Thing("library", WHOLE_LIBRARY), None) == (
        "You were given access to the whole library"
    )
    assert _said(Kind.SHARED, Thing("library", "r"), None) == (
        "You were given access to a library folder"
    )
    assert _said(Kind.INVITE_USED, Thing("login", "u"), "oren") == (
        "oren used an invite link and signed in"
    )
    assert _said(Kind.INVITE_USED, Thing("login", "u"), None) == (
        "A guest used an invite link and signed in"
    )
    assert _said(Kind.OUTSIDE_SIGN_IN, None, None) == OUTSIDE
    assert _said(Kind.OUTSIDE_SIGN_IN, Thing(SIGN_IN, "e"), "Chrome on Android") == (
        "You signed in from outside your network, from Chrome on Android."
        " If that wasn't you, change your password."
    )
    assert _said(Kind.SHARED, None, None) == "You were given access to something"


def test_a_phrase_that_leads_somewhere_keeps_its_way_there() -> None:
    def ways(kind: Kind, about: Thing | None, name: str | None) -> list[tuple[str, str]]:
        one = Stored(id="m", kind=kind.value, about=about, at=0, read_at=None)
        return [(piece.text, piece.href) for piece in sentence_of(one, name) if piece.href]

    assert ways(Kind.OUTSIDE_SIGN_IN, None, None) == [
        ("You signed in", "/settings/profile"),
        ("change your password", "/settings/profile#profile.password"),
    ]
    assert ways(Kind.INVITE_USED, Thing("login", "u"), "oren") == [("oren", "/settings/users")]
    assert ways(Kind.SHARED, Thing("library", WHOLE_LIBRARY), None) == [
        ("the whole library", "/browse")
    ]


def test_a_kind_this_build_does_not_know_is_said_plainly() -> None:
    one = Stored(id="m", kind="from_a_later_build", about=None, at=0, read_at=None)
    assert (
        "".join(piece.text for piece in sentence_of(one, None))
        == "This version of Sift can't show what happened here"
    )
