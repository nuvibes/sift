# SPDX-License-Identifier: AGPL-3.0-or-later
"""The faces decisions' lines on the record, worded when shown (`kernel.workbench.Recorded`).

Older titles are read back strictly for the facts only they hold (`_MATCHED_ONE`, `_GROUP`); the
person, the files and the counts come from the payload.
"""

from __future__ import annotations

import re

from sift.kernel.access.sentences import counted_faces
from sift.kernel.workbench import DOER, Named, Piece, Recorded, Worded

#: "Sift named <name> here, 75% sure": one match on one file.
_MATCHED_ONE = re.compile(r"Sift named .+ here, (?P<sure>\d{1,3})% sure")
#: "Sift named 14 more faces as <name>, between 56% and 63% sure": a re-match's run.
_MATCHED_RANGE = re.compile(
    r"Sift named [\d,]+ more faces? as .+, between (?P<low>\d{1,3})% and (?P<high>\d{1,3})% sure"
)
#: "Sift matched 344 more faces to <name>": a re-match's run, before it said how sure.
_MATCHED_MORE = re.compile(r"Sift matched [\d,]+ more faces? to .+")
#: A No about one face in an older version's words, whose line under it said "They were".
_REFUSED_ONE = re.compile(r"You said 1 face are not .+")
#: Every other face decision, by the title its writer gave it: `{n}` is what the title counted and
#: `PERSON` the person, said by name with a way to the page. An older version's shape stands beside
#: today's; `{held}` is the faces the payload holds. "You agreed with 207 matches for" and "1 face are not" are older words.
_PERSON = object()
#: The one file a scan's decision is about.
_FILE = object()
_BY_TITLE: tuple[tuple[re.Pattern[str], tuple[object, ...]], ...] = tuple(
    (re.compile(shape), said)
    for shape, said in (
        (
            r"You (?:confirmed|agreed with) (?P<n>[\d,]+) match(?:es)? (?:as|for) .+",
            (" confirmed {held} as ", _PERSON),
        ),
        (
            r"You (?:confirmed|agreed with) (?P<n>[\d,]+) faces? (?:as|for) .+",
            (" confirmed {faces} as ", _PERSON),
        ),
        (r"You named (?P<n>[\d,]+) faces? as .+", (" named {faces} as ", _PERSON)),
        (
            r"You said (?P<n>[\d,]+) faces? (?:is|are) not .+",
            (" said {held} {held_are} not ", _PERSON),
        ),
        (
            r"You said (?P<n>[\d,]+) groups? (?:is|are) not .+",
            (" said {groups} {are} not ", _PERSON),
        ),
        (r"You said (?P<n>[\d,]+) groups? (?:is|are) .+", (" said {groups} {are} ", _PERSON)),
        (
            r"Sift stopped asking whether (?P<n>[\d,]+) faces? (?:is|are) .+",
            (" stopped asking whether {faces} {are} ", _PERSON),
        ),
        (
            r"Sift stopped asking (?P<n>[\d,]+) questions? about .+, because Undo removed .+",
            (
                " stopped asking {questions} about ",
                _PERSON,
                ", because Undo removed the last reference picture of ",
                _PERSON,
            ),
        ),
        (
            r"Sift is no longer sure about (?P<n>[\d,]+) faces? of .+",
            (" is no longer sure about {faces} of ", _PERSON),
        ),
        (
            r"Sift didn't find (?P<n>[\d,]+) faces? of .+ again in .+",
            (" didn't find {faces} of ", _PERSON, " again in ", _FILE),
        ),
        (
            r"Sift named (?P<n>[\d,]+) faces? as .+ from (?:the )?groups that looked like .+",
            (" named {faces} as ", _PERSON, " from groups that looked like ", _PERSON),
        ),
        (
            r"Sift added (?P<n>[\d,]+) faces? (?:it recognized as .+ to their reference pictures"
            r"|to the reference pictures of .+)",
            (" added {faces} to the reference pictures of ", _PERSON),
        ),
        (
            r"Sift recognized (?P<n>[\d,]+) more faces? as .+?(?P<sure>, [^,]*% sure)?",
            (" recognized {more} as ", _PERSON, "{sure}"),
        ),
    )
)
#: "A group of 90 faces set aside", "discarded", "put back" or "restored", and "A group set aside".
_GROUP = re.compile(
    r"A group(?: of (?P<faces>[\d,]+) faces?)? (?P<act>set aside|discarded|put back|restored)"
)


def ignored_said(recorded: Recorded) -> Worded | None:
    """A group of faces discarded, or brought back. None where the title is not one it wrote."""
    held = recorded.held()
    pile_id = held.get("pile_id")
    found = _GROUP.fullmatch(recorded.title.strip())
    if not isinstance(pile_id, str) or not pile_id or found is None:
        return None
    faces = found["faces"]
    group = (
        "a group of faces"
        if faces is None
        else f"a group of {faces} {'face' if faces == '1' else 'faces'}"
    )
    verb = " restored " if found["act"] in ("put back", "restored") else " discarded "
    return Worded(said=(DOER, verb, Named(kind="pile", id=pile_id, recorded=group)))


def _first_file(recorded: Recorded) -> Piece:
    """The file a decision is about, or nothing said where it names none."""
    files = (one for one in recorded.subjects if one.kind == "asset")
    return next((Named(kind="asset", id=one.id, recorded=one.name) for one in files), "")


def identified_said(recorded: Recorded) -> Worded | None:
    """A match Sift made, or a run of them somebody confirmed, as the act it was."""
    held = recorded.held()
    person_id = held.get("person_id")
    tracks = held.get("track_ids")
    if not isinstance(person_id, str) or not person_id or not isinstance(tracks, list):
        return None
    person = Named(kind="person", id=person_id, recorded=recorded.object_name)
    title = recorded.title.strip()
    more = "1 more face" if len(tracks) == 1 else f"{len(tracks):,} more faces"
    one = _MATCHED_ONE.fullmatch(title)
    if one is not None:
        files = [each for each in recorded.subjects if each.kind == "asset"]
        where: tuple[Piece, ...] = (
            (Named(kind="asset", id=files[0].id, recorded=files[0].name),)
            if len(files) == 1
            else (f"{len(files):,} files",)
        )
        return Worded(said=(DOER, " recognized ", person, " in ", *where, f", {one['sure']}% sure"))
    ranged = _MATCHED_RANGE.fullmatch(title)
    if ranged is not None:
        return Worded(
            said=(
                DOER,
                " recognized ",
                person,
                f" in {more}, {ranged['low']}% to {ranged['high']}% sure",
            )
        )
    if _MATCHED_MORE.fullmatch(title) is not None:
        return Worded(said=(DOER, " recognized ", person, f" in {more}"))
    for shape, pieces in _BY_TITLE:
        found = shape.fullmatch(title)
        if found is None:
            continue
        count = int(found["n"].replace(",", ""))
        words = {
            "faces": counted_faces(count),
            "groups": "1 group" if count == 1 else f"{count:,} groups",
            "questions": "1 question" if count == 1 else f"{count:,} questions",
            "more": f"{count:,} more {'face' if count == 1 else 'faces'}",
            "are": "is" if count == 1 else "are",
            "held": counted_faces(len(tracks)),
            "held_are": "is" if len(tracks) == 1 else "are",
            "sure": found.groupdict().get("sure") or "",
        }
        named: dict[object, Piece] = {_PERSON: person, _FILE: _first_file(recorded)}
        if _FILE in pieces and not named[_FILE]:
            return None
        said = (named[one] if one in named else str(one).format(**words) for one in pieces)
        under = recorded.detail
        if _REFUSED_ONE.fullmatch(title) is not None and len(tracks) == 1:
            states = held.get("attribution")
            asked = isinstance(states, dict) and states.get(tracks[0]) == "suggested"
            was = "waiting under Needs your input" if asked else "Recognized by Sift"
            under = (
                f"The face was {was}. Undo puts the name back and lets Sift suggest the name"
                " again. No file is touched and nothing is deleted."
            )
        return Worded(said=(DOER, *said), more=(under,) if under else ())
    return None
