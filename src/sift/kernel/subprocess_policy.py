# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a tool is allowed when it is started: its arguments' guards, its variables, its outputs.

A decoder reads files anybody can supply, so ffmpeg and ffprobe are told which protocols they may
open (a playlist or manifest inside a file names a URL otherwise), which containers and which
decoders, never one with a known fault, and are started confined where
the machine allows it: unable to write anywhere but the files they were asked to write. Pure: the
Windows half is `subprocess_confine`.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

#: The protocols a decoder may open: a file, and a pipe to Sift. Nothing on a network, and no
#: nested scheme (`concat:`, `subfile:`, `crypto:`) a file could name.
PROTOCOLS = "file,pipe"

#: The option that says so, given before every input of ffmpeg and once to ffprobe.
WHITELIST = "-protocol_whitelist"

#: Decoders with known faults in the ffmpeg Sift ships (n7.1.5), each with its format's name.
DENIED = {
    "cfhd": "CineForm",
    "dirac": "Dirac",
    "v210": "v210",
    "v210x": "v210",
    "libjxl": "JPEG XL",
    "libzvbi_teletextdec": "Teletext",
}

#: The readers an input may be opened with: the containers and pictures `ingress` takes, two more
#: kinds of picture a person may upload, and what Sift feeds a tool itself. So never a playlist or
#: a manifest, which opens other files, nor ASF or game music, whose readers have known faults.
READERS = "-format_whitelist"
CONTAINERS = (
    "mov,matroska,gif,image2,jpeg_pipe,png_pipe,webp_pipe,bmp_pipe,tiff_pipe,image2pipe,mpjpeg,"
    "rawvideo,lavfi"
)

#: And for a file a downloader fetched as a stream, whose pieces are MPEG-TS under any name.
STREAM_CONTAINERS = f"{CONTAINERS},mpegts"

#: The decoders an input may be opened with. ffmpeg has no option naming the ones it may not.
DECODERS = "-codec_whitelist"

#: What an ordinary video needs: the list for a command too long to carry the whole one before each
#: input, and for a tool that would not say what it has. A refusal of any other decoder that is not
#: denied is mended by adding it (`media_share.mend_decoders`).
USUAL = (
    "h264,hevc,av1,libdav1d,vp9,vp8,mpeg4,mpeg2video,mjpeg,png,aac,mp3float,ac3,eac3,opus,vorbis,"
    "flac,pcm_s16le,mov_text"
)

#: The longest command given the whole list, under Windows' 32,767 characters.
LONGEST_LINE = 32_000

#: What the guards cost on the line for each input of a long command.
GUARD_CHARS = len(f"{WHITELIST} {PROTOCOLS} {READERS} {CONTAINERS} {DECODERS} {USUAL} ")

#: The decoders, by the name of their program; any path, any case, `.exe` or not.
FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

#: libwebp's readers, which take a file anybody can supply and answer `-version`.
LIBWEBP = frozenset({"webpinfo", "anim_dump"})

#: ffmpeg options that take no value, so an argument after one is not its value. Every other
#: option takes one; a name missing here reads its neighbour as a value, never as an output.
_SWITCHES = frozenset(
    {
        "-y",
        "-n",
        "-an",
        "-vn",
        "-sn",
        "-dn",
        "-hide_banner",
        "-nostdin",
        "-stdin",
        "-shortest",
        "-autorotate",
        "-noautorotate",
        "-autoscale",
        "-noautoscale",
        "-stats",
        "-nostats",
        "-copyts",
        "-start_at_zero",
        "-re",
        "-accurate_seek",
        "-noaccurate_seek",
        "-ignore_unknown",
        "-copy_unknown",
        "-benchmark",
        "-benchmark_all",
        "-xerror",
        "-dump",
        "-hex",
        "-bitexact",
        "-vstats",
        "-qphist",
        "-debug_ts",
        "-fix_sub_duration",
        "-version",
        "-encoders",
        "-decoders",
        "-formats",
        "-filters",
        "-hwaccels",
        "-buildconf",
    }
)

#: Outputs that are not files: standard output, and the null muxer's sinks.
_NOT_FILES = ("-", "NUL", "/dev/null")

#: Variables a tool keeps from Sift's own, by name in capitals: where the system is, where its
#: temporary and profile folders are, the processor, the language, and the proxy a downloader is
#: told to use. Nothing of Sift's own (`SIFT_*`), and no other program's settings.
_KEPT = frozenset(
    {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "COMSPEC",
        "PATH",
        "PATHEXT",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "PROCESSOR_IDENTIFIER",
        "OS",
        "USER",
        "USERNAME",
        "LOGNAME",
        "LANG",
        "LANGUAGE",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_RUNTIME_DIR",
        "LD_LIBRARY_PATH",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "ALL_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "CUDA_VISIBLE_DEVICES",
    }
)


def tool_environment(
    extra: Mapping[str, str] | None = None, source: Mapping[str, str] | None = None
) -> dict[str, str]:
    """The variables a tool starts with: the kept few of `source` (this process's), and `extra`."""
    source = os.environ if source is None else source
    kept = {name: value for name, value in source.items() if name.upper() in _KEPT}
    return {**kept, **(extra or {})}


def program(argv: Sequence[str]) -> str:
    """The name of the program `argv` starts, in lower case, without `.exe`; empty for none."""
    if not argv:
        return ""
    return Path(argv[0].replace("\\", "/")).name.lower().removesuffix(".exe")


def decoder(argv: Sequence[str]) -> str | None:
    """`FFMPEG` or `FFPROBE` when `argv` starts one, else None."""
    name = program(argv)
    return name if name in (FFMPEG, FFPROBE) else None


def reads_a_file(argv: Sequence[str]) -> bool:
    """Whether `argv` has ffmpeg or ffprobe open an input, rather than say what it is."""
    kind = decoder(argv)
    return "-i" in argv if kind == FFMPEG else kind == FFPROBE and "-version" not in argv


def allowed(listed: str) -> str:
    """The value of `DECODERS` for a tool whose `-decoders` answer is `listed`: all but the denied;
    empty for an answer that names none."""
    return ",".join(name for name in _LISTED.findall(listed) if name not in DENIED)


#: One line of a `-decoders` answer: six flags, then the name.
_LISTED = re.compile(r"^ [VAS][F.][S.][X.][B.][D.] ([\w.-]+)", re.MULTILINE)


def whitelisted(argv: Sequence[str], decoders: str = "") -> list[str]:
    """`argv` with the protocol, reader and decoder whitelists before every ffmpeg input and once
    for ffprobe: `decoders` where it fits the line, else `USUAL`.

    Idempotent, so a refused command rewritten and run again is not given them twice. A list the
    command already carries is left where it is no looser, else `LooserGuard`."""
    command = list(argv)
    if decoder(argv) is None:
        return command
    _refuse_looser(command)
    inputs = command.count("-i") if decoder(argv) == FFMPEG else 1
    length = sum(len(one) + 3 for one in command) + inputs * (len(decoders) + GUARD_CHARS)
    listed = decoders if decoders and length <= LONGEST_LINE else USUAL
    guards = ((WHITELIST, PROTOCOLS), (READERS, CONTAINERS), (DECODERS, listed))
    if decoder(argv) == FFPROBE:
        return [command[0], *_missing(guards, command), *command[1:]]
    guarded = [command[0]]
    since = 1
    for at, part in enumerate(command[1:], start=1):
        if part == "-i":
            guarded += _missing(guards, command[since:at])
            since = at + 2
        guarded.append(part)
    return guarded


def _missing(guards: Sequence[tuple[str, str]], options: Sequence[str]) -> list[str]:
    """The guards these options of one input lack, as arguments."""
    given = dict(pairwise(options))
    return [word for name, value in guards if name not in given for word in (name, value)]


class LooserGuard(ValueError):
    """A command carried a whitelist of its own that lets in more than Sift's: a fault in Sift."""


#: Every way ffmpeg and ffprobe take a whitelist: for one stream, or read from a file, too.
_ANY_LIST = re.compile(r"--?/?(?:protocol|format|codec)_whitelist(?::.*)?")


def _refuse_looser(command: Sequence[str]) -> None:
    """Raise for a list that is not sound: the tools take the last one they are given."""
    for word, value in pairwise([*command, ""]):
        if _ANY_LIST.fullmatch(word) and not _sound(word, value):
            raise LooserGuard(f"{word} {value[:80]} lets {command[0]} open more than Sift allows")


def _sound(name: str, value: str) -> bool:
    """Whether a list a command carries lets in nothing Sift's own keeps out."""
    if name == DECODERS:
        named = {one.strip().lower() for one in value.split(",")}
        return named.isdisjoint({*DENIED, "all", ""})
    return value in {WHITELIST: (PROTOCOLS,), READERS: (CONTAINERS, STREAM_CONTAINERS)}.get(
        name, ()
    )


#: What a tool says of a decoder or a reader it was kept from opening; the whole list follows.
_KEPT_FROM = re.compile(r"Codec \(([\w.-]+)\) not on whitelist", re.IGNORECASE)
_NOT_READ = re.compile(r"\[([\w-]+)[^\]\r\n]*\] Format not on whitelist", re.IGNORECASE)
_AND_THE_LIST = re.compile(rb"((?:Codec \([\w.-]+\)|Format) not on whitelist) '[^'\r\n]*'")


def without_the_list(said: bytes) -> bytes:
    """What a tool said, less the thousands of characters of the list in each refusal."""
    return _AND_THE_LIST.sub(rb"\1", said)


def kept_from(said: str) -> frozenset[str]:
    """The decoders a tool says it was kept from opening."""
    return frozenset(one.lower() for one in _KEPT_FROM.findall(said))


def refused_format(said: str) -> str | None:
    """The name of the format a tool was kept from decoding or reading, or None."""
    unread = _NOT_READ.search(said)
    if unread is not None:
        return unread.group(1)
    return next((DENIED[one] for one in sorted(kept_from(said)) if one in DENIED), None)


def ffmpeg_outputs(argv: Sequence[str]) -> list[str]:
    """The files an ffmpeg command writes: every argument no option takes as its value."""
    if decoder(argv) != FFMPEG:
        return []
    found: list[str] = []
    at = 1
    while at < len(argv):
        token = argv[at]
        if token.startswith("-") and len(token) > 1:
            at += 1 if token in _SWITCHES else 2
            continue
        if token not in _NOT_FILES and not token.startswith("pipe:"):
            found.append(token)
        at += 1
    return found


@dataclass(frozen=True, slots=True)
class Plan:
    """How one tool is started: its arguments, its variables, and what confinement it gets."""

    argv: list[str]
    variables: dict[str, str]
    confined: bool = False
    #: The files it may write, each made beforehand and opened to it alone.
    writes: tuple[Path, ...] = ()
    #: How many processes its job may hold together, or None for no limit.
    processes: int | None = None
    #: A command that proves a confined start works for this program, run once per program.
    proof: tuple[str, ...] = field(default=())


def _launcher_count() -> int:
    """Processes one Python child takes: two where a virtual environment's launcher starts it."""
    base = getattr(sys, "_base_executable", sys.executable)
    return 1 if os.path.normcase(base) == os.path.normcase(sys.executable) else 2


def plan(
    argv: Sequence[str],
    *,
    extra_env: Mapping[str, str] | None = None,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
) -> Plan:
    """The plan for starting `argv`. A decoder or libwebp reader is confined unless `confined` says
    otherwise; any other program only when asked, as Sift's own child reading a file (`writes` its
    output)."""
    command = whitelisted(argv)
    kind = decoder(command)
    variables = tool_environment(extra_env)
    if confined is None:
        confined = kind is not None or program(command) in LIBWEBP
    if not confined:
        return Plan(argv=command, variables=variables)
    if kind is not None:
        outputs = tuple(Path(one) for one in ffmpeg_outputs(command))
        return Plan(
            argv=command,
            variables=variables,
            confined=True,
            writes=(*outputs, *writes),
            processes=1,
            proof=(command[0], "-hide_banner", "-loglevel", "quiet", "-version"),
        )
    if program(command) in LIBWEBP:
        return Plan(
            argv=command,
            variables=variables,
            confined=True,
            writes=tuple(writes),
            processes=1,
            proof=(command[0], "-version"),
        )
    python = os.path.normcase(command[0]) == os.path.normcase(sys.executable)
    return Plan(
        argv=command,
        variables=variables,
        confined=True,
        writes=tuple(writes),
        processes=_launcher_count() if python else None,
        proof=(command[0], "-I", "-c", "") if python else (),
    )


__all__ = [
    "CONTAINERS",
    "DECODERS",
    "DENIED",
    "GUARD_CHARS",
    "LIBWEBP",
    "PROTOCOLS",
    "READERS",
    "STREAM_CONTAINERS",
    "USUAL",
    "WHITELIST",
    "LooserGuard",
    "Plan",
    "allowed",
    "decoder",
    "ffmpeg_outputs",
    "kept_from",
    "plan",
    "program",
    "reads_a_file",
    "refused_format",
    "tool_environment",
    "whitelisted",
    "without_the_list",
]
