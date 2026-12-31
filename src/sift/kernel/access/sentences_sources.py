# SPDX-License-Identifier: AGPL-3.0-or-later
"""The lines for the sources Sift wrote down about a file and never read as a ledger event."""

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

# --- the sources that were written down and never read -------------------------------------------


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
    """A watermark Sift found on the picture: what it was, what it said, and what came of it.

    A Site's mark that filed something names the Site; one that filed nothing says its letters,
    since a near reading names a guessed Site. `filed` comes from the rows the filing lines are
    drawn from, so the two cannot disagree. `by` is who pressed the look.
    """
    if by is None:
        return _watermark_found(said(" on ", file), kind, text, site, username, filed=filed)
    # The press has named the file, so the answer does not name it twice.
    found = _watermark_found((), kind, text, site, username, filed=filed)
    return had_sift(by, said("look for a watermark on ", file), found)


def _watermark_found(
    on: Line, kind: object, text: object, site: Part, username: object, *, filed: bool
) -> Line:
    """The shapes of `watermark_found`, as Sift's own line; `on` is " on beach.mp4" or nothing."""
    nothing = "" if filed else " and filed nothing"
    # The words quoted off the picture close with a comma only where more is said after them.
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
    """A look for a watermark that found nothing. `by` is who pressed it, where somebody did."""
    if by is not None:
        return had_sift(by, said("look for a watermark on ", file), "Sift found none")
    return said("Sift looked for a watermark on ", file, " and found none")


def watermark_refused(file: Piece, by: str | None = None) -> Line:
    """A filing from a watermark was undone, and the refusal keeps the next sweep from redoing it.

    Not "You said the watermark was wrong": the table records no user at all. The one writer of a
    refusal is the Undo of that filing
    (`watermarks.service.take_back`), so what the row knows is the act and its reach.
    """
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
    """Where the file was downloaded from: the most useful line a downloaded file can carry. With
    the name it arrived under where this download is what brought it in, which is its arrival.

    `by` is who asked for it (`by_word`): "You" for the viewer's own paste, a user's name for an
    admin, Sift for a download nobody pressed for (or one from before that was recorded)."""
    who = by or SIFT
    tail = _as_named(arrived_as, file)
    if site and username:
        return said(who, " downloaded ", file, " from ", username, " on ", site, tail)
    return said(who, " downloaded ", file, " from ", site or "the web", tail)


#: What each kind of derivative IS, in words. `derivatives.kind` is a CHECK constraint; a kind with
#: no phrase is left out of the sentence rather than printed as the stored token.
MADE_READY: Mapping[str, str] = {
    "thumb": "a thumbnail",
    "preview": "a hover preview",
    "sprite": "a scrubber strip",
    "rendition": "a copy that plays in a browser",
    "remux": "a repacked copy",
}


def made_ready(file: Piece, kinds: Sequence[str], *, by: str | None = None) -> Line:
    """The pictures and copies Sift generates so a file can be looked at, as ONE line. `by` is who
    pressed them, where somebody did."""
    named = [MADE_READY[one] for one in kinds if one in MADE_READY]
    if by is not None:
        if named:
            return had_sift(by, said(f"generate {and_then(named)} for ", file))
        return had_sift(by, said("prepare ", file, " to play"))
    if named:
        return said(f"Sift generated {and_then(named)} for ", file)
    return said("Sift prepared ", file, " to play")


def faces_taken_off(file: Piece, count: int) -> Line:
    """Appearances deleted from the file. No user is recorded, so passive."""
    return said(
        "A face was removed from " if count == 1 else f"{many(count)} faces were removed from ",
        file,
    )


def faces_set_aside(file: Piece, count: int) -> Line:
    """Appearances discarded rather than answered (the stored verb is `set_aside`)."""
    if count == 1:
        return said("A face in ", file, " was discarded")
    return said(f"{many(count)} faces in ", file, " were discarded")


def processed(file: Piece) -> Line:
    """One sitting of a file's routine lines folded into one: its pictures, its Smart Search index, a
    look for a watermark that found none, a stash-box that had never heard of it
    (`history._one_processed_line`)."""
    return said("Sift processed ", file)


def processed_steps(count: int) -> str:
    """What "Sift processed beach.mp4" opens to, counted: "3 steps"."""
    return "1 step" if count == 1 else f"{many(count)} steps"


def read_its_meaning(file: Piece, *, by: str | None = None, again: bool = False) -> Line:
    """The model that answers a search by meaning read a file. `by` is who pressed it; `again`, a
    second set of models read the file beside the first, as a library moves to newer ones."""
    how = " again for Smart Search with the new models" if again else " for Smart Search"
    if by is not None:
        return had_sift(by, said("index ", file, how))
    return said("Sift indexed ", file, how)


def music_fingerprinted(file: Piece, *, empty: bool, by: str | None = None) -> Line:
    """Sift made the music fingerprint of a file, or had no sound to make one of: the empty
    answer is said as plainly as the full one. `by` is who pressed it."""
    if by is not None:
        asked = said("generate a music fingerprint for ", file)
        return had_sift(by, asked, "Sift couldn't read any sound" if empty else None)
    if empty:
        return said("Sift couldn't read any sound in ", file, " to fingerprint")
    return said("Sift generated a music fingerprint for ", file)


def nothing_to_fingerprint(by: str, about: Part) -> Line:
    """The read for duplicate fingerprints gave nothing to compare (every fingerprint came back
    empty), said as plainly as a full one: "Sift found nothing to fingerprint in beach.mp4"."""
    return said(by, " found nothing to fingerprint in ", about)


def details_read(file: Piece, *, by: str | None = None, again: bool = False) -> Line:
    """A file's size, length and kind read from disk after the sitting that imported it; `again`
    where the record shows an earlier read. `by` is who pressed it, where somebody did."""
    asked = said("read the details of ", file, " again" if again else None)
    return said("Sift ", asked) if by is None else had_sift(by, asked)


def fingerprinted_by(by: str, file: Piece, *, empty: bool) -> Line:
    """The fingerprints duplicates and the stash-boxes match on, made because somebody pressed them:
    the pressed form of the ledger's `scanned` line, and of its empty answer."""
    asked = said("generate fingerprints for ", file)
    return had_sift(by, asked, "Sift found nothing to fingerprint" if empty else None)


#: WHAT ACOUSTID ANSWERED, by the status its kept answer carries (`music_lookups.status`). A named
#: song is said by the song's own line where the file was given it (`song_named`); this is the line
#: for the answers that named nothing on the file. AcoustID is somebody else's service, said the
#: way a stash-box is: Sift asked, the service answered.
ACOUSTID_SAID: Mapping[str, str] = {
    "nothing": "AcoustID didn't know the Song",
    # The two answers the lookup keeps owed: a press of the task asks about the file again.
    "failed": "no answer came, so Sift will ask again",
    "refused": "AcoustID refused, so Sift will ask again",
}


def acoustid_answered(
    file: Piece, status: str, title: str | None = None, *, by: str | None = None
) -> Line:
    """AcoustID asked about a file, and what it said; `named` only where the song's own line is
    not on the file. `by` is who pressed the ask."""
    answer = ACOUSTID_SAID.get(status)
    if status == "named":
        song = (title or "").strip()
        answer = f"AcoustID named the Song {song}" if song else "AcoustID named a Song"
    if by is not None:
        return had_sift(by, said("ask AcoustID about ", file), answer)
    return said("Sift asked AcoustID about ", file, f" and {answer}" if answer else "")


#: WHAT A PASS COULD NOT DO FOR ONE FILE, by the product its verdict is filed under
#: (`file_verdicts.product`, `identity.VerdictProduct`). Each says the act in the words of the line
#: the same pass draws when it does it, so "couldn't" is the only difference between the two.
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
    """A pass gave up on a file; `again` is a verdict the pass keeps trying past, said with
    "yet". The act only: why is the wall's to say. `by` is who pressed the pass."""
    act = _fill(COULD_NOT.get(product, "finish a step for {file}"), {"file": said(file)})
    yet = " yet" if again else ""
    if by is not None:
        return had_sift(by, act, f"Sift couldn't{yet}")
    return said("Sift couldn't ", act, yet)


def person_refused(person: Part, file: Piece) -> Line:
    """Somebody said a person is not in a file, for good. No user recorded, so passive."""
    return said(person, " was marked as not in ", file)


def hidden_here(file: Piece) -> Line:
    """The viewer concealed a file: the column's line, for a hide the ledger never saw."""
    return said("You hid ", file)


def kept_hidden(file: Piece) -> Line:
    """Nobody hid the file: it left a folder that hid it, and the hide was given to the file."""
    return said("Sift kept ", file, " hidden: the file left a hidden folder")


def kept_mine(
    by: str | None,
    thing: Piece,
    box: str,
    field: str,
    mine: str | None = None,
    theirs: str | None = None,
) -> Line:
    """A stash-box disagreed about a field of `thing` and the answer was to keep what was there,
    each value as the record draws it; passive where `by` is None."""
    it = with_its_kind(thing.kind, thing)
    value, over = (f", {mine},", theirs) if mine and theirs else ("", "answer")
    return _active(
        by,
        said("kept ", it, f"'s {field}{value} over {box}'s {over}"),
        said(it, f"'s {field}{value} was kept over {box}'s {over}"),
    )
