# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

PROTOCOLS = "file,pipe"

WHITELIST = "-protocol_whitelist"

DENIED = {
    "cfhd": "CineForm",
    "dirac": "Dirac",
    "v210": "v210",
    "v210x": "v210",
    "libjxl": "JPEG XL",
    "libzvbi_teletextdec": "Teletext",
}

READERS = "-format_whitelist"
CONTAINERS = (
    "mov,matroska,gif,image2,jpeg_pipe,png_pipe,webp_pipe,bmp_pipe,tiff_pipe,image2pipe,mpjpeg,"
    "rawvideo,lavfi"
)

STREAM_CONTAINERS = f"{CONTAINERS},mpegts"

# quirk: ffmpeg has no option that names the decoders it may not use, only those it may
DECODERS = "-codec_whitelist"

USUAL = (
    "h264,hevc,av1,libdav1d,vp9,vp8,mpeg4,mpeg2video,mjpeg,png,aac,mp3float,ac3,eac3,opus,vorbis,"
    "flac,pcm_s16le,mov_text"
)

LONGEST_LINE = 32_000

GUARD_CHARS = len(f"{WHITELIST} {PROTOCOLS} {READERS} {CONTAINERS} {DECODERS} {USUAL} ")

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

LIBWEBP = frozenset({"webpinfo", "anim_dump"})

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

_NOT_FILES = ("-", "NUL", "/dev/null")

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
    source = os.environ if source is None else source
    kept = {name: value for name, value in source.items() if name.upper() in _KEPT}
    return {**kept, **(extra or {})}


def program(argv: Sequence[str]) -> str:
    if not argv:
        return ""
    return Path(argv[0].replace("\\", "/")).name.lower().removesuffix(".exe")


def decoder(argv: Sequence[str]) -> str | None:
    name = program(argv)
    return name if name in (FFMPEG, FFPROBE) else None


def reads_a_file(argv: Sequence[str]) -> bool:
    kind = decoder(argv)
    return "-i" in argv if kind == FFMPEG else kind == FFPROBE and "-version" not in argv


def allowed(listed: str) -> str:
    return ",".join(name for name in _LISTED.findall(listed) if name not in DENIED)


_LISTED = re.compile(r"^ [VAS][F.][S.][X.][B.][D.] ([\w.-]+)", re.MULTILINE)


def whitelisted(argv: Sequence[str], decoders: str = "") -> list[str]:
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
    given = dict(pairwise(options))
    return [word for name, value in guards if name not in given for word in (name, value)]


class LooserGuard(ValueError):
    pass


_ANY_LIST = re.compile(r"--?/?(?:protocol|format|codec)_whitelist(?::.*)?")


def _refuse_looser(command: Sequence[str]) -> None:
    # quirk: ffmpeg takes the last of an option that is given twice
    for word, value in pairwise([*command, ""]):
        if _ANY_LIST.fullmatch(word) and not _sound(word, value):
            raise LooserGuard(f"{word} {value[:80]} lets {command[0]} open more than Sift allows")


def _sound(name: str, value: str) -> bool:
    if name == DECODERS:
        named = {one.strip().lower() for one in value.split(",")}
        return named.isdisjoint({*DENIED, "all", ""})
    return value in {WHITELIST: (PROTOCOLS,), READERS: (CONTAINERS, STREAM_CONTAINERS)}.get(
        name, ()
    )


_KEPT_FROM = re.compile(r"Codec \(([\w.-]+)\) not on whitelist", re.IGNORECASE)
_NOT_READ = re.compile(r"\[([\w-]+)[^\]\r\n]*\] Format not on whitelist", re.IGNORECASE)
_AND_THE_LIST = re.compile(rb"((?:Codec \([\w.-]+\)|Format) not on whitelist) '[^'\r\n]*'")


def without_the_list(said: bytes) -> bytes:
    # quirk: ffmpeg quotes its whole list of allowed decoders in each refusal
    return _AND_THE_LIST.sub(rb"\1", said)


def kept_from(said: str) -> frozenset[str]:
    return frozenset(one.lower() for one in _KEPT_FROM.findall(said))


def refused_format(said: str) -> str | None:
    unread = _NOT_READ.search(said)
    if unread is not None:
        return unread.group(1)
    return next((DENIED[one] for one in sorted(kept_from(said)) if one in DENIED), None)


def ffmpeg_outputs(argv: Sequence[str]) -> list[str]:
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
    argv: list[str]
    variables: dict[str, str]
    confined: bool = False
    writes: tuple[Path, ...] = ()
    processes: int | None = None
    proof: tuple[str, ...] = field(default=())


def _launcher_count() -> int:
    base = getattr(sys, "_base_executable", sys.executable)
    return 1 if os.path.normcase(base) == os.path.normcase(sys.executable) else 2


def plan(
    argv: Sequence[str],
    *,
    extra_env: Mapping[str, str] | None = None,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
) -> Plan:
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
