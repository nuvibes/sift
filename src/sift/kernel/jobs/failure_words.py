# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from sift.kernel.jobs.tuning import CUT
from sift.kernel.subprocess_policy import DENIED, refused_format


@dataclass(frozen=True, slots=True)
class FailureKind:
    name: str
    pattern: re.Pattern[str]
    words: str


def _kind(name: str, pattern: str, words: str) -> FailureKind:
    return FailureKind(name=name, pattern=re.compile(pattern, re.IGNORECASE), words=words)


KINDS: tuple[FailureKind, ...] = (
    _kind(
        "restarted",
        r"sift was restarted while|sift restarted before",
        "Sift restarted before this task finished.",
    ),
    _kind(
        "retired",
        r"no longer exists in this version|doesn't have this task anymore",
        "This version of Sift doesn't have this task anymore.",
    ),
    _kind(
        "stopped-answering",
        r"stopped answering partway through|lost its connection to .+ during the scan",
        "Sift lost its connection to a folder during the scan. Scan the folder again when"
        " it's back.",
    ),
    _kind(
        "folder-removed",
        r"was removed before its (?:scan|catch-up) ran|is not in library root",
        "You removed the folder from your library before Sift scanned it.",
    ),
    _kind(
        "read-stopped-answering",
        r"stopped answering during a read|reconnect to the library folder\. the task continues",
        "Waiting to reconnect to the library folder. The task continues automatically"
        " when it's back.",
    ),
    _kind(
        "library-unreachable",
        r"waiting for the library folder to answer|waiting to reconnect to the library folder",
        "Waiting to reconnect to the library folder. The scan continues automatically"
        " when it's back.",
    ),
    _kind(
        "library-unreachable-failed",
        r"the library folder did\snot answer",
        "Sift couldn't connect to the library folder. Scan it again when it's back.",
    ),
    _kind(
        "server-refused",
        (
            r"couldn't be downloaded: \S+ answered \d+|couldn't download the .+?\. \S+ "
            r"returned an error"
        ),
        "The Site refused the download. Try again later.",
    ),
    _kind(
        "connection-refused",
        r"the connection to \S+ was refused|\S+ refused the connection\. a firewall",
        "The connection was refused. A firewall, proxy or your network may be blocking it.",
    ),
    _kind(
        "name-not-found",
        (
            r"couldn't be downloaded: \S+ couldn't be found|sift couldn't find \S+\. "
            r"check your internet"
        ),
        "Sift couldn't find the download's address. Check your internet connection and"
        " whether your network blocks it.",
    ),
    _kind(
        "no-answer",
        (
            r"couldn't be downloaded: \S+ didn't answer in time|\S+ didn't respond\. "
            r"check your internet"
        ),
        "The download didn't respond. Check your internet connection, then try again.",
    ),
    _kind(
        "untrusted-date",
        r"a secure connection to \S+ couldn't be made, because its certificate isn't valid at"
        r"|couldn't connect to \S+ securely, because its security certificate isn't valid for",
        "Sift couldn't connect securely, because the date and time on the computer"
        " running Sift is wrong. Check the computer's clock.",
    ),
    _kind(
        "untrusted",
        r"a secure connection to \S+ couldn't be made|sift couldn't connect to \S+ securely",
        "Sift couldn't connect securely to download this. See the Failed list for the reason.",
    ),
    _kind(
        "proxy",
        r"the proxy didn't let the connection through|the proxy blocked the connection",
        "The proxy blocked the connection. Check your proxy settings.",
    ),
    _kind(
        "unreached",
        r"sift couldn't connect to \S+\. check (?:the|your) internet",
        "Sift couldn't connect to download this. Check your internet connection and"
        " whether a firewall blocks it.",
    ),
    _kind(
        "dropped",
        r"the connection to \S+ dropped|lost its connection to \S+\. check your internet",
        "The connection was lost. Check your internet connection, then try again.",
    ),
    _kind(
        "waiting-for-space",
        r"waiting for space\b|continues when you free up disk space",
        "The disk is full. This task continues when you free up disk space.",
    ),
    _kind(
        "database-busy",
        r"database is locked|database is busy",
        "Sift's database was busy for too long. Try again.",
    ),
    _kind(
        "took-too-long",
        r"took too long and was stopped|took too long, so sift stopped it",
        "This took too long, so Sift stopped it. The file's drive or network share may"
        " not be responding.",
    ),
    _kind(
        "disk-full",
        r"no space left on device|not enough space on the disk|\[errno 28\]|\[winerror 112\]"
        r"|database or disk is full",
        "The disk is full. Free up disk space, then try again.",
    ),
    _kind(
        "missing",
        r"filenotfounderror|no such file|cannot find the (?:file|path)|noreadablecopy"
        r"|known copies of this file|any of the \d+ copies of this file"
        r"|\[winerror [23]\]|\[errno 2\]",
        "Sift couldn't find a file it needed. Someone may have moved or deleted it, or"
        " its drive isn't connected.",
    ),
    _kind(
        "refused-write",
        r"permissionerror|access is denied|permission denied|read-only file system"
        r"|\[winerror 5\]|\[errno 13\]",
        "Sift couldn't save a file. The folder may be read-only, or another app may be"
        " using the file.",
    ),
    _kind(
        "never-started",
        r"it couldn't start(?::|,? because) a file it needs",
        "Sift couldn't start one of its tools, because a file was missing or in use. Try"
        " again. If it keeps happening, another app may be using Sift's files.",
    ),
    _kind(
        "arrived-damaged",
        r"came in damaged|download was damaged, so sift",
        "The download was damaged, so Sift deleted it. Try again.",
    ),
    _kind(
        "format-not-processed",
        rf"(?:codec \((?:{'|'.join(DENIED)})\)|\] format) not on whitelist",
        "This version of Sift doesn't support the file's format.",
    ),
    _kind(
        "unreadable",
        r"could(?: not|n't) be decoded|image data not found|invalid data found when processing input"
        r"|invalid nal unit|moov atom not found|error while decoding|invalid sbit",
        "Sift couldn't open a file. It may be incomplete or damaged.",
    ),
)

OTHERWISE = "One of Sift's tools stopped with an error. See the Failed list for details."


def kind_of(error: str) -> FailureKind | None:
    found = next((one for one in KINDS if one.pattern.search(error)), None)
    if found is None or found.name != "format-not-processed":
        return found
    return replace(found, words=format_refused(refused_format(error)))


_AN_EXCEPTION = re.compile(r"^[A-Za-z_][\w.]*: ")


def written_for_a_person(error: str) -> bool:
    if error.startswith(CUT) or not error.strip():
        return False
    return _AN_EXCEPTION.match(error) is None


_AN_ID = re.compile(r"\b[0-7][0-9A-HJKMNP-TV-Z]{25}\b")


def tools_words(error: str) -> str:
    if written_for_a_person(error):
        return error
    return _AN_ID.sub("(id)", _AN_EXCEPTION.sub("", error, count=1))


def in_plain_words(error: str) -> str:
    found = kind_of(error)
    if found is not None:
        return found.words
    return error.strip() if written_for_a_person(error) else OTHERWISE


def in_one_line(error: str) -> str:
    found = kind_of(error)
    if found is not None:
        return found.words
    lines = [line.strip() for line in error.splitlines() if line.strip()]
    last = lines[-1] if lines else OTHERWISE
    if not written_for_a_person(error) or not written_for_a_person(last):
        return OTHERWISE
    return last


VERDICT_WORDS: dict[str, str] = {
    "empty": "An empty file.",
    "unreadable": "Sift couldn't read the file.",
    "signature_not_allowed": "The file isn't a picture or a video.",
    "extension_contradicts_signature": "The file's extension doesn't match its contents.",
    "does_not_end_where_it_should": "The file is incomplete.",
    "not_decodable": "Sift couldn't open the file.",
    "format_not_processed": "This version of Sift doesn't support the file's format.",
    "animated_webp_unreadable": "Sift couldn't open the GIF.",
    "no_video_stream": "The file doesn't contain any video.",
    "pixels_exceeded": "The picture is too large to open.",
    "timed_out": (
        "Opening the file took too long. Its drive may be slow, or the computer running"
        " Sift may be busy."
    ),
    "not_described": "Sift couldn't process the file with the new Smart Search models.",
    "no_frame": ("Sift couldn't open the file. It may be incomplete or damaged."),
    "no_frame_decoded": ("Sift couldn't open the file. It may be incomplete or damaged."),
    "no_copy": "Sift couldn't open any copy of this file.",
    "changed": "The file has changed since Sift last scanned it.",
    "no_picture": "The file doesn't contain a picture Sift can open.",
}


def format_refused(name: str | None) -> str:
    if name not in DENIED.values():
        return VERDICT_WORDS["format_not_processed"]
    return f"This version of Sift doesn't support the {name} format."


_NAMED = frozenset(map(format_refused, DENIED.values()))


def why_left_out(code: str, reason: str, detected: str | None = None) -> str:
    if code == "format_not_processed":
        return reason if reason in _NAMED else format_refused(detected or refused_format(reason))
    return VERDICT_WORDS.get(code) or in_plain_words(reason)


_STAYS = frozenset({"retired", "folder-removed", "format-not-processed", "unreadable"})


def retry_helps(error: str) -> bool:
    kind = kind_of(error)
    return kind is None or kind.name not in _STAYS
