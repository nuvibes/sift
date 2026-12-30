# SPDX-License-Identifier: AGPL-3.0-or-later
"""The lines a file's own thread says: where it came from, what was put on it, and what was asked about it."""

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

# --- a file's own thread -------------------------------------------------------------------------


def added(
    file: Piece,
    original_filename: object,
    arrived_in: str | None = None,
    shown: str | None = None,
    folder_id: str | None = None,
) -> Line:
    """The arrival: under the name the file arrived with, where the file has another now, and from
    the folder it was found in, where known."""
    where: Part = said(" from ", folder_of(arrived_in, shown, folder_id)) if arrived_in else None
    return said("Sift added ", file, " to the library", _as_named(original_filename, file), where)


def _as_named(name: object, file: Piece) -> str:
    """ " as IMG_0042.mp4": the name a file came with, said only where it is called something else."""
    return f" as {name}" if name and str(name) != file.text else ""


def moved_into(to_rel_path: str) -> str:
    """The folder a move landed in: the path's folder, or the top where there is none."""
    if "/" not in to_rel_path:
        return THE_TOP
    return to_rel_path.rsplit("/", 1)[0] or THE_TOP


def folder_of(to_rel_path: str, shown: str | None = None, folder_id: str | None = None) -> Part:
    """The folder a move landed in, as a way there, or plain words for the top of the library.

    `shown` is that folder as the reader may be told it (`kernel.where.folder_said`): where it
    differs, part of the way is one they may not see, so it is said as those words and not linked.
    `folder_id` is the folder's id where it is still here: the link is by its id, and a folder
    that has gone is said in words.
    """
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
    """Where a file went. See `folder_of` for `shown` and `folder_id`; `top` is the library folder
    itself, named for a move to its top where the reader may see it."""
    where: Part = folder_of(to_rel_path, shown, folder_id)
    if top is not None and where == THE_TOP:
        where = top
    return _active(by, said("moved ", file, " to ", where), said(file, " was moved to ", where))


#: The `file_moves.reason` of a rename that took a download tool's id out of a file's name.
RENAMED_FOR_TOOL_ID = "download_tool_id"

#: Why Sift renamed a file on its own, by the word `file_moves.reason` stores. A person's rename
#: needs no reason given; a word this build has no phrase for says nothing rather than the token.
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
    """What a file was called, what the rename called it, and why, where Sift recorded a reason:
    "You renamed a.mp4 to b.mp4". Both names are the move's own record (`file_moves`); a move with
    no old name, or the same one twice, says the file as it is called now."""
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
    """What each file a batch renamed was called before, by its id, as the batch's receipt keeps
    it; empty on a receipt from before the names were kept."""
    kept = payload.get("was")
    if not isinstance(kept, Mapping):
        return {}
    return {str(key): name for key, name in kept.items() if isinstance(name, str) and name}


def undone(act: Line) -> Line:
    """An act that was taken back, said whole: "Undone: You moved beach.mp4 to Beach". Who took it
    back is recorded nowhere, so nobody is named for that."""
    return said("Undone: ", act)


def named_sentence(
    by: str | None,
    source: str | None,
    who: Sequence[Piece] | str,
    file: Piece,
    count: int = 1,
    folder: Piece | None = None,
) -> Line:
    """One naming on a file, or a whole press of them said once. `by` None is a NULL source, said in
    the passive; the task that read the name is said at the back, or the folder where known."""
    if by is None:
        return said(who, f" {_were(count)} named in ", file)
    if folder is not None:
        # The folder itself, never "a folder name", where the caller knows which.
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
    """One tagging on a file, or a whole press of them: "Sift added the tag beach to beach.mp4".

    "Added", the verb table's word for a thing joining a file; the tag is named "the tag" so a name
    that is not an obvious tag still reads as one.
    """
    tail = "" if source in _BOX_WORDS else from_pass(source)
    what = said("the tag ", tag) if count == 1 else said(tag)
    if by is None:
        return capitalized(said(what, f" {_were(count)} added to ", file))
    return said(by, " added ", what, " to ", file, tail)


def _filed_where(username: Part, site: Part) -> Line:
    """ "harlowquin on Studio", "Studio" or "harlowquin": whatever the filing can name."""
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
    """Where a file was filed: under which username on which Site, and which task decided it.

    The empty username is the library's way of writing "from this Site, poster unknown", so it never
    becomes part of a sentence. A Site can be gone (`usernames.site_id` is `ON DELETE SET NULL`).
    """
    where = _filed_where(username, site)
    tail = "" if source in _BOX_WORDS else from_pass(source)
    return _active(
        by,
        said("filed ", file, " under ", where, tail),
        said(file, " was filed under ", where),
    )


def _as_asked(pressed: bool | None, by: str | None = None) -> str:
    """Whether somebody pressed it, said in words at the end of a box's line, or nothing.

    Silence on an older row is the honest drawing: every match applied before this was recorded
    says nothing about who set it going. Words, not a dash before "by hand": no dash bolts a second
    fact onto the line. `by` is who pressed, as this viewer is told it (`by_word`); where no record
    says who, nobody is named.
    """
    if pressed is None:
        return ""
    if not pressed:
        return " automatically"
    if by is None:
        return " by hand"
    who = "you" if by == YOU else "another user" if by == ANOTHER_USER else by
    return f" when {who} applied the answer"


#: HOW SURE A STASH-BOX MATCH WAS, by the grade Sift stored beside it (`asset_stash_box_matches`):
#: its own reading of the evidence, never the box's.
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
    """A stash-box recognized a file, how sure the match was, and what it wrote, counted.

    `wrote` is the phrases the fold counted, or the run's fields; None is a match from before that
    was recorded, empty a run with nothing to write. `grade` is the match's (`MATCH_GRADES`).
    """
    sure = MATCH_GRADES.get(grade or "", "")
    if wrote is None:
        did = said(" before Sift recorded what a match writes")
    elif not wrote:
        did = said(f" and changed nothing{_as_asked(pressed)}")
    else:
        did = said(" and wrote ", listed([said(one) for one in wrote], None), _as_asked(pressed))
    return said(f"{box} recognized ", file, sure, did)


def open_on(box: str) -> str:
    """The words of the way to a stash-box's own page for what a line is about: "Open on StashDB"."""
    return f"Open on {box}"


def asked_and_found_nothing(box: str, file: Piece, asks: int = 1, *, by: str | None = None) -> Line:
    """A stash-box was asked about a file and had never heard of it: how often, where more.
    `by` is who pressed the last ask, where somebody did (`had_sift`)."""
    if by is not None:
        if asks > 1:
            again = said(f"ask {box} about ", file, " again")
            return had_sift(by, again, f"nothing matched in {many(asks)} asks")
        return had_sift(by, said(f"ask {box} about ", file), "nothing matched")
    often = f" {many(asks)} times" if asks > 1 else ""
    return said(f"Sift asked {box} about ", file, f"{often} and nothing matched")


def asked_and_waiting(box: str, file: Piece, *, by: str | None = None) -> Line:
    """A stash-box was asked about a file and matched it, and nobody has answered the match yet:
    the third answer an ask can have, beside a match applied and nothing matched. `by` is who
    pressed the ask, where somebody did."""
    if by is not None:
        asked = said(f"ask {box} about ", file)
        return had_sift(by, asked, "the match is waiting to be checked")
    return said(f"Sift asked {box} about ", file, " and the match is waiting to be checked")


@dataclass(frozen=True, slots=True)
class Refusals:
    """Why a look for faces refused the ones it found, told apart. Each None where the scan
    predates it, which is "not known" and words as the plainer line.

    `largest` is the long side, in the file's own pixels, of the biggest face refused for size;
    the others split the closer look's refusals by the reason it gave.
    """

    largest: int | None = None
    blurred: int | None = None
    turned: int | None = None
    edge: int | None = None


def _refused_because(small: int | None, closer: int | None, why: Refusals) -> list[str]:
    """The reasons, in the words the line says them: size first, then the closer look's."""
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
    """What a look for faces came to: WHO it found, with a way to each, or why it found nobody.

    `by` is who pressed the look (`had_sift`). `seen` is the people found and the unnamed faces as
    one phrase; the count is the fallback. `small`, `closer` and `why` say which reason a look that
    found nobody had; the one number said is the size of the biggest face too small.
    """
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
    """ ", 92% sure", ", between 84% and 92% sure", or nothing where no figure is stored."""
    known = sorted(round(one * 100) for one in sures if one is not None)
    if not known:
        return ""
    if known[0] == known[-1]:
        return f", {known[0]}% sure"
    return f", between {known[0]}% and {known[-1]}% sure"


def recognized_face(
    person: Part, file: Part, sures: Sequence[float | None] = (), *, count: int | None = None
) -> Line:
    """ONE face match, said the same on every screen that draws it: "Sift recognized Ada Lumen in
    image.png, 75% sure". Several appearances of one person are one act and say how many."""
    appearances = len(sures) if count is None else count
    if appearances > 1:
        return said(
            f"Sift recognized {many(appearances)} faces in ", file, " as ", person, how_sure(sures)
        )
    return said("Sift recognized ", person, " in ", file, how_sure(sures))


def recognized_in_files(person: Part, files: Part, sures: Sequence[float | None] = ()) -> Line:
    """One run's matches of one person: "Sift recognized Ada Lumen in 37 files, between 58% and
    78% sure"."""
    return said("Sift recognized ", person, " in ", files, how_sure(sures))


def matched_sentence(name: str, file: str, sures: Sequence[float | None]) -> str:
    """The face-match line as words, for the receipt a scan titles with it."""
    return text_of(recognized_face(name, file, sures))


def agreed_to_be(person: Part, file: Piece) -> Line:
    """Somebody confirmed a face as a person. The table records no user, so it is passive."""
    return said("A face in ", file, " was confirmed as ", person)


def refused_as(person: Part, file: Piece) -> Line:
    """Somebody said a face is not a person. Passive, for the same reason."""
    return said("A face in ", file, " was marked as not ", person)


#: WHICH VERB MADE A COPY, in the word the person pressed, lower case because the actor comes first.
#: `produced_files.operation` is read straight back out; a word this build has no verb for says
#: "created", which is true of every copy.
COPY_VERBS: Mapping[str, str] = {
    "trim": "trimmed",
    "clip": "clipped",
    "gif": "animated",
    "compress": "compressed",
    "crop": "cropped",
    "resize": "resized",
    "rotate": "rotated",
}

#: The verb for a copy whose operation has no word of its own.
CREATED = "created"


def copy_verb(operation: object) -> str:
    """The verb for one produced row, or `created` where there is no better word."""
    return COPY_VERBS.get(str(operation), CREATED)


def over_its_size(asked: object, reached: object) -> str:
    """The end of a copy's line where the copy came out over the size asked for; "" where not."""
    if not isinstance(asked, int) or not isinstance(reached, int) or reached <= asked:
        return ""
    target, weighs = size_said(asked), size_said(reached)
    return f", slightly over {target}" if weighs == target else f", at {weighs} instead of {target}"


def copied_from(by: str | None, operation: object, file: Piece, source: Piece | None) -> Line:
    """What a file was made out of: "You trimmed beach-cut.mp4 from beach.mp4"."""
    verb = copy_verb(operation)
    origin: Part = source if source is not None else "another file"
    return _active(
        by,
        said(f"{verb} ", file, " from ", origin),
        said(file, f" was {verb} from ", origin),
    )


def copied_into(by: str | None, operation: object, file: Piece, made: Piece) -> Line:
    """What was made out of a file: "You trimmed beach.mp4 into beach-cut.mp4"."""
    verb = copy_verb(operation)
    if verb == CREATED:
        # "created beach.mp4 into X" is not a sentence: a copy nothing has a verb for is said
        # the other way round.
        return copied_from(by, operation, made, file)
    return _active(
        by, said(f"{verb} ", file, " into ", made), said(file, f" was {verb} into ", made)
    )


def kept_private(guest: Part, what: Part) -> Line:
    """Nobody restricted the file: it left a folder that was, and the restrict
    was given to the file."""
    return said(
        "Sift kept ",
        what,
        " private from guest ",
        guest,
        ": the file left a folder kept private from guest ",
        guest,
    )


def shared_with(
    by: str | None, guest: Part, what: Part, *, share: bool = True, group: bool = False
) -> Line:
    """A thing was shared with a guest or a group of them, or kept private from one. `acl_grants`
    records who a grant is FOR and never who wrote it, so the line is passive; the guest is never
    the actor."""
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
    """What a receipt is titled when an attribution was carried onto a file from a copy of it: a
    stored title, so the file it came from is named and not linked."""
    if person is not None:
        return f"Sift named {person} in {file}, carried from {from_name}"
    where = text_of(_filed_where(username or "", None if site is None else str(site)))
    return f"Sift filed {file} under {where}, carried from {from_name}"
