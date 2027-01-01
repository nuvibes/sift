# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access.sentences_pieces import (
    ANOTHER_USER,
    THE_TOP,
    YOU,
    Line,
    Part,
    Piece,
    _were,
    capitalized,
    folder_named,
    listed,
    many,
    said,
    text_of,
)
from sift.kernel.access.sentences_who import _BOX_WORDS, _active, from_pass, had_sift
from sift.kernel.sizes import size_said


def added(
    file: Piece,
    original_filename: object,
    arrived_in: str | None = None,
    shown: str | None = None,
    folder_id: str | None = None,
) -> Line:
    where: Part = said(" from ", folder_of(arrived_in, shown, folder_id)) if arrived_in else None
    return said("Sift added ", file, " to the library", _as_named(original_filename, file), where)


def _as_named(name: object, file: Piece) -> str:
    return f" as {name}" if name and str(name) != file.text else ""


def moved_into(to_rel_path: str) -> str:
    if "/" not in to_rel_path:
        return THE_TOP
    return to_rel_path.rsplit("/", 1)[0] or THE_TOP


def folder_of(to_rel_path: str, shown: str | None = None, folder_id: str | None = None) -> Part:
    where = moved_into(to_rel_path)
    if where == THE_TOP:
        return where
    if shown is not None and shown != where:
        return shown
    return where if folder_id is None else folder_named(folder_id, where)


def moved(
    by: str | None,
    file: Piece,
    to_rel_path: str,
    shown: str | None = None,
    folder_id: str | None = None,
    top: Piece | None = None,
) -> Line:
    where: Part = folder_of(to_rel_path, shown, folder_id)
    if top is not None and where == THE_TOP:
        where = top
    return _active(by, said("moved ", file, " to ", where), said(file, " was moved to ", where))


RENAMED_FOR_TOOL_ID = "download_tool_id"

RENAMED_BECAUSE: Mapping[str, str] = {
    RENAMED_FOR_TOOL_ID: "to remove the download tool's id from the name",
}


def renamed(
    by: str | None,
    file: Piece,
    to_rel_path: str,
    reason: object = None,
    from_rel_path: object = None,
) -> Line:
    name = to_rel_path.rsplit("/", 1)[-1]
    was = str(from_rel_path).rsplit("/", 1)[-1] if from_rel_path else ""
    first: Part = None
    if was and was != name:
        first = replace(file, text=was)
    elif file.text != name:
        first = file
    change = said(first, " to " if first else None, replace(file, text=name))
    why = RENAMED_BECAUSE.get(str(reason)) if reason is not None else None
    tail = f" {why}" if why else ""
    passive = said(first or replace(file, text=name), " was renamed")
    if first:
        passive = said(passive, " to ", replace(file, text=name))
    return _active(by, said("renamed ", change, tail), said(passive, tail))


def names_before(payload: Mapping[str, object]) -> dict[str, str]:
    kept = payload.get("was")
    if not isinstance(kept, Mapping):
        return {}
    return {str(key): name for key, name in kept.items() if isinstance(name, str) and name}


def undone(act: Line) -> Line:
    return said("Undone: ", act)


def named_sentence(
    by: str | None,
    source: str | None,
    who: Sequence[Piece] | str,
    file: Piece,
    count: int = 1,
    folder: Piece | None = None,
) -> Line:
    if by is None:
        return said(who, f" {_were(count)} named in ", file)
    if folder is not None:
        return said(by, " named ", who, " in ", file, " from the folder ", folder)
    tail = "" if source in _BOX_WORDS else from_pass(source)
    return said(by, " named ", who, " in ", file, tail)


def tagged_sentence(
    by: str | None,
    source: str | None,
    tag: Sequence[Piece] | str,
    file: Piece,
    count: int = 1,
) -> Line:
    tail = "" if source in _BOX_WORDS else from_pass(source)
    what = said("the Tag ", tag) if count == 1 else said(tag)
    if by is None:
        return capitalized(said(what, f" {_were(count)} added to ", file))
    return said(by, " added ", what, " to ", file, tail)


def _filed_where(username: Part, site: Part) -> Line:
    if not username:
        return said(site) if site else said("a Site")
    if site:
        return said(username, " on ", site)
    return said(username)


def filed_sentence(
    by: str | None,
    username: Part,
    site: Part,
    source: str | None = None,
    *,
    file: Piece,
) -> Line:
    where = _filed_where(username, site)
    tail = "" if source in _BOX_WORDS else from_pass(source)
    return _active(
        by,
        said("filed ", file, " under ", where, tail),
        said(file, " was filed under ", where),
    )


def _as_asked(pressed: bool | None, by: str | None = None) -> str:
    if pressed is None:
        return ""
    if not pressed:
        return " automatically"
    if by is None:
        return " by hand"
    who = "you" if by == YOU else "another user" if by == ANOTHER_USER else by
    return f" when {who} applied the answer"


MATCH_GRADES: Mapping[str, str] = {
    "certain": ", a certain match,",
    "likely": ", a likely match,",
    "unsure": ", an unsure match,",
}


def recognized(
    box: str,
    pressed: bool | None,
    wrote: Sequence[Line | str] | None = None,
    *,
    file: Piece,
    grade: str | None = None,
) -> Line:
    sure = MATCH_GRADES.get(grade or "", "")
    if wrote is None:
        did = said(" before Sift recorded which details came from the match")
    elif not wrote:
        did = said(f" and changed nothing{_as_asked(pressed)}")
    else:
        did = said(" and wrote ", listed([said(one) for one in wrote], None), _as_asked(pressed))
    return said(f"{box} recognized ", file, sure, did)


def open_on(box: str) -> str:
    return f"Open on {box}"


def asked_and_found_nothing(box: str, file: Piece, asks: int = 1, *, by: str | None = None) -> Line:
    if by is not None:
        if asks > 1:
            again = said(f"ask {box} about ", file, " again")
            return had_sift(by, again, f"nothing matched in {many(asks)} asks")
        return had_sift(by, said(f"ask {box} about ", file), "nothing matched")
    often = f" {many(asks)} times" if asks > 1 else ""
    return said(f"Sift asked {box} about ", file, f"{often} and nothing matched")


def asked_and_waiting(box: str, file: Piece, *, by: str | None = None) -> Line:
    if by is not None:
        asked = said(f"ask {box} about ", file)
        return had_sift(by, asked, "the match needs your review")
    return said(f"Sift asked {box} about ", file, " and the match needs your review")


@dataclass(frozen=True, slots=True)
class Refusals:
    largest: int | None = None
    blurred: int | None = None
    turned: int | None = None
    edge: int | None = None


def _refused_because(small: int | None, closer: int | None, why: Refusals) -> list[str]:
    reasons: list[str] = ["too small"] if small else []
    split = (why.blurred, why.turned, why.edge)
    if closer and None not in split and any(split):
        reasons += [
            words
            for count, words in zip(
                split,
                ("too blurred", "turned too far away", "too far off the edge of the picture"),
                strict=True,
            )
            if count
        ]
    elif closer:
        reasons.append("too unclear")
    return reasons


def looked_for_faces(
    file: Piece,
    found: int,
    seen: Line,
    small: int | None = None,
    closer: int | None = None,
    why: Refusals | None = None,
    *,
    by: str | None = None,
) -> Line:
    looked = said("look for faces in ", file)
    if found == 0:
        why = why or Refusals()
        reasons = _refused_because(small, closer, why)
        if not reasons:
            if by is not None:
                return had_sift(by, looked, "Sift found none")
            return said("Sift looked for faces in ", file, " and found none")
        faces = "a face" if (small or 0) + (closer or 0) == 1 else "faces"
        listed = reasons[0] if len(reasons) == 1 else ", ".join(reasons[:-1]) + " or " + reasons[-1]
        size = ""
        if small and why.largest:
            size = (
                f", {'the largest ' if faces == 'faces' else ''}{many(why.largest)} pixels across"
            )
        if by is not None:
            return had_sift(by, looked, f"Sift found {faces} {listed} to recognize{size}")
        return said(f"Sift found {faces} in ", file, f" {listed} to recognize{size}")
    if by is not None:
        return had_sift(by, looked, said("Sift found ", seen or many(found)))
    return said("Sift looked for faces in ", file, " and found ", seen or many(found))


def how_sure(sures: Sequence[float | None]) -> str:
    known = sorted(round(one * 100) for one in sures if one is not None)
    if not known:
        return ""
    if known[0] == known[-1]:
        return f", {known[0]}% sure"
    return f", between {known[0]}% and {known[-1]}% sure"


def recognized_face(
    person: Part, file: Part, sures: Sequence[float | None] = (), *, count: int | None = None
) -> Line:
    appearances = len(sures) if count is None else count
    if appearances > 1:
        return said(
            f"Sift recognized {many(appearances)} faces in ", file, " as ", person, how_sure(sures)
        )
    return said("Sift recognized ", person, " in ", file, how_sure(sures))


def recognized_in_files(person: Part, files: Part, sures: Sequence[float | None] = ()) -> Line:
    return said("Sift recognized ", person, " in ", files, how_sure(sures))


def matched_sentence(name: str, file: str, sures: Sequence[float | None]) -> str:
    return text_of(recognized_face(name, file, sures))


def agreed_to_be(person: Part, file: Piece) -> Line:
    return said("A face in ", file, " was confirmed as ", person)


def refused_as(person: Part, file: Piece) -> Line:
    return said("A face in ", file, " was marked as not ", person)


COPY_VERBS: Mapping[str, str] = {
    "trim": "trimmed",
    "clip": "clipped",
    "gif": "animated",
    "compress": "compressed",
    "crop": "cropped",
    "resize": "resized",
    "rotate": "rotated",
}

CREATED = "created"


def copy_verb(operation: object) -> str:
    return COPY_VERBS.get(str(operation), CREATED)


def over_its_size(asked: object, reached: object) -> str:
    if not isinstance(asked, int) or not isinstance(reached, int) or reached <= asked:
        return ""
    target, weighs = size_said(asked), size_said(reached)
    return f", slightly over {target}" if weighs == target else f", at {weighs} instead of {target}"


def copied_from(by: str | None, operation: object, file: Piece, source: Piece | None) -> Line:
    verb = copy_verb(operation)
    origin: Part = source if source is not None else "another file"
    return _active(
        by,
        said(f"{verb} ", file, " from ", origin),
        said(file, f" was {verb} from ", origin),
    )


def copied_into(by: str | None, operation: object, file: Piece, made: Piece) -> Line:
    verb = copy_verb(operation)
    if verb == CREATED:
        return copied_from(by, operation, made, file)
    return _active(
        by, said(f"{verb} ", file, " into ", made), said(file, f" was {verb} into ", made)
    )


def kept_private(guest: Part, what: Part) -> Line:
    return said(
        "Sift kept ",
        what,
        " private from guest ",
        guest,
        ": the file left a folder kept private",
    )


def shared_with(
    by: str | None, guest: Part, what: Part, *, share: bool = True, group: bool = False
) -> Line:
    whom = "the group " if group else "guest "
    if share:
        return _active(
            by,
            said("shared ", what, f" with {whom}", guest),
            said(what, f" was shared with {whom}", guest),
        )
    return _active(
        by,
        said("kept ", what, f" private from {whom}", guest),
        said(what, f" was kept private from {whom}", guest),
    )


def carried_sentence(
    *,
    file: str,
    from_name: str,
    person: str | None = None,
    username: str | None = None,
    site: object = None,
) -> str:
    if person is not None:
        return f"Sift named {person} in {file}, carried from {from_name}"
    where = text_of(_filed_where(username or "", None if site is None else str(site)))
    return f"Sift filed {file} under {where}, carried from {from_name}"
