# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a tool is allowed when it is started: its arguments' guards, its variables, its outputs.

A decoder reads files anybody can supply, so ffmpeg and ffprobe are told which protocols they may
open (a playlist or manifest inside a file names a URL otherwise), and are started confined where
the machine allows it: unable to write anywhere but the files they were asked to write. Pure: the
Windows half is `subprocess_confine`.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

#: The protocols a decoder may open: a file, and a pipe to Sift. Nothing on a network, and no
#: nested scheme (`concat:`, `subfile:`, `crypto:`) a file could name.
PROTOCOLS = "file,pipe"

#: The option that says so, given before every input of ffmpeg and once to ffprobe.
WHITELIST = "-protocol_whitelist"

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


def whitelisted(argv: Sequence[str]) -> list[str]:
    """`argv` with the protocol whitelist before every ffmpeg input and once for ffprobe.

    Idempotent, so a refused command rewritten and run again is not given it twice."""
    kind = decoder(argv)
    command = list(argv)
    if kind == FFPROBE:
        return command if WHITELIST in command else [command[0], WHITELIST, PROTOCOLS, *command[1:]]
    if kind != FFMPEG:
        return command
    guarded = [command[0]]
    for at, part in enumerate(command[1:], start=1):
        if part == "-i" and command[at - 2 : at] != [WHITELIST, PROTOCOLS]:
            guarded += [WHITELIST, PROTOCOLS]
        guarded.append(part)
    return guarded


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
    "LIBWEBP",
    "PROTOCOLS",
    "WHITELIST",
    "Plan",
    "decoder",
    "ffmpeg_outputs",
    "plan",
    "program",
    "tool_environment",
    "whitelisted",
]
