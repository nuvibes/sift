# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from sift.kernel.access.sentences_file import copy_verb, over_its_size
from sift.kernel.access.sentences_pieces import GUEST_GROUP, SIFT, YOU, Line, _fill, said
from sift.kernel.access.sentences_who import ANSWER_OF, FROM_PASS, from_answer_of
from sift.kernel.text import non_empty_str
from sift.kernel.vocabulary import VIA_STASH


@dataclass(frozen=True, slots=True)
class Act:
    line: str
    alone: str | None = None
    counted: str = "files"
    about_kind: str | None = None
    kinded: bool = False


FEED: Mapping[str, Act] = {
    "added": Act(
        "{by} added {the subjects} to {object}", "{by} added {the subjects} to the library"
    ),
    "removed": Act("{by} removed {the object} from {subjects}", "{by} removed {the subjects}"),
    "renamed": Act("{by} renamed {the subjects} from {was}", "{by} renamed {the subjects}"),
    "named": Act("{by} named {object} on {subjects}", "{by} named {subjects}"),
    "filed": Act("{by} filed {subjects} under {object}", "{by} filed {subjects}"),
    "moved": Act("{by} moved {the subjects} to {the object}", "{by} moved {the subjects}"),
    "linked": Act("{by} linked {subjects} to {object}", "{by} linked {subjects}", counted="faces"),
    "unlinked": Act(
        "{by} removed {subjects} from {object}", "{by} removed {subjects}", counted="faces"
    ),
    "hidden": Act("{by} hid {the subjects}"),
    "revealed": Act("{by} unhid {the subjects}"),
    "shared": Act("{by} shared {the subjects} with {the object}", "{by} shared {the subjects}"),
    "unshared": Act(
        "{by} stopped sharing {the subjects} with {the object}",
        "{by} stopped sharing {the subjects}",
    ),
    "restricted": Act(
        "{by} kept {the subjects} private from {the object}", "{by} kept {the subjects} private"
    ),
    "unrestricted": Act(
        "{by} stopped keeping {the subjects} private from {the object}",
        "{by} stopped keeping {the subjects} private",
    ),
    "kept_local": Act("{by} turned off stash-box lookups for {the subjects}"),
    "allowed": Act("{by} turned on stash-box lookups for {the subjects}"),
    "kept_from_swaps": Act("{by} kept {the subjects} out of Swaps"),
    "allowed_in_swaps": Act("{by} let {the subjects} into Swaps again"),
    "merged": Act("{by} merged {subjects} into {object}", "{by} merged {subjects}"),
    "edited": Act("{by} edited {subjects}"),
    "enriched": Act(
        "{by} filled in {subjects} from {object}", "{by} filled in {subjects} from a stash-box"
    ),
    "asked": Act("{by} asked {object} about {subjects}", "{by} asked a stash-box about {subjects}"),
    "scanned": Act("{by} generated fingerprints for {subjects}"),
    "face_run": Act("{by} looked for faces in {subjects}"),
    "pressed": Act("{by} had Sift run a task on {subjects}"),
    "produced": Act("{by} created {subjects} from {object}", "{by} created {subjects}"),
    "deleted": Act("{by} deleted {subjects}", about_kind="asset"),
    "forgot": Act("{by} deleted everything in {subjects}"),
    "downloaded": Act(
        "{by} downloaded {subjects} from {object}", "{by} downloaded {subjects}", about_kind="asset"
    ),
    "download_failed": Act(
        "{by} couldn't download {subjects} from {object}",
        "{by} couldn't download {subjects}",
        about_kind="download",
    ),
    "paused": Act("{by} paused {subjects}"),
    "resumed": Act("{by} resumed {subjects}"),
    "cookies_saved": Act("{by} saved cookies for {subjects}"),
    "cookies_replaced": Act("{by} replaced the cookies for {subjects}"),
    "cookies_forgotten": Act("{by} deleted the cookies for {subjects}"),
    "canceled": Act("{by} canceled {subjects}"),
    "saved": Act("{by} saved {subjects} to a device"),
    "wall_sent": Act("{by} sent {subjects} to Theater on another device"),
    "ran": Act("{by} ran {subjects}"),
    "song_named": Act(
        "{by} named the Song {song} on {subjects} from {object}'s page",
        "{by} named the Song {song} on {subjects} from the download page",
        about_kind="asset",
    ),
    "decided": Act("{by} decided about {subjects}"),
    "swap_started": Act("{by} started a Swap"),
    "swap_ended": Act("The Swap ended"),
    "swap_waiting": Act("The Swap lost the connection and is waiting for a new token"),
    "swap_port": Act("The Swap kept the same port or was given a new one"),
    "swap_undone": Act("{by} undid a Swap"),
    "swap_asked": Act("{by} asked for a Swap of {the subjects}", kinded=True),
    "swap_withdrawn": Act(
        "{by} withdrew a request for a Swap of {the subjects}",
        "{by} withdrew a request for a Swap",
        kinded=True,
    ),
    "swap_declined": Act(
        "{by} declined a Swap of {the subjects} that {the object} asked for",
        "{by} declined a Swap that {the subjects} asked for",
        kinded=True,
    ),
    "swap_put_back": Act(
        "{by} undid the decline of a Swap of {the subjects} that {the object} asked for",
        "{by} undid the decline of a Swap that {the subjects} asked for",
        kinded=True,
    ),
    "restored": Act("{by} restored the library from {subjects}"),
    "adopted": Act("{by} created the library from {subjects}"),
    "sharing_turned_on": Act("{by} turned on network sharing on {subjects}"),
    "sharing_turned_off": Act("{by} turned off network sharing on {subjects}"),
    "start_with_windows_on": Act("{by} set Sift to start with Windows on {subjects}"),
    "start_with_windows_off": Act("{by} stopped Sift starting with Windows on {subjects}"),
    "firewall_opened": Act("{by} opened the firewall port for Sift on {subjects}"),
    "storage_moved": Act("{by} moved Sift data to another folder on {subjects}"),
    "update_started": Act("{by} started installing a newer Sift on {subjects}"),
    "library_opened": Act("{by} opened another library on {subjects}"),
    "restarted": Act("{by} restarted Sift on {subjects}"),
    "signed_in_outside": Act("{by} signed in to Sift on {subjects} from outside your network"),
    "recounted": Act("{by} re-counted your {subjects} after a correction"),
}

MACHINE_ACTS: frozenset[str] = frozenset(
    {
        "sharing_turned_on",
        "sharing_turned_off",
        "start_with_windows_on",
        "start_with_windows_off",
        "firewall_opened",
        "storage_moved",
        "update_started",
        "library_opened",
        "restarted",
        "signed_in_outside",
    }
)

_LINKED: Mapping[str, tuple[str, str]] = {
    "person": ("{by} named {object} in {subjects}", "{by} removed {object} from {subjects}"),
    "tag": (
        "{by} added {the object} to {subjects}",
        "{by} removed {the object} from {subjects}",
    ),
    "site": ("{by} filed {subjects} under {object}", "{by} removed {subjects} from {object}"),
    "collection": ("{by} added {subjects} to {object}", "{by} removed {subjects} from {object}"),
    "photo_set": ("{by} added {subjects} to {object}", "{by} removed {subjects} from {object}"),
    "song": (
        "{by} named {the object} on {subjects}",
        "{by} removed {the object} from {subjects}",
    ),
}

_LINKED_USERNAME = (
    "{by} added {the subjects} to {object}",
    "{by} removed {the subjects} from {object}",
)

_FOUND_MOVED = "{by} found {the subjects} moved or renamed outside Sift"

_SOMETHING = "{by} changed {subjects}"

TASK_TAIL: Mapping[str, str] = {word: f" {phrase}" for word, phrase in FROM_PASS.items()}

_TASK_SAID_BY_THE_ACT = frozenset(
    {
        "downloaded",
        "download_failed",
        "song_named",
        "scanned",
        "face_run",
        "ran",
        "decided",
        "enriched",
    }
)


NO_TAIL_INTO: frozenset[tuple[str, str | None]] = frozenset({("folder", "photo_set")})


_OF_A_GROUP: Mapping[str, tuple[str, str]] = {
    "added": ("{by} added {the subjects} to {the object}", "{by} created {the subjects}"),
    "renamed": ("{by} renamed {the object} to {subjects}", "{by} renamed {the subjects}"),
    "removed": ("{by} removed {the object} from {the subjects}", "{by} removed {the subjects}"),
}

_SHARED_WITH_THE_SUBJECT: Mapping[str, str] = {
    "shared": "{by} shared {the object} with {the subjects}",
    "unshared": "{by} stopped sharing {the object} with {the subjects}",
}


def act_says_its_task(verb: str, object_kind: str | None) -> bool:
    return verb in _TASK_SAID_BY_THE_ACT or (verb == "moved" and object_kind is None)


def _with_task(
    line: Line,
    by: str | None,
    verb: str,
    task: str | None,
    payload: Mapping[str, object] | None = None,
    *,
    object_kind: str | None = None,
) -> Line:
    if by != SIFT or task is None or act_says_its_task(verb, object_kind):
        return line
    if (task, object_kind) in NO_TAIL_INTO:
        return line
    box = from_answer_of((payload or {}).get(ANSWER_OF)) if task == VIA_STASH else None
    return said(line, box or TASK_TAIL.get(task, ""))


_WALL_GOES_TO: Mapping[str, str] = {"desk": "computer", "phone": "phone"}


def _wall_sent(payload: Mapping[str, object], by: str | None) -> str:
    whose = "your" if by == YOU else "a"
    device = _WALL_GOES_TO.get(non_empty_str(payload.get("to")) or "")
    line = (
        f"{{by}} sent {{subjects}} to Theater on {whose} {device}"
        if device
        else FEED["wall_sent"].line
    )
    came_from = non_empty_str(payload.get("from"))
    return f"{line}, from {came_from}" if came_from and "{" not in came_from else line


def _backup_saved(folder: object) -> str:
    where = non_empty_str(folder)
    if where and "{" not in where and "}" not in where:
        return f"{{by}} saved {{subjects}} in {where}"
    return "{by} saved {subjects} in the backup folder"


def _machine_template(verb: str, payload: Mapping[str, object]) -> str:
    version = non_empty_str(payload.get("version"))
    if verb == "update_started" and version and "{" not in version:
        return f"{{by}} started installing Sift {version} on {{subjects}}"
    library = non_empty_str(payload.get("library"))
    if verb == "library_opened" and library and "{" not in library:
        return f"{{by}} opened the library {library} on {{subjects}}"
    return FEED[verb].line


def _asked_from(payload: Mapping[str, object]) -> str:
    if payload.get("here") is True:
        return ", from the computer's own screen"
    device = non_empty_str(payload.get("from"))
    if device and "{" not in device:
        return f", from {device}"
    return ", from another computer"


def machine_line(verb: str, by: str, subjects: Line, payload: Mapping[str, object]) -> Line:
    line = _fill(_machine_template(verb, payload), {"by": said(by), "subjects": subjects})
    return said(line, _asked_from(payload))


def _template(
    verb: str,
    object_kind: str | None,
    first_kind: str | None,
    has_object: bool,
    payload: Mapping[str, object] | None = None,
    *,
    by: str | None = None,
) -> str:
    if verb == "saved" and first_kind == "backup":
        return _backup_saved((payload or {}).get("folder"))
    if verb == "saved":
        return f"{{by}} saved {{subjects}} to {'your' if by == YOU else 'a'} device"
    if verb == "wall_sent":
        return _wall_sent((payload or {}), by)
    if verb == "produced":
        held = payload or {}
        origin = " from {object}" if has_object else ""
        over = over_its_size(held.get("target_bytes"), held.get("size_bytes"))
        return f"{{by}} {copy_verb(held.get('operation'))} {{subjects}}{origin}{over}"
    if verb == "moved" and by == SIFT and not has_object:
        return _FOUND_MOVED
    if about_guests := _of_guests(verb, object_kind, first_kind, has_object):
        return about_guests
    alias = non_empty_str((payload or {}).get("alias"))
    alias = alias if alias and "{" not in alias else None
    if verb == "removed" and first_kind == "person" and not has_object and alias:
        return f"{{by}} removed the alias {alias} from {{subjects}}"
    if verb in ("linked", "unlinked") and (
        linked := _linked_template(verb, object_kind, first_kind, has_object)
    ):
        return linked
    act = FEED.get(verb)
    if act is None:
        return _SOMETHING
    return act.line if has_object or act.alone is None else act.alone


def _of_guests(
    verb: str, object_kind: str | None, first_kind: str | None, has_object: bool
) -> str | None:
    if object_kind == "grant" and has_object:
        return _SHARED_WITH_THE_SUBJECT.get(verb)
    if verb == "added" and first_kind == "login" and not has_object:
        return "{by} added {the subjects}"
    if GUEST_GROUP in (object_kind, first_kind) and verb in _OF_A_GROUP:
        with_one, alone = _OF_A_GROUP[verb]
        return with_one if has_object else alone
    return None


def _linked_template(
    verb: str,
    object_kind: str | None,
    first_kind: str | None,
    has_object: bool,
) -> str | None:
    pair = (
        _LINKED_USERNAME
        if object_kind == "person" and first_kind == "username"
        else _LINKED.get(object_kind or "")
    )
    if pair is not None and has_object:
        return pair[0] if verb == "linked" else pair[1]
    return None


def payload_of(stored: str | None) -> Mapping[str, object]:
    import json

    if not stored:
        return {}
    try:
        held = json.loads(stored)
    except ValueError:
        return {}
    if isinstance(held, list):
        return {one: 1 for one in held if isinstance(one, str)}
    return held if isinstance(held, Mapping) else {}
