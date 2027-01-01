# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.access.sentences_file import _as_named
from sift.kernel.access.sentences_pieces import (
    SIFT,
    Line,
    Part,
    Piece,
    _fill,
    and_then,
    many,
    said,
)
from sift.kernel.access.sentences_things import with_its_kind
from sift.kernel.access.sentences_who import _active, had_sift


def watermark_found(
    file: Piece,
    kind: object,
    text: object,
    site: Part,
    username: object,
    *,
    filed: bool,
    by: str | None = None,
) -> Line:
    if by is None:
        return _watermark_found(said(" on ", file), kind, text, site, username, filed=filed)
    found = _watermark_found((), kind, text, site, username, filed=filed)
    return had_sift(by, said("look for a watermark on ", file), found)


def _watermark_found(
    on: Line, kind: object, text: object, site: Part, username: object, *, filed: bool
) -> Line:
    nothing = "" if filed else " and filed nothing"
    then = "," if on or nothing else ""
    if kind == "channel":
        return said(f"Sift found a Telegram channel's watermark, {text},", on, " naming no Site")
    if kind == "username":
        return said(f"Sift found the username {text} in a watermark", on, nothing)
    if kind == "notice" and filed and site:
        return said("Sift found a distributor's watermark", on, ", marking ", site, " material")
    if kind == "notice":
        return said(f"Sift found a distributor's watermark, {text}{then}", on, nothing)
    if not filed:
        return said(f"Sift found a watermark, {text},", on, nothing)
    if not site:
        return said(f"Sift found the watermark {text}", on)
    if username:
        return said("Sift found a watermark of ", site, f", {username}{then}", on)
    return said("Sift found a watermark of ", site, on)


def watermark_none(file: Piece, *, by: str | None = None) -> Line:
    if by is not None:
        return had_sift(by, said("look for a watermark on ", file), "Sift found none")
    return said("Sift looked for a watermark on ", file, " and found none")


def watermark_refused(file: Piece, by: str | None = None) -> Line:
    return _active(
        by,
        said("permanently undid the filing from the watermark on ", file),
        said("the filing from the watermark on ", file, " was permanently undone"),
    )


def downloaded(
    file: Piece,
    site: Part,
    username: Part,
    arrived_as: object = None,
    *,
    by: str | None = SIFT,
) -> Line:
    who = by or SIFT
    tail = _as_named(arrived_as, file)
    if site and username:
        return said(who, " downloaded ", file, " from ", username, " on ", site, tail)
    return said(who, " downloaded ", file, " from ", site or "the web", tail)


MADE_READY: Mapping[str, str] = {
    "thumb": "a thumbnail",
    "preview": "a hover preview",
    "sprite": "a scrubber strip",
    "rendition": "a copy that plays in a browser",
    "remux": "a repacked copy",
}


def made_ready(file: Piece, kinds: Sequence[str], *, by: str | None = None) -> Line:
    named = [MADE_READY[one] for one in kinds if one in MADE_READY]
    if by is not None:
        if named:
            return had_sift(by, said(f"generate {and_then(named)} for ", file))
        return had_sift(by, said("prepare ", file, " to play"))
    if named:
        return said(f"Sift generated {and_then(named)} for ", file)
    return said("Sift prepared ", file, " to play")


def faces_taken_off(file: Piece, count: int) -> Line:
    return said(
        "A face was removed from " if count == 1 else f"{many(count)} faces were removed from ",
        file,
    )


def faces_set_aside(file: Piece, count: int) -> Line:
    if count == 1:
        return said("A face in ", file, " was discarded")
    return said(f"{many(count)} faces in ", file, " were discarded")


def processed(file: Piece) -> Line:
    return said("Sift processed ", file)


def processed_steps(count: int) -> str:
    return "1 step" if count == 1 else f"{many(count)} steps"


def read_its_meaning(file: Piece, *, by: str | None = None, again: bool = False) -> Line:
    how = " again for Smart Search with the new models" if again else " for Smart Search"
    if by is not None:
        return had_sift(by, said("index ", file, how))
    return said("Sift indexed ", file, how)


def music_fingerprinted(file: Piece, *, empty: bool, by: str | None = None) -> Line:
    if by is not None:
        asked = said("generate a music fingerprint for ", file)
        return had_sift(by, asked, "Sift couldn't read any sound" if empty else None)
    if empty:
        return said("Sift couldn't read any sound in ", file, " to fingerprint")
    return said("Sift generated a music fingerprint for ", file)


def nothing_to_fingerprint(by: str, about: Part) -> Line:
    return said(by, " found nothing to fingerprint in ", about)


def details_read(file: Piece, *, by: str | None = None, again: bool = False) -> Line:
    asked = said("read the details of ", file, " again" if again else None)
    return said("Sift ", asked) if by is None else had_sift(by, asked)


def fingerprinted_by(by: str, file: Piece, *, empty: bool) -> Line:
    asked = said("generate fingerprints for ", file)
    return had_sift(by, asked, "Sift found nothing to fingerprint" if empty else None)


ACOUSTID_SAID: Mapping[str, str] = {
    "nothing": "AcoustID didn't know the Song",
    "failed": "no answer came, so Sift will ask again",
    "refused": "AcoustID refused, so Sift will ask again",
}


def acoustid_answered(
    file: Piece, status: str, title: str | None = None, *, by: str | None = None
) -> Line:
    answer = ACOUSTID_SAID.get(status)
    if status == "named":
        song = (title or "").strip()
        answer = f"AcoustID named the Song {song}" if song else "AcoustID named a Song"
    if by is not None:
        return had_sift(by, said("ask AcoustID about ", file), answer)
    return said("Sift asked AcoustID about ", file, f" and {answer}" if answer else "")


COULD_NOT: Mapping[str, str] = {
    "probe": "read the details of {file}",
    "thumbnails": "generate a thumbnail for {file}",
    "previews": "generate a hover preview for {file}",
    "sprites": "generate a scrubber strip for {file}",
    "fingerprints": "generate fingerprints for {file}",
    "faces": "look for faces in {file}",
    "meaning": "index {file} for Smart Search",
    "watermarks": "look for a watermark on {file}",
    "identity": "tell {file} apart from other files",
}


def could_not(file: Piece, product: str, *, again: bool, by: str | None = None) -> Line:
    act = _fill(COULD_NOT.get(product, "finish a step for {file}"), {"file": said(file)})
    yet = " yet" if again else ""
    if by is not None:
        return had_sift(by, act, f"Sift couldn't{yet}")
    return said("Sift couldn't ", act, yet)


def person_refused(person: Part, file: Piece) -> Line:
    return said(person, " was marked as not in ", file)


def hidden_here(file: Piece) -> Line:
    return said("You hid ", file)


def kept_hidden(file: Piece) -> Line:
    return said("Sift kept ", file, " hidden: the file left a hidden folder")


def kept_mine(
    by: str | None,
    thing: Piece,
    box: str,
    field: str,
    mine: str | None = None,
    theirs: str | None = None,
) -> Line:
    it = with_its_kind(thing.kind, thing)
    value, over = (f", {mine},", theirs) if mine and theirs else ("", "answer")
    return _active(
        by,
        said("kept ", it, f"'s {field}{value} over {box}'s {over}"),
        said(it, f"'s {field}{value} was kept over {box}'s {over}"),
    )
