# SPDX-License-Identifier: AGPL-3.0-or-later
"""The file-name pass's decisions and a Yes on a folder, worded when they are shown.

See `kernel.workbench.Recorded` for the rule: each line is worded from the payload's kind, ids and
counts and the ledger's own verb, object and pass. An older filing kept its Site only in the title,
which is read back strictly from the formats the writer used (`_FILED_ON`).
"""

from __future__ import annotations

import re
from typing import Any

from sift.kernel.access.sentences import plural
from sift.kernel.text import non_empty_str
from sift.kernel.vocabulary import VIA_FILENAME, VIA_METADATA
from sift.kernel.workbench import DOER, Named, Piece, Recorded, Worded
from sift.slices.suggestions.service_base import SILENT, TAKEN_BACK

#: "Sift added the file to <username> on <Site> from the file's name" and the ID-carrying shapes,
#: with the two older openings.
_FILED_ON = re.compile(
    r"(?:Sift added the file to|Sift filed it under|Filed under) (?P<name>\S+) on (?P<site>.+?)"
    r"(?: from the file's (?:own )?name|(?::|, because) the file's name carries ID .+)"
)

#: What each folder decision did, and which way: Sift adding, or somebody taking back.
_FILED = {SILENT: ("added", "to"), TAKEN_BACK: ("removed", "from")}

#: How the pass read the username, by the pass that filed it.
_FROM: dict[str, tuple[str, str]] = {
    VIA_FILENAME: ("the file name", "the file names"),
    VIA_METADATA: ("the photo details", "the photo details"),
}


def filenames_said(recorded: Recorded) -> Worded | None:
    """One of the pass's three decisions, or a person's No on a whole username, as the act it
    was. None where it recorded too little."""
    held = recorded.held()
    kind = held.get("kind")
    if kind == "filed":
        return _filed(recorded, held)
    if kind == "post_set":
        return _post_set(recorded, held)
    if kind == "numbered":
        return _numbered(held)
    if kind == "declined":
        return _declined(recorded, held)
    return None


def folders_said(recorded: Recorded) -> Worded | None:
    """An answer on a folder, as the act it was: who added how many files to whom, from which
    folder, with what else the press wrote said underneath. An older Yes that named a Site kept only
    the name, which is said as words."""
    held = recorded.held()
    written = held.get("written")
    if held.get("kind") == "ignored":
        return _discarded(recorded, held)
    if held.get("kind") != "confirmed" or not isinstance(written, dict):
        return None
    folder_id = _first_folder(written, recorded)
    if folder_id is None:
        return None
    files = len(_rows(written, "attributed")) or len(_rows(written, "filed"))
    whom = _answered_as(recorded, held, written)
    if whom is None:
        return None
    count = "1 file" if files == 1 else f"{files:,} files"
    said = (
        DOER,
        f" added {count} in ",
        Named(kind="folder", id=folder_id, kind_said=True),
        " to ",
        whom,
    )
    return Worded(said=said, more=_confirmed_more(written))


def _answered_as(recorded: Recorded, held: dict[str, Any], written: dict[str, Any]) -> Piece | None:
    """Who or what a Yes said a folder is: the ledger's object, the one username the files were
    added to, or the name an older title kept."""
    if recorded.object_kind in ("person", "site", "username") and recorded.object_id:
        return Named(
            kind=recorded.object_kind, id=recorded.object_id, recorded=recorded.object_name
        )
    proposed = non_empty_str(held.get("proposed")) or recorded.title.rpartition(": ")[0].strip()
    usernames = {str(row[1]) for row in _rows(written, "filed") if len(row) == 2}
    if len(usernames) == 1 and not _rows(written, "attributed"):
        return Named(kind="username", id=next(iter(usernames)), recorded=proposed or None)
    return proposed or None


def _discarded(recorded: Recorded, held: dict[str, Any]) -> Worded | None:
    """A No on a folder: who said the name is nobody's, and which folder was asked about."""
    folder = next((one.id for one in recorded.subjects if one.kind == "folder" and one.id), None)
    proposed = (
        non_empty_str(held.get("proposed")) or recorded.title.removesuffix(" discarded").strip()
    )
    if folder is None or not proposed:
        return None
    return Worded(
        said=(
            DOER,
            f" discarded the name {proposed} for ",
            Named("folder", folder, kind_said=True),
        ),
        more=(recorded.detail,) if recorded.detail else (),
    )


def filed_said(recorded: Recorded) -> Worded | None:
    """A folder Sift added to a person without asking, or one taken back or put right: who, how
    many files, which folder and whose."""
    held = recorded.held()
    kind = held.get("kind")
    folder_id = non_empty_str(held.get("folder_id"))
    person_id = non_empty_str(held.get("person_id"))
    files = held.get("assets")
    if kind not in _FILED or folder_id is None or person_id is None:
        return None
    count = len(files) if isinstance(files, list) else 0
    verb, way = _FILED[kind]
    what = "" if not count else f"{plural(count, 'file', 'files')} in "
    # Its kind is said with a name only: a deleted folder is already "a folder that was deleted".
    folder = Named(kind="folder", id=folder_id, kind_said=True)
    person = Named(kind="person", id=person_id, recorded=recorded.object_name)
    return Worded(said=(DOER, f" {verb} {what}", folder, f" {way} ", person))


def _rows(written: dict[str, Any], key: str) -> list[Any]:
    rows = written.get(key)
    return rows if isinstance(rows, list) else []


def _first_folder(written: dict[str, Any], recorded: Recorded) -> str | None:
    """The folder the question was about: the first standing answer the Yes wrote, else the first
    folder the receipt names."""
    for pair in _rows(written, "remembered"):
        if isinstance(pair, list) and pair and isinstance(pair[0], str) and pair[0]:
            return pair[0]
    return next((one.id for one in recorded.subjects if one.kind == "folder" and one.id), None)


def _confirmed_more(written: dict[str, Any]) -> tuple[Piece, ...]:
    """What else the Yes wrote, as the one line under it, or nothing."""
    parts: list[str] = []
    faces = len(_rows(written, "faces"))
    if faces:
        parts.append("1 face named" if faces == 1 else f"{faces:,} faces named")
    if _rows(written, "created_people"):
        parts.append("a new person added")
    if written.get("alias"):
        parts.append("the folder's spelling saved as an alias")
    if written.get("username_linked"):
        parts.append("the username linked")
    namesakes = len(_rows(written, "namesakes"))
    if namesakes:
        others = "1 other folder" if namesakes == 1 else f"{namesakes:,} other folders"
        parts.append(f"{others} with the same name answered too")
    if not parts:
        return ()
    said = ", ".join(parts)
    return (said[:1].upper() + said[1:] + ".",)


def _filed(recorded: Recorded, held: dict[str, Any]) -> Worded | None:
    username_id = held.get("username_id")
    if not isinstance(username_id, str) or not username_id:
        return None
    shape = _FILED_ON.fullmatch(recorded.title.strip())
    name = (
        recorded.object_name
        or non_empty_str(held.get("name"))
        or (shape["name"] if shape else None)
    )
    site = non_empty_str(held.get("site")) or (shape["site"] if shape else None)
    username = Named(kind="username", id=username_id, recorded=name, on_site=site)
    # The pass that filed it: the ledger's own word since the pass said it, and the title's
    # phrase before that: every title this writer wrote said "from the file's name".
    how = _FROM.get(recorded.actor_id or "") or (_FROM[VIA_FILENAME] if shape else None)
    because: tuple[Piece, ...] = ()
    number = non_empty_str(held.get("number"))
    if number is not None:
        because = (f" with ID {number}",)
    if recorded.run > 1:
        said: tuple[Piece, ...] = (DOER, f" added {recorded.run:,} files to ", username)
        return Worded(said=(*said, f" from {how[1]}") if how else said)
    files = [one for one in recorded.subjects if one.kind == "asset"]
    assets = held.get("assets")
    asset_id = (
        files[0].id if files else (assets[0] if isinstance(assets, list) and assets else None)
    )
    if not isinstance(asset_id, str):
        return None
    what = Named(kind="asset", id=asset_id, recorded=files[0].name if files else None)
    said = (DOER, " added ", what, " to ", username)
    return Worded(said=(*said, f" from {how[0]}", *because) if how else said)


def _declined(recorded: Recorded, held: dict[str, Any]) -> Worded | None:
    """A person's No on a whole username: every file its names filed there taken back in one go."""
    username_id = non_empty_str(held.get("username_id"))
    files = held.get("files")
    if username_id is None or not isinstance(files, list) or not files:
        return None
    name = recorded.object_name or non_empty_str(held.get("name"))
    username = Named(
        kind="username", id=username_id, recorded=name, on_site=non_empty_str(held.get("site"))
    )
    count = "1 file" if len(files) == 1 else f"{len(files):,} files"
    return Worded(said=(DOER, f" removed {count} from ", username))


def _post_set(recorded: Recorded, held: dict[str, Any]) -> Worded | None:
    photo_set_id = non_empty_str(held.get("photo_set_id"))
    assets = held.get("assets")
    if photo_set_id is None or not isinstance(assets, list) or not assets:
        return None
    called = next(
        (
            one.name
            for one in recorded.subjects
            if one.kind == "photo_set" and one.id == photo_set_id
        ),
        None,
    )
    photos = "1 photo" if len(assets) == 1 else f"{len(assets):,} photos"
    return Worded(
        said=(
            DOER,
            " created ",
            Named(kind="photo_set", id=photo_set_id, recorded=called, kind_said=True),
            f" from {photos} posted together",
        )
    )


def _numbered(held: dict[str, Any]) -> Worded | None:
    username_id = non_empty_str(held.get("username_id"))
    number = non_empty_str(held.get("number"))
    # The old key on receipts written before the Site was called a Site; `site` since.
    site = non_empty_str(held.get("site")) or non_empty_str(held.get("platform"))
    agreed = held.get("agreed")
    if username_id is None or number is None or site is None or not isinstance(agreed, int):
        return None
    photos = "1 photo" if agreed == 1 else f"{agreed:,} photos"
    return Worded(
        said=(
            DOER,
            f" matched {site} ID {number} to ",
            Named(kind="username", id=username_id, recorded=non_empty_str(held.get("name"))),
            f" from the details of {photos}",
        )
    )
