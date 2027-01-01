# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access.sentences_file import _as_asked
from sift.kernel.access.sentences_ledger import MOST_FIELDS, FilledField, filled_fields
from sift.kernel.access.sentences_pieces import (
    SIFT,
    Line,
    Part,
    Piece,
    _were,
    and_then,
    capitalized,
    counted_faces,
    listed,
    many,
    said,
)
from sift.kernel.access.sentences_songs import SONG_FROM_ACOUSTID, SONG_FROM_SAME_MUSIC
from sift.kernel.access.sentences_things import with_its_kind
from sift.kernel.access.sentences_who import _active, from_pass


def person_added(by: str | None, person: Part, via: object = None) -> Line:
    tail = from_pass(via) if by == SIFT else ""
    return _active(
        by,
        said("added ", person, " to the library", tail),
        said(person, " was added to the library"),
    )


def named_on(
    by: str | None,
    source: str | None,
    count: Part,
    folders: Sequence[Piece] = (),
    *,
    whom: Piece,
) -> Line:
    if by is None:
        return said(whom, " was named on ", count)
    where: Part = None
    if source == "folder":
        named = listed([(one,) for one in folders])
        kind = "folder" if len(folders) == 1 else "folders"
        where = said(f" from the {kind} ", named) if named else " from a folder name"
    elif source == "username":
        where = " from a username"
    elif source == "filename":
        where = " from filenames"
    return said(by, " named ", whom, " on ", count, where)


def faces_agreed(count: Part, faces_count: int, whom: Piece) -> Line:
    return said(count, f" {_were(faces_count)} confirmed as ", whom)


def faces_refused(faces_count: int, whom: Piece) -> Line:
    return said(f"{counted_faces(faces_count)} {_were(faces_count)} marked as not ", whom)


def taught_by(faces_count: int, whom: Piece) -> Line:
    return said("Sift learned to recognize ", whom, f" from {counted_faces(faces_count)}")


def ruled_out_of(count: Part, whom: Piece) -> Line:
    return said(whom, " was marked as not in ", count)


def box_line(
    box: str,
    pressed: bool | None = None,
    filled: Sequence[str] | None = None,
    again: bool = False,
    *,
    whom: Piece,
    named: Sequence[FilledField] | None = None,
    by: str | None = None,
) -> tuple[str, Line]:
    linker = by if pressed else SIFT if pressed is False else None
    it = with_its_kind(whom.kind, whom)
    if again and not filled:
        if linker is None:
            return "", said(f"{box} was asked about ", it, " again and had nothing new")
        return linker, said(f"{linker} asked {box} about ", it, " again and nothing was new")
    if filled is None or not filled:
        tail = "" if filled is None else ", which had nothing new to fill in"
        if linker is None:
            return "", capitalized(said(it, f" was linked to {box}{tail}"))
        return linker, said(f"{linker} linked ", it, f" to {box}{tail}")
    folded = filled_folded(filled)
    if folded is not None:
        return box, said(f"{box} filled in {folded} of ", it, _as_asked(pressed, by))
    what = filled_fields(named) if named else and_then(filled)
    return box, said(f"{box} filled in ", it, "'s ", what, _as_asked(pressed, by))


def filled_folded(filled: Sequence[str] | None) -> str | None:
    if filled is None or len(filled) <= MOST_FIELDS:
        return None
    return f"{many(len(filled))} details"


def box_filled_named(box: str, fields: Sequence[FilledField] | None) -> Line:
    if fields is None:
        return said(f"{box} was linked without filling anything in")
    if not fields:
        return said(f"{box} was linked and had nothing new to fill in")
    return said(f"{box} filled in ", filled_fields(fields))


def linked_before_recorded(
    box: str, matching: Sequence[FilledField], whom: Piece | None = None
) -> Line:
    to = said(" to ", with_its_kind(whom.kind, whom)) if whom is not None else None
    line = said(f"{box} was linked", to, " before Sift recorded the answer")
    if not matching:
        return line
    return said(line, ", and agrees on ", filled_fields(matching))


def entity_added(by: str | None, entity: Part, how: Part = "") -> Line:
    return _active(
        by,
        said("added ", entity, " to the library", how),
        said(entity, " was added to the library", how),
    )


def entity_created(by: str | None, entity: Part, how: Part = "") -> Line:
    return _active(by, said("created ", entity, how), said(entity, " was created", how))


def members_added(by: str | None, own: Piece, what: Part, count: int, how: Part = "") -> Line:
    into = with_its_kind(own.kind, own)
    return _active(
        by,
        said("added ", what, " to ", into, how),
        said(what, f" {_were(count)} added to ", into, how),
    )


def song_named_here(
    by: str | None, own: Piece, what: Part, count: int, source: str | None, origin: Part
) -> Line:
    song = with_its_kind("song", own)
    if source == "acoustid":
        return said(by or SIFT, " named ", song, " on ", what, SONG_FROM_ACOUSTID)
    if source == "site":
        page = " from the download page" if count == 1 else " from the download pages"
        return said(by or SIFT, " named ", song, " on ", what, page)
    if source == "shared":
        return said(
            by or SIFT,
            " named ",
            song,
            " on ",
            what,
            SONG_FROM_SAME_MUSIC,
            origin if origin is not None else "another file",
        )
    return _active(by, said("named ", song, " on ", what), said(song, " was named on ", what))


def put_on(
    by: str | None, own: Piece, source: str | None, count: Part, file_count: int = 1
) -> Line:
    tail = "" if source in (None, "stash_box") else from_pass(source, file_count)
    tag = with_its_kind("tag", own)
    return _active(
        by,
        said("added ", tag, " to ", count, tail),
        said(tag, " was added to ", count),
    )


def filed_under(
    by: str | None, own: Piece, source: str | None, count: Part, file_count: int
) -> Line:
    if source == "folder" and by == SIFT:
        return said("Sift filed ", count, " under ", own, " from folder names")
    tail = "" if source in (None, "stash_box") else from_pass(source, file_count)
    return _active(
        by,
        said("filed ", count, " under ", own, tail),
        said(count, f" {_were(file_count)} filed under ", own),
    )


def usernames_added(
    by: str | None, own: Piece, names: Sequence[Piece], how: str = "", *, untold: bool = False
) -> Line:
    one = len(names) == 1
    what = said("the username " if one else "the usernames ", listed([(n,) for n in names]))
    if untold:
        return capitalized(
            said(what, f" {_were(len(names))} added to ", own, " before Sift recorded how")
        )
    return _active(
        by,
        said("added ", what, " to ", own, how),
        said(what, f" {_were(len(names))} added to ", own, how),
    )
