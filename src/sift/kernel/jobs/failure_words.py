# SPDX-License-Identifier: AGPL-3.0-or-later
"""Why a job failed, in words a person can act on, keyed by the kind of failure.

A job's stored error is the tool's own text ("FFmpegError: ffmpeg.exe failed: [webp @ 0x...] image
data not found"), which is what somebody chasing the fault needs and nobody else can read. So a
screen that says why a run failed in passing (a hover on Activity, a task's row) says the words
here, and the Failed list keeps the stored text on the job's own row.

The kinds are the failures a person can do something about or should know the shape of: a file
that could not be read, a file that was not there, a write that was refused, a full disk, and
Sift's own interruptions. Everything else says that the tool failed and where its words are,
rather than guessing: a sentence that names the wrong cause is worse than one that names none.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from sift.kernel.jobs.tuning import CUT
from sift.kernel.subprocess_policy import DENIED, refused_format


@dataclass(frozen=True, slots=True)
class FailureKind:
    """One kind of failure: a stable name, what recognises it, and what a person reads."""

    #: Short and stable, for a test and a search; never shown.
    name: str
    #: Matched against the error text, case folded.
    pattern: re.Pattern[str]
    #: The whole of what a person reads, one or two sentences.
    words: str


def _kind(name: str, pattern: str, words: str) -> FailureKind:
    return FailureKind(name=name, pattern=re.compile(pattern, re.IGNORECASE), words=words)


#: In the order they are tried: the first that matches names the failure. Sift's own sentences
#: first, then a missing file before an unreadable one, because a decoder handed a path that is
#: not there reports it as a failure to read.
KINDS: tuple[FailureKind, ...] = (
    _kind(
        "restarted",
        r"sift was restarted while",
        "Sift was restarted while it was running, so it stopped partway.",
    ),
    _kind(
        "retired",
        r"no longer exists in this version",
        "This kind of work no longer exists in this version of Sift.",
    ),
    _kind(
        "stopped-answering",
        r"stopped answering partway through",
        "A folder stopped answering partway through the scan. Scan it again once it's back.",
    ),
    # As a scan failed over it before a removed folder ended one quietly.
    _kind(
        "folder-removed",
        r"was removed before its (?:scan|catch-up) ran|is not in library root",
        "The folder was removed from the library before Sift scanned the folder.",
    ),
    # A read given up on (`lanes.StoppedAnswering`), ahead of the walk's own wait below.
    _kind(
        "read-stopped-answering",
        r"stopped answering during a read",
        "Waiting for the library folder to answer. Nothing was marked missing or unreadable, and "
        "it carries on once it's back.",
    ),
    _kind(
        "library-unreachable",
        r"waiting for the library folder to answer",
        "Waiting for the library folder to answer. Nothing was changed, and the scan carries on once "
        "it's back.",
    ),
    # The same, as a failed row written before the walk waited for its folder says it.
    _kind(
        "library-unreachable-failed",
        r"the library folder did\snot answer",
        "The library folder didn't answer, so nothing was changed. Scan it again once it's back.",
    ),
    # A download's failures, in the words `kernel.fetch` and the model store write. Ahead of the
    # tools' words, because the HTTP client's own text follows each sentence.
    _kind(
        "server-refused",
        r"couldn't be downloaded: \S+ answered \d+",
        "The download was refused at its source. Try again later.",
    ),
    _kind(
        "connection-refused",
        r"the connection to \S+ was refused",
        "The connection was refused. A firewall, a proxy or the network may be blocking it.",
    ),
    _kind(
        "name-not-found",
        r"couldn't be downloaded: \S+ couldn't be found",
        "The download's address couldn't be found. Check the internet connection, and whether the "
        "network blocks it.",
    ),
    _kind(
        "no-answer",
        r"couldn't be downloaded: \S+ didn't answer in time",
        "The download didn't answer in time. Check the internet connection, then run it again.",
    ),
    _kind(
        "untrusted-date",
        r"a secure connection to \S+ couldn't be made, because its certificate isn't valid at",
        "A secure connection couldn't be made, because the certificate isn't valid at the date "
        "and time on the computer running Sift. Check its clock.",
    ),
    _kind(
        "untrusted",
        r"a secure connection to \S+ couldn't be made",
        "A secure connection for the download couldn't be made. The Failed list shows why.",
    ),
    _kind(
        "proxy",
        r"the proxy didn't let the connection through",
        "The proxy didn't let the connection through. Check the system's proxy settings.",
    ),
    _kind(
        "unreached",
        r"sift couldn't connect to",
        "Sift couldn't connect for the download. Check the internet connection, and whether a "
        "firewall blocks it.",
    ),
    _kind(
        "dropped",
        r"the connection to \S+ dropped",
        "The connection dropped partway. Check the internet connection, then run it again.",
    ),
    _kind(
        "waiting-for-space",
        r"waiting for space\b",
        "It's waiting for space, because the disk is full. Free some space and it continues.",
    ),
    _kind(
        "database-busy",
        r"database is locked|database is busy",
        "Sift's database was busy with other work for too long. Run it again.",
    ),
    _kind(
        "took-too-long",
        r"took too long and was stopped",
        "A tool took too long and was stopped. The drive or share the file is on may have "
        "stopped answering.",
    ),
    _kind(
        "disk-full",
        r"no space left on device|not enough space on the disk|\[errno 28\]|\[winerror 112\]"
        r"|database or disk is full",
        "The disk ran out of room. Free some space, then run it again.",
    ),
    _kind(
        "missing",
        r"filenotfounderror|no such file|cannot find the (?:file|path)|noreadablecopy"
        r"|known copies of this file"
        r"|\[winerror [23]\]|\[errno 2\]",
        "A file it needed wasn't there. It may have been moved or deleted, or its drive isn't "
        "connected.",
    ),
    _kind(
        "refused-write",
        r"permissionerror|access is denied|permission denied|read-only file system"
        r"|\[winerror 5\]|\[errno 13\]",
        "Sift wasn't allowed to write a file. The folder may be read-only, or another program "
        "may be holding the file.",
    ),
    _kind(
        "never-started",
        r"it couldn't start(?::|,? because) a file it needs",
        "A tool Sift runs couldn't start, because a file it needs was in use or missing. Run it "
        "again, and if it keeps happening, another program may be holding Sift's files.",
    ),
    _kind(
        "arrived-damaged",
        r"came in damaged",
        "The download came in damaged, so it was removed. Run it again to download it afresh.",
    ),
    _kind(
        "format-not-processed",
        rf"(?:codec \((?:{'|'.join(DENIED)})\)|\] format) not on whitelist",
        "This version of Sift doesn't process the file's format.",
    ),
    _kind(
        "unreadable",
        r"could(?: not|n't) be decoded|image data not found|invalid data found when processing input"
        r"|invalid nal unit|moov atom not found|error while decoding|invalid sbit",
        "A file couldn't be read. It may be damaged or only partly downloaded.",
    ),
)

#: What every other failure says: that the tool stopped, and where its own words are.
OTHERWISE = "The tool it ran stopped with an error of its own, which the Failed list shows."


def kind_of(error: str) -> FailureKind | None:
    """The kind this stored error is, or None for one no kind recognises."""
    found = next((one for one in KINDS if one.pattern.search(error)), None)
    if found is None or found.name != "format-not-processed":
        return found
    return replace(found, words=format_refused(refused_format(error)))


#: How an error that is an exception's text was stored: its kind's name first (`worker_pool`).
_AN_EXCEPTION = re.compile(r"^[A-Za-z_][\w.]*: ")


def written_for_a_person(error: str) -> bool:
    """Whether a stored error is the sentence a handler gave up with (`JobFailedPermanently`),
    stored as written, rather than an exception's or a tool's text, stored under its kind's name:
    one whose start was cut (`queue_rows._for_the_record`) was longer than any sentence."""
    if error.startswith(CUT) or not error.strip():
        return False
    return _AN_EXCEPTION.match(error) is None


#: One of Sift's own ids: 26 letters and digits a person can do nothing with.
_AN_ID = re.compile(r"\b[0-7][0-9A-HJKMNP-TV-Z]{25}\b")


def tools_words(error: str) -> str:
    """A stored error as its row shows it in full: a handler's sentence as written, and a tool's or
    an exception's own text without the name it is stored under or any id of Sift's."""
    if written_for_a_person(error):
        return error
    return _AN_ID.sub("(id)", _AN_EXCEPTION.sub("", error, count=1))


def in_plain_words(error: str) -> str:
    """What a person reads about this stored error, in place of the error itself: the kind's
    words, else a handler's own sentence as it was written, else that the tool failed."""
    found = kind_of(error)
    if found is not None:
        return found.words
    return error.strip() if written_for_a_person(error) else OTHERWISE


#: The longest a row's one line of failure runs before it is cut, in characters.
ONE_LINE = 240


def in_one_line(error: str) -> str:
    """Why a row failed, in one line: the kind's words where Sift knows the kind, else the last line
    of what was written for a person or by a tool, where tools put the reason. Never an exception's
    text, stored under its class's name."""
    found = kind_of(error)
    if found is not None:
        return found.words
    lines = [line.strip() for line in error.splitlines() if line.strip()]
    last = lines[-1] if lines else OTHERWISE
    if not written_for_a_person(error) or not written_for_a_person(last):
        return OTHERWISE
    return last if len(last) <= ONE_LINE else last[: ONE_LINE - 3] + "..."


#: WHY A PRODUCT GAVE UP ON ONE FILE, by the code its standing verdict carries (`file_verdicts`).
#:
#: A verdict's stored reason is written by whoever gave up, and it is not always words a person
#: can read: the picture pass stores the decoder's own refusal ("this file could not be decoded
#: (... Invalid NAL unit size ...)"). The CODE is the stable half, so a file's line on a wall is
#: said from it, one sentence, short enough to stand under a tile.
#:
#: THE GATE'S REASONS SAY WHAT THE REFUSAL LIST SAYS. The codes from `ingress.Reason` are the same
#: decisions the Refused files list in Settings explains (`refused.svelte.ts`), made by the same
#: gate, so the two say them in the same words: a reader meeting two sentences for one refusal
#: would reasonably think they were two problems. `tests/gates/test_one_name_per_filter.py` holds
#: the two copies to each other.
#:
#: The rest are the codes the passes that give up write themselves: the picture pass's `no_frame`,
#: the face and meaning passes' `no_frame_decoded` and `no_copy`, the watermark read's
#: `no_picture`. `test_failure_words.py` holds every code a pass writes to a line here.
VERDICT_WORDS: dict[str, str] = {
    "empty": "An empty file.",
    "unreadable": "Sift couldn't read the file.",
    "signature_not_allowed": "The file isn't a picture or a video.",
    "extension_contradicts_signature": "The name and the contents disagree.",
    "does_not_end_where_it_should": "The file ends early, so it may be only partly downloaded.",
    "not_decodable": "The file wouldn't open.",
    "format_not_processed": "This version of Sift doesn't process the file's format.",
    "animated_webp_unreadable": "Sift couldn't read the GIF.",
    "no_video_stream": "The file has no video in it.",
    "pixels_exceeded": "The picture is too large to open safely.",
    # Not on the refusal list: a stalled share is never a refusal of the file, so the scan does not
    # remember one (see `ingress.TRANSIENT_REASONS`). Said here because a pass can still record it.
    "timed_out": "The file's drive didn't answer in time.",
    "not_described": "Sift couldn't describe the file with the new Smart Search models.",
    "no_frame": (
        "Sift couldn't decode any frame of the file. The file may be damaged or only partly "
        "downloaded."
    ),
    "no_frame_decoded": (
        "Sift couldn't decode any moment of the file. The file may be damaged or only partly "
        "downloaded."
    ),
    "no_copy": "No copy of this file could be read.",
    "no_picture": "The file has no picture Sift can read.",
}


def format_refused(name: str | None) -> str:
    """The refusal of a format Sift keeps its tools from, naming it where the name is one a person
    would know rather than a tool's own word."""
    if name not in DENIED.values():
        return VERDICT_WORDS["format_not_processed"]
    return f"This version of Sift doesn't process the {name} format."


#: Every sentence `format_refused` writes with a name in it.
_NAMED = frozenset(map(format_refused, DENIED.values()))


def why_left_out(code: str, reason: str, detected: str | None = None) -> str:
    """What a person reads about one file a product gave up on, in place of the stored reason.

    The code's own sentence where there is one. A code nobody has worded yet falls back to the
    stored reason's KIND (`in_plain_words`), which never carries the tool's text, rather than to
    the reason itself, which may. A refused format is named, by `detected` or the stored reason.
    """
    if code == "format_not_processed":
        return reason if reason in _NAMED else format_refused(detected or refused_format(reason))
    return VERDICT_WORDS.get(code) or in_plain_words(reason)


#: The kinds that end the same way however often they are tried: the cause is in the work.
_STAYS = frozenset({"retired", "folder-removed", "format-not-processed", "unreadable"})


def retry_helps(error: str) -> bool:
    """Whether running failed work again may end another way."""
    kind = kind_of(error)
    return kind is None or kind.name not in _STAYS
