# SPDX-License-Identifier: AGPL-3.0-or-later
"""The words a receipt saved that Sift no longer says, read as they are said now.

A receipt's title and the line under it are stored, so an old one still says "Undo moves them back"
or "this file". Each phrase here names one act exactly and says one thing now, so the reading can't
change what a receipt says happened.
"""

from __future__ import annotations

import re
from collections.abc import Callable


def _said(one: str, many: str) -> Callable[[re.Match[str]], str]:
    """The phrase with its pronoun said as the thing: one, or several."""

    def swap(found: re.Match[str]) -> str:
        word = found["w"]
        before, after = found.start("w") - found.start(), found.end("w") - found.start()
        return found[0][:before] + (one if word == "it" else many) + found[0][after:]

    return swap


_FACE = _said("the face", "the faces")
_FILE = _said("the file", "the files")
_GROUP = _said("the group", "the groups")

_RETIRED: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    # First, since phrases below open on "Undo".
    (re.compile(r"\bTaking this back (?=[a-z])"), "Undo "),
    (
        re.compile(r"\bNo file is touched and nothing is deleted\."),
        "No files are changed or deleted.",
    ),
    # --- faces: the two that name a file come before the ones that name a face
    (re.compile(r"\bThe face in (?P<w>it|them) is named as another person\b"), _FILE),
    (
        re.compile(r"(?<=named as another person\. )Undo puts (?P<who>.+?) on (?:it|them) again\b"),
        r"Undo puts \g<who> back",
    ),
    (
        re.compile(
            r"\bputs the name on (?:it|them) again, as it was, and lets Sift (?:suggest it for"
            r" (?:that face|those faces) again|offer it there in future)(?![\w'])"
        ),
        "puts the name back and lets Sift suggest the name again",
    ),
    (
        re.compile(r"\bfrom every one and asks you about them again\b"),
        "from every face and asks you about every face again",
    ),
    (
        re.compile(
            r"^Sift added (?P<many>[\d,]+ faces?) it recognized as (?P<who>.+) to their"
            r" reference pictures$"
        ),
        r"Sift added \g<many> to the reference pictures of \g<who>",
    ),
    (
        re.compile(
            r"^The Undo left no picture of (?P<who>.+), and (?P<many>[\d,]+ questions?) about"
            r" them went back to nobody$"
        ),
        r"Sift stopped asking \g<many> about \g<who>, because Undo removed the last reference"
        r" picture of \g<who>",
    ),
    (
        re.compile(
            r"^Sift keeps no more of its own picks of a person than the faces you confirmed of"
            r" them\. The faces keep the name; no file is touched\."
        ),
        "Sift never learns from more recognized faces than reference pictures you added or"
        " confirmed. The faces keep the name, and no files are changed.",
    ),
    (re.compile(r"\bputs (?=(?:it|them) back (?:there|under Needs your input)\b)"), "moves "),
    (re.compile(r"\btakes it out of the reference\b"), "removes the face from the reference"),
    (re.compile(r"\btakes them out of the reference\b"), "removes the faces from the reference"),
    (
        re.compile(r"\btakes the name off (?=(?:it|them|every one|all of them)\b)"),
        "clears the name from ",
    ),
    (
        re.compile(r"\bclears the name from (?:every one|all of them)\b"),
        "clears the name from every face",
    ),
    (
        re.compile(
            r"\b(?:Sift learns from|clears the name from|clears the names from|leaves|moves|"
            r"asks you about|removes|by comparing) (?P<w>it|them)\b"
        ),
        _FACE,
    ),
    (re.compile(r"\bUntil now (?P<w>it|they) waited\b"), _FACE),
    (re.compile(r"(?<=\d )of them waited\b"), "of the faces waited"),
    (re.compile(r"\bIt no longer looks\b"), "The face no longer looks"),
    (re.compile(r"\bThey no longer look\b"), "The faces no longer look"),
    (re.compile(r"\bIt was (?=Confirmed|Recognized|waiting|recognized)"), "The face was "),
    (re.compile(r"\bThey were (?=Confirmed|Recognized|waiting)"), "The faces were "),
    (re.compile(r"\bEach was recognized\b"), "Each face was recognized"),
    (re.compile(r"\b(?:It is|They are) asked about again once\b"), "The questions come back once"),
    (re.compile(r"\bwon't offer it as\b"), "won't suggest the face as"),
    (re.compile(r"\bwhen somebody named its group as\b"), "when the group was named"),
    (re.compile(r"\bwhen somebody named their groups as\b"), "when the groups were named"),
    (re.compile(r"\bnamed its group as\b"), "named the group as"),
    (re.compile(r"\bnamed their groups as\b"), "named the groups as"),
    (re.compile(r"\band it looked enough\b"), "and the face looked enough"),
    (re.compile(r"\band each looked enough\b"), "and each face looked enough"),
    (re.compile(r"(?<=\d face) of theirs\b|(?<=\d faces) of theirs\b"), ""),
    (re.compile(r"(?<=\d face) of them\b|(?<=\d faces) of them\b"), ""),
    (re.compile(r"\b(?:that face|(?:that|those) appearance)\b"), "the face"),
    (re.compile(r"\b(?:those faces|those appearances)\b"), "the faces"),
    (re.compile(r"\bas (?:it was|they were)\b"), "as before"),
    (re.compile(r"(?<=\bin )(?P<w>it|them)(?= are waiting\b| as )"), _GROUP),
    (re.compile(r"\bone of that person's faces\b"), "a face of the Person"),
    (
        re.compile(r"\bmore of the faces it recognized than of the faces you confirmed\b"),
        "more recognized faces than faces you confirmed",
    ),
    (
        re.compile(
            r"^(?P<many>[\d,]+ faces?) from that group (?:won't|will not) be offered again\b"
        ),
        r"Sift won't suggest the \g<many> again",
    ),
    # --- files
    (
        re.compile(r"\bwhich is identical to it on the fingerprint\b"),
        "which has the same fingerprint as the file",
    ),
    (re.compile(r"\bputs this file back\b"), "puts the file back"),
    (re.compile(r"(?:(?<= more was )|(?<= more were ))carried with it\b"), "copied too"),
    (
        re.compile(r"\btakes the name off this file and keeps it off\b"),
        "removes the Song's name from the file, and Sift won't add the name again",
    ),
    (
        re.compile(r"\bputs every one of them back to the name it had\b"),
        "changes every filename back",
    ),
    (re.compile(r"\bUndo puts them all back\b"), "Undo restores all of these"),
    (re.compile(r"\bsuggest them as duplicates\b"), "suggest the files as duplicates"),
    (re.compile(r"\b(?P<be>is|are) still here\b"), r"\g<be> still in your library"),
    (re.compile(r"\brecorded about it\b"), "recorded about the file"),
    (re.compile(r"\ba copy of (?:this file|it)\b"), "another copy of the file"),
    (re.compile(r"\bthe same fingerprint as this file\b"), "the same fingerprint as the file"),
    (re.compile(r"\bfrom this file\b"), "from the file"),
    (re.compile(r"\bwon't add it again\b"), "won't add the name again"),
    (re.compile(r"\blooks at (?P<w>it|them) again\b"), _FILE),
    (re.compile(r"\bskips it again\b"), "skips the file again"),
    (re.compile(r"\bgives every file its old name back\b"), "changes every filename back"),
    (re.compile(r"\bgives the file its old name back\b"), "changes the filename back"),
    (re.compile(r"\bback to its old folder\b"), "back to the old folder"),
    (
        re.compile(r"\bwere kept, and these will not be raised again\b"),
        "were kept, and Sift won't suggest the files as duplicates again",
    ),
    # --- a task's run and the benchmark's settings
    (re.compile(r"\b(?P<on>[Oo])n its schedule\b"), r"\g<on>n schedule"),
    (re.compile(r"\(it was (?P<value>[^()]+)\)"), r"(\g<value> before)"),
    (
        re.compile(r"\bran the benchmark by itself when the first\b"),
        "ran the benchmark because the first",
    ),
    (
        re.compile(r"\bthe full benchmark by itself the first time it had nothing else to do\b"),
        "the full benchmark the first time nothing else was running",
    ),
    (re.compile(r"\bwith its other work paused\b"), "with other work paused"),
    (
        re.compile(r"\bwhere nobody has changed it since\b"),
        "unless the setting was changed since",
    ),
    (
        re.compile(r"\b(?:puts the Site back|restores the Site) with its files\b"),
        "restores the Site with the files",
    ),
    (re.compile(r"^Undo asks about it again\.$"), "Undo asks about the Site again."),
    (re.compile(r"\bfiled it under\b"), "added the file to"),
    (
        re.compile(r"\b(?:Learned|learned) this (?:username|account)'s\b"),
        "Sift learned the username's",
    ),
    (
        re.compile(
            r"The files under this username are now theirs\. Undo takes the username and its files off this person, and the other name it gave them\."
        ),
        "The files under the username are now the Person's. Undo takes the username, the files"
        " and the added name off the Person.",
    ),
    (
        re.compile(
            r"The files under this username now belong to this person\. Undo removes the"
            r" username, its files and the extra name from the person\b"
        ),
        "The username's files now belong to the Person. Undo removes the username, the"
        " username's files and the extra name from the Person",
    ),
)


def retired_words(text: str) -> str:
    """A saved title or the line under it, with every retired phrase said the way it is now."""
    for shape, now in _RETIRED:
        text = shape.sub(now, text)
    return text
