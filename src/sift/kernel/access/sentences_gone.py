# SPDX-License-Identifier: AGPL-3.0-or-later
"""The lines a delete says, and where what it ended had been."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.access.sentences_downloads import A_FILE
from sift.kernel.access.sentences_pieces import (
    Line,
    Part,
    Piece,
    _fill,
    files,
    many,
    said,
    text_of,
    thing,
)
from sift.kernel.text import non_empty_str

#: A delete on the page of what the file was on, after the file's name.
DELETED_ON: Mapping[str, str] = {
    "tag": ", which had the Tag {on}",
    "person": ", which {on} was in",
    "site": ", which was filed under {on}",
    "collection": ", which was in the Collection {on}",
    "photo_set": ", which was in the Photo Set {on}",
    "song": ", which carried the Song {on}",
}

#: WHERE A DELETE TOOK THE FILE, by its payload's `from`; an older delete says the plain act.
DELETED_FROM: Mapping[str, str] = {
    "disk": " from the disk",
    "sift": " from Sift only",
}

#: A picture inside an archive, removed from Sift (`{"archive": true}`); the archive is unchanged.
DELETED_FROM_ARCHIVE = " permanently from Sift only, and left the .zip file unchanged"

#: WHY SIFT DELETED A PERSON OR A SITE, by the payload's `why`: the one reason there is today is a
#: stash-box answer that was taken back after it had made the row, which left it on no file.
DELETED_WHY: Mapping[str, str] = {
    "taken_back": ", created by a stash-box answer that was later undone",
}


#: The thing a saved filter deleted with it had named, by the payload's `named`.
NAMED_GONE: Mapping[str, str] = {
    "tag": "the Tag",
    "person": "the Person",
    "site": "the Site",
    "collection": "the Collection",
    "photo_set": "the Photo Set",
    "song": "the Song",
    "folder": "the folder",
}


#: What a person's delete keeps: how many files they were on, and the first of those files by id.
WAS_ON = "was_on"
FILES_KEPT = "files"
#: How many copies of a file a delete took off the disk, where there was more than one; and that the
#: file stays in Sift, since a copy of it is in another folder. A line over several files is given
#: the sum of the one and how many files the other is said of.
COPIES = "copies"
ELSEWHERE = "elsewhere"
#: The payload keys a page's reader adds (`history_deletes`) and nothing stores: those files as
#: `[id, name]`, and, for a press of several kinds, the payload of each thing by its kind.
FILES_NAMED = "files_named"
EACH_DELETED = "each"


def _counted(payload: Mapping[str, object], key: str) -> int:
    held = payload.get(key)
    return held if isinstance(held, int) and not isinstance(held, bool) else 0


def files_named(payload: Mapping[str, object]) -> list[Piece]:
    """The files a deleted person was on that the reader may be told of, as links."""
    held = payload.get(FILES_NAMED)
    return (
        [thing("asset", str(one[0]), str(one[1])) for one in held] if isinstance(held, list) else []
    )


def with_clauses(things: Sequence[tuple[Line, Part]]) -> list[Line]:
    """Each thing with its own clause, closed by a comma before the "and" of the last."""
    return [
        said(
            one, clause, "," if at == len(things) - 2 and text_of(said(clause))[:1] == "," else None
        )
        for at, (one, clause) in enumerate(things)
    ]


def copies_deleted(payload: Mapping[str, object], files_deleted: int) -> str | None:
    """How a delete's line leads into the files it names, or None where each went with its one copy:
    "both copies of ", "325 copies of "."""
    copies = _counted(payload, COPIES)
    if payload.get(ELSEWHERE) is True:
        return f"{many(copies)} copies of " if copies > 1 else "a copy of "
    if copies <= files_deleted:
        return None
    if files_deleted > 1:
        return f"{many(copies)} copies of "
    return "both copies of " if copies == 2 else f"all {many(copies)} copies of "


def _stays_in_sift(payload: Mapping[str, object]) -> str:
    """What is true of the files a delete left in Sift: one it names, or some it counts."""
    if payload.get(ELSEWHERE) is True:
        return ", and the file stays in Sift because another folder has a copy"
    stay = _counted(payload, ELSEWHERE)
    if stay == 0:
        return ""
    if stay == 1:
        return ", and 1 of the files stays in Sift because another folder has a copy"
    return f", and {many(stay)} of the files stay in Sift because another folder has a copy of each"


def deleted_where(payload: Mapping[str, object], *, several: bool = False) -> Part:
    """ " from the disk", " from Sift only", or nothing; a floor task's Photo Set, a person or
    Site deleted for a reason, and a saved filter, say why instead. A person says the files they
    were on and a Site the files it had, unless the line counts `several`."""
    named = NAMED_GONE.get(non_empty_str(payload.get("named")) or "")
    if named:
        return f" because {named} in {'each' if several else 'the'} filter was deleted"
    floor = payload.get("under_floor")
    if isinstance(floor, int) and not isinstance(floor, bool):
        return f" for having fewer than {many(floor)} photos"
    why = DELETED_WHY.get(non_empty_str(payload.get("why")) or "")
    if why:
        return why
    if not several and (was_on := _counted(payload, WAS_ON)) > 0:
        links = files_named(payload)
        on: Part = links[0] if was_on == 1 and links else files(was_on)
        return said(", who was on ", on)
    if not several and (filed := _counted(payload, "filed")) > 0:
        return f", which had {files(filed)}"
    where = non_empty_str(payload.get("from")) or ""
    if where == "sift" and payload.get("archive") is True:
        return DELETED_FROM_ARCHIVE
    return DELETED_FROM.get(where, "") + _stays_in_sift(payload)


def deleted_on(by: str, on: Piece, file: Piece | None, payload: Mapping[str, object]) -> Line:
    """A delete read on the page of something the file was on. Where the file went comes LAST,
    after the clause saying why the line is on this page."""
    where = deleted_where(payload)
    what: Part = file if file is not None else A_FILE
    clause = _fill(DELETED_ON.get(on.kind or "", ""), {"on": said(on)})
    return said(
        by,
        " deleted ",
        copies_deleted(payload, 1),
        what,
        clause,
        "," if clause and where else "",
        where,
    )
