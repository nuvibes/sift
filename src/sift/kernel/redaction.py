# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
import json
import os
import re
import socket
import sys
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any, NamedTuple

from sift.kernel.long_paths import plain_text

REDACTED = "[redacted]"

_SECRET_KEY_PARTS = (
    "cookie",
    "token",
    "secret",
    "password",
    "passwd",
    "credential",
    "authorization",
    "auth_header",
    "session",
    "api_key",
    "apikey",
    "private_key",
    "master_key",
    "notes",
)

_PERSONAL_KEY_PARTS = (
    "path",
    "dir",
    "folder",
    "email",
    "username",
    "user_name",
    "home",
)

_ALLOWED_KEYS = frozenset(
    {
        "file_count",
        "path_count",
        "url_count",
        "query_ms",
        "file_size",
        "file_type",
        "session_count",
        "username_id",
        "route",
    }
)

_KEY_LED_SECRET = re.compile(
    r"(?P<keep>\b(?:password|passwd|pwd|secret|client[_-]?secret|api[_-]?key|apikey"
    r"|access[_-]?token|refresh[_-]?token|auth[_-]?token|csrf[_-]?token|sessionid|phpsessid"
    r"|session[_-]?id|token|cookie)\s*[=:]\s*)"
    r"[^\s&;,\"']+",
    re.IGNORECASE,
)
_URL_USERINFO = re.compile(r"(?<=://)[^/?#@\s]*:[^/?#@\s]*(?=@)")
_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    _URL_USERINFO,
    re.compile(r"(?i)(?P<keep>\b(?:set-)?cookie['\"]?\s*[=:]\s*['\"]?)[^'\"\r\n]+"),
    re.compile(
        r"(?P<keep>(?:\t|\\t)(?:TRUE|FALSE)(?:\t|\\t)[^\t\r\n]*?(?:\t|\\t)(?:TRUE|FALSE)"
        r"(?:\t|\\t)\d+(?:\t|\\t)[^\t\r\n\\]+(?:\t|\\t))[^\t\r\n'\"\\]+"
    ),
    re.compile(r"(?i)(?P<keep>\bAddress\s*=\s*)[0-9a-f.:]+/\d{1,3}(?:\s*,\s*[0-9a-f.:]+/\d{1,3})*"),
    re.compile(
        r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9_\-])"
        r"(?!(?:\.[A-Za-z0-9_\-]+)*\.[A-Za-z0-9]{1,5}(?![A-Za-z0-9_\-]|\.[A-Za-z0-9]))"
    ),
    re.compile(r"(?i)\b(bearer|basic)\s+\S+"),
    _KEY_LED_SECRET,
    re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{23,}={1,2}(?![A-Za-z0-9+/=])"),
)


_SECRET_HINT = re.compile(
    r"://|\t|\\t|[A-Za-z0-9_\-]{32}|[A-Za-z0-9+/]{23}="
    r"|(?i:cookie|address|bearer|basic|password|passwd|pwd|secret|api[_-]?key|apikey"
    r"|token|sessionid|phpsessid|session[_-]?id)"
)


def _redact_secret(match: re.Match[str]) -> str:
    keep = match.groupdict().get("keep")
    return (keep or "") + REDACTED


_SPACED_NAME = r"([^\\/\s\"',;:]+(?: [^\\/\s\"',;:]+){1,3})(?=[\\/])"
_NAME_TO_END = r"([^\\/\s\"',;:]+(?:(?: [^\\/\s\"',;:]+){1,3}(?=[\"']|$)| [A-Z][^\"'\r\n]*))"
_HOME_SEGMENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(?<![\w/])(/home/|/usr/home/|/Users/|/Volumes/)" + _SPACED_NAME),
    re.compile(r"(?i)(?<![\w:\\])([A-Za-z]:\\(?:\\)?Users\\(?:\\)?)" + _SPACED_NAME),
    re.compile(r"(?<![\w/])((?i:/home/|/usr/home/|/Users/|/Volumes/))" + _NAME_TO_END),
    re.compile(r"(?<![\w:\\])((?i:[A-Za-z]:\\(?:\\)?Users\\(?:\\)?))" + _NAME_TO_END),
    re.compile(r"(?i)(?<![\w/])(/home/)([^/\s\"',;]+)"),
    re.compile(r"(?i)(?<![\w/])(/usr/home/)([^/\s\"',;]+)"),
    re.compile(r"(?i)(?<![\w/])(/Users/)([^/\s\"',;]+)"),
    re.compile(r"(?i)(?<![\w/])(/Volumes/)([^/\s\"',;]+)"),
    re.compile(r"(?i)(?<![\w:\\])([A-Za-z]:\\Users\\)([^\\\s\"',;]+)"),
    re.compile(r"(?i)(?<![\w:\\])([A-Za-z]:\\\\Users\\\\)([^\\\s\"',;]+)"),
    re.compile(r"(?<![\w:\\\]])(\\\\\\\\)([^\\\s\"',;]+)"),
    re.compile(r"(?<![\w:\\\]])(\\\\)([^\\\s\"',;]+)"),
)

_PATH_SEGMENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(/home/)([^/\\]+)"),
    re.compile(r"(?i)(/usr/home/)([^/\\]+)"),
    re.compile(r"(?i)(/Users/)([^/\\]+)"),
    re.compile(r"(?i)(/Volumes/)([^/\\]+)"),
    re.compile(r"(?i)([A-Za-z]:\\Users\\)([^/\\]+)"),
    re.compile(r"(?i)([A-Za-z]:\\\\Users\\\\)([^/\\]+)"),
    re.compile(r"(?<![\w:\\\]])(\\\\\\\\)([^/\\]+)"),
    re.compile(r"(?<![\w:\\\]])(\\\\)([^/\\]+)"),
)

_CLIENT_ADDRESS = re.compile(
    r"(?<!\S)(?:(?:[0-9A-Fa-f]{0,4}:){0,6}\d{1,3}(?:\.\d{1,3}){3}"
    r"|[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}?(?:%\w+)?)"
    r'(?=(?::\d{1,5})? - "(?:WebSocket |[A-Z]+ \S* HTTP/))'
)
_PII_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![^\s@])[^\s@]+@[^\s@]+\.[a-zA-Z]{2,}"),
    _CLIENT_ADDRESS,
)


_NOBODYS_NAME = frozenset(
    {
        "root",
        "user",
        "users",
        "home",
        "admin",
        "administrator",
        "media",
        "data",
        "app",
        "apps",
        "abc",
        "sift",
        "container",
        "nobody",
        "www-data",
        "ubuntu",
        "debian",
        "default",
        "guest",
        "service",
        "srv",
        "opt",
        "var",
        "mnt",
        "run",
    }
)


def _own_username() -> str | None:
    try:
        name = Path.home().name
    except (RuntimeError, OSError):
        return None

    if len(name) < 4 or name.lower() in _NOBODYS_NAME:
        return None
    return name


class _MovedHome(NamedTuple):
    hint: str
    in_text: re.Pattern[str]
    in_path: re.Pattern[str]


def _moved_home(home: PurePath, public: PurePath | None) -> _MovedHome | None:
    name, folder = home.name, home.parent
    shown = str(home)
    for pattern in _PATH_SEGMENT_PATTERNS:
        shown = pattern.sub(lambda m: m.group(1) + REDACTED, shown)
    if not name or shown.endswith(REDACTED):
        return None
    everyones = public is not None and public.parent == folder
    if name.lower() in _NOBODYS_NAME and not everyones:
        return None
    steps = [re.escape(one) for one in re.split(r"[\\/]+", str(folder)) if one]
    lead = r"(?<![\w/\\])(" + ("" if home.drive[1:2] == ":" else r"[\\/]+")
    lead += "".join(rf"{one}[\\/]+" for one in steps) + ")"
    own = rf"{re.escape(name)}(?![\w-])"
    case = re.IGNORECASE if isinstance(home, PureWindowsPath) else re.NOFLAG
    word = r"[^\\/\s\"',;:]+"
    others = rf"|{word}(?: {word}){{1,3}}(?=[\\/])|{word}" if everyones else ""
    whole = r"|[^\\/]+" if everyones else ""
    return _MovedHome(
        folder.name.lower() or home.drive.lower() or name.lower(),
        re.compile(f"{lead}(?:{own}{others})", case),
        re.compile(f"{lead}(?:{own}{whole})", case),
    )


def _own_moved_home() -> _MovedHome | None:
    try:
        home = Path.home()
    except (RuntimeError, OSError):
        return None
    public = os.environ.get("PUBLIC") if sys.platform == "win32" else None
    return _moved_home(home, Path(public) if public else None)


def _own_hostname() -> str | None:
    try:
        name = socket.gethostname()
    except OSError:
        return None

    base = name.split(".")[0]
    generic = {"localhost", "sift", "server", "nas", "ubuntu", "debian", "raspberrypi"}
    if len(base) < 4 or base.lower() in generic:
        return None
    if len(base) == 12 and all(c in "0123456789abcdef" for c in base.lower()):
        return None
    return base


_OS_USERNAME = _own_username()
_HOSTNAME = _own_hostname()
_MOVED_HOME = _own_moved_home()
_hostname_pattern: tuple[str, re.Pattern[str]] | None = None


_AS_A_MACHINE = (
    r"(?i:(?P<lead>://(?:[^\s/@]*@)?|(?<![\w:/\\])(?:\\{{4}}|\\{{2}}|//)|@){name}\b"
    r"|\b{name}(?=\.(?:local|lan|home|internal|localdomain)\b))"
)
_BY_ITSELF = r"(?<![\w./\\{{-]){name}(?![\w/\\}}-]|\.\w)"


def _hostname_matcher(name: str) -> re.Pattern[str]:
    global _hostname_pattern
    if _hostname_pattern is None or _hostname_pattern[0] != name:
        said = re.escape(name)
        if not name.isalpha():
            text = rf"(?i)\b{said}\b"
        else:
            by_itself = _BY_ITSELF.format(name=said)
            if name.islower():
                by_itself = f"(?i:{by_itself})"
            text = f"{_AS_A_MACHINE.format(name=said)}|{by_itself}"
        _hostname_pattern = (name, re.compile(text))
    return _hostname_pattern[1]


def _hidden_machine(match: re.Match[str]) -> str:
    return (match.groupdict().get("lead") or "") + REDACTED


def _hide_own_names(text: str) -> str:
    result = text

    if _OS_USERNAME and _OS_USERNAME in result:
        for sep in ("/", "\\"):
            result = result.replace(f"{sep}{_OS_USERNAME}{sep}", f"{sep}{REDACTED}{sep}")
            if result.endswith(f"{sep}{_OS_USERNAME}"):
                result = result[: -len(_OS_USERNAME)] + REDACTED

    if _HOSTNAME and _HOSTNAME.lower() in result.lower():
        result = _hostname_matcher(_HOSTNAME).sub(_hidden_machine, result)

    return result


_HOME_HINTS = ("/home/", "/users/", "/volumes/", "users\\", "\\\\")


def _may_hold_a_home(text: str) -> bool:
    lowered = text.lower()
    return any(hint in lowered for hint in _HOME_HINTS)


def hide_identity(value: str) -> str:
    result = value
    if _MOVED_HOME is not None and _MOVED_HOME.hint in result.lower():
        result = _MOVED_HOME.in_text.sub(lambda m: m.group(1) + REDACTED, result)
    if _may_hold_a_home(result):
        for pattern in _HOME_SEGMENT_PATTERNS:
            result = pattern.sub(lambda m: m.group(1) + REDACTED, result)
    return _hide_own_names(result)


def hide_identity_in_path(value: str) -> str:
    result = value
    if _MOVED_HOME is not None and _MOVED_HOME.hint in result.lower():
        result = _MOVED_HOME.in_path.sub(lambda m: m.group(1) + REDACTED, result)
    if _may_hold_a_home(result):
        for pattern in _PATH_SEGMENT_PATTERNS:
            result = pattern.sub(lambda m: m.group(1) + REDACTED, result)
    return _hide_own_names(result)


@functools.lru_cache(maxsize=4096)
def _key_is_secret(key: str) -> bool:
    lowered = key.lower()
    if lowered in _ALLOWED_KEYS:
        return False
    return any(part in lowered for part in _SECRET_KEY_PARTS)


@functools.lru_cache(maxsize=4096)
def _key_is_personal(key: str) -> bool:
    lowered = key.lower()
    if lowered in _ALLOWED_KEYS:
        return False
    return any(part in lowered for part in _PERSONAL_KEY_PARTS)


_PATHLIKE_KEY_PARTS = ("path", "dir", "folder", "home")


def _key_is_pathlike(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _PATHLIKE_KEY_PARTS)


def _says_nobody(value: object) -> bool:
    return value is None or isinstance(value, bool | int | float)


def _redact_text(value: str, personal: bool) -> str:
    result = value
    if _SECRET_HINT.search(result) is not None:
        for pattern in _SECRET_VALUE_PATTERNS:
            result = pattern.sub(_redact_secret, result)
    if personal:
        result = hide_identity(result)
        if "@" in result or ' - "' in result:
            for pattern in _PII_VALUE_PATTERNS:
                result = pattern.sub(REDACTED, result)
    return result


def redact(value: Any, _key: str = "", *, personal: bool) -> Any:
    if _key and _key_is_secret(_key):
        return REDACTED

    if _key and personal and _key_is_personal(_key) and not _says_nobody(value):
        if _key_is_pathlike(_key) and isinstance(value, str | os.PathLike):
            return hide_identity_in_path(plain_text(str(value)))
        return REDACTED

    if isinstance(value, str):
        return _redact_text(plain_text(value), personal)

    if isinstance(value, dict):
        return {k: redact(v, str(k), personal=personal) for k, v in value.items()}

    if isinstance(value, list | tuple | set):
        rendered = [redact(item, personal=personal) for item in value]
        return set(rendered) if isinstance(value, set) else type(value)(rendered)

    if isinstance(value, Exception):
        return redact(str(value), personal=personal)

    return value


def redacted_line(raw: str) -> str:
    try:
        record: Any = json.loads(raw)
    except ValueError:
        record = None
    if not isinstance(record, dict):
        return str(redact(raw, personal=True))
    return json.dumps(redact(record, personal=True), ensure_ascii=False)
