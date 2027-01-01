# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from dataclasses import dataclass
from http import HTTPStatus

from sift.slices.download.sources.registry import classify as attribute
from sift.slices.download.sources.sites.catalog import Meaning, SiteRecord, Wall, match

NAMED_CODES: dict[int, str] = {
    419: "the page expired before the download started",
    509: "the Site has used all of its bandwidth",
    520: "the Site sent a response Sift doesn't understand",
    521: "the Site is down. Try again later",
    522: "the Site didn't respond in time. Try again later",
    523: "Sift couldn't connect to the Site",
    524: "the Site took too long to respond. Try again later",
    525: "Sift couldn't connect to the Site securely",
    526: "Sift couldn't verify the Site's security certificate",
    527: "the connection to the Site was lost",
    530: "the Site refused the connection",
    999: "the Site refused the connection without a reason, which often means it blocks"
    " automated downloads",
}

STATUS_MEANS: dict[int, str] = {
    401: "the Site only shows this file when you're signed in",
    404: "there's nothing at that link. The post was deleted or never existed",
    408: "the request timed out. Try again later",
    410: "the post was permanently deleted",
    429: "the Site limits how many requests you can make. Try again in a few minutes",
    451: "the Site blocks this file in your region for legal reasons",
    500: "the Site had an error. Try again later",
    502: "the Site isn't working properly. Try again later",
    503: "the Site isn't working properly. Try again later",
    504: "the Site isn't working properly. Try again later",
}

_FINAL_STATUSES = frozenset({404, 410})

_LOOKS_LIKE_A_WALL = frozenset({403, 451, 530, 999})

COOKIES_ANSWER: frozenset[str] = frozenset({"wall-login", "wall-age", "http-401", "http-403"})

CODE_UNSUPPORTED = "unsupported"
CODE_COOKIES_REFUSED = "cookies-refused"
CODE_NO_ANSWER = "no-answer"
CODE_ADDRESS_NOT_READ = "address-not-read"
INTERPRETED_CODES: frozenset[str] = frozenset(
    {CODE_UNSUPPORTED, CODE_COOKIES_REFUSED, CODE_NO_ANSWER, CODE_ADDRESS_NOT_READ}
)


@dataclass(frozen=True, slots=True)
class Failure:
    tier: int
    code: str
    sentence: str
    a_tunnel_would_help: bool = False
    cookies_would_help: bool = False
    said: str | None = None
    final: bool = False


_STATUS = re.compile(
    r"\bHTTP Error (\d{3})\b|\b(\d{3}):? (?:Client|Server) Error\b|\bstatus[= ](\d{3})\b"
    r"|\bHttpError: '(\d{3}) "
)

_CONDITIONS: tuple[tuple[str, str, str, bool], ...] = (
    (
        "ddos-guard",
        r"ddos.?guard|just a moment|checking your browser|cf.?challenge",
        "The Site is checking whether you're a bot. This often goes away, so try again in"
        " a few minutes.",
        False,
    ),
    (
        "login-failed",
        r"login failed|unable to log ?in|invalid (?:username|password|credentials)",
        "{site} rejected the saved cookies. Export new ones from your browser and replace"
        " them in Settings > Sites and Tunnels > Cookies.",
        False,
    ),
    (
        "password-protected",
        r"password.?protected|requires a password|wrong password",
        "This post needs a password, so Sift can't download it.",
        False,
    ),
    (
        "no-space",
        r"no space left|insufficient (?:free )?space|disk (?:is )?full",
        "The disk is full. Free up disk space, then try again.",
        False,
    ),
    (
        "unreadable-type",
        r"invalid content type|unexpected mime|not a (?:media|video|image) file",
        "The Site didn't send a photo or video. This is often a placeholder page.",
        False,
    ),
    (
        "sent-to-the-front-page",
        r"redirection detected|redirected to (?:the )?(?:home|front) ?page",
        "The Site opened its home page instead of the video. The video may be deleted or"
        " blocked in your region.",
        True,
    ),
    (
        "too-slow",
        r"download (?:is )?too slow|slow download|throttl",
        "The download was too slow, so Sift canceled it. Try again later.",
        False,
    ),
)

_CONDITION_PATTERNS = tuple(
    (code, re.compile(pattern, re.IGNORECASE), sentence, tunnel)
    for code, pattern, sentence, tunnel in _CONDITIONS
)


_TOOL_REASONS: tuple[tuple[str, str, str, bool, bool], ...] = (
    (
        "wall-region",
        r"not available in your (?:country|region|location)|geo.?restrict|"
        r"blocked (?:in|from) your (?:country|region)",
        "the Site blocks this file in your region. Select a tunnel for the Site",
        False,
        False,
    ),
    (
        "wall-age",
        r"confirm your age|age.?restricted|inappropriate for some users",
        "the Site requires age verification. Add cookies from a browser where you're signed in",
        False,
        False,
    ),
    (
        "wall-login",
        r"requires authentication|login required|log ?in to (?:view|see|watch)|"
        r"only available for registered users",
        "the Site only shows this file when you're signed in. Add cookies for the Site",
        False,
        False,
    ),
    (
        "private",
        r"\bprivate video\b|this (?:video|post|account|profile) is private|\bis a private\b",
        "the post is private",
        True,
        False,
    ),
    (
        "gone",
        r"\bis unavailable\b|\bvideo unavailable\b|\bno longer available\b|"
        r"(?:has|have) been (?:removed|deleted|disabled|taken down)|\[error\] '?unavailable'?",
        "the post was deleted or made private",
        True,
        False,
    ),
    (
        "rate-limited",
        r"rate.?limit",
        "the Site limits how many requests you can make. Try again in a few minutes",
        False,
        False,
    ),
    (
        "unreadable-page",
        r"unable to extract|please report this issue",
        "Sift couldn't find the video on the page. The page changed, or the video was deleted",
        False,
        False,
    ),
)

_TOOL_REASON_PATTERNS = tuple(
    (code, re.compile(pattern, re.IGNORECASE), meaning, final, tunnel)
    for code, pattern, meaning, final, tunnel in _TOOL_REASONS
)

_YTDLP_ERROR = re.compile(r"^ERROR:\s*(?:\[[^\]]*\]\s*)?(?:[\w-]+:\s+)?(.+)$", re.MULTILINE)
_GALLERYDL_ERROR = re.compile(r"^\[[\w.-]+\]\[error\]\s*(.+)$", re.MULTILINE)
_CAUSED_BY = re.compile(r"\(caused by ", re.IGNORECASE)
_REPORT_THIS = re.compile(r"please report this issue|use --cookies|confirm you are on", re.I)
_CUT = (
    re.compile(r"https?://\S+"),
    re.compile(r"'?[A-Za-z]:[\\/][^'\n]*'?"),
    re.compile(r"'?(?:/[\w.~-]+){2,}/?'?"),
)
_QUOTE_LIMIT = 90


def classify(url: str, output: str) -> Failure | None:
    record = match(url)
    site = attribute(url).site or "The Site"
    wall = _wall(record, output)
    if wall is not None:
        code = f"wall-{wall.kind}"
        return Failure(
            tier=3,
            code=code,
            sentence=wall.sentence,
            a_tunnel_would_help=wall.a_tunnel_would_help,
            cookies_would_help=_cookies_would_help(record, code),
            said=tool_words(output),
        )

    for code, pattern, sentence, tunnel in _CONDITION_PATTERNS:
        if pattern.search(output):
            return Failure(
                tier=2,
                code=code,
                sentence=sentence.format(site=site),
                a_tunnel_would_help=tunnel,
                cookies_would_help=_cookies_would_help(record, code),
                said=tool_words(output),
            )

    for code, pattern, meaning, final, tunnel in _TOOL_REASON_PATTERNS:
        if pattern.search(output):
            said = tool_words(output)
            here = _meaning_on(record, code)
            return Failure(
                tier=3 if here is not None else 2,
                code=code,
                sentence=_named(site, here.meaning if here is not None else meaning, said),
                a_tunnel_would_help=here.a_tunnel_would_help if here is not None else tunnel,
                cookies_would_help=_cookies_would_help(record, code),
                said=said,
                final=final,
            )

    status = _status(output)
    if status is None:
        return None
    return explain_status(url, status)


def explain_status(url: str, status: int) -> Failure:
    record = match(url)
    site = attribute(url).site or "The Site"
    code = f"http-{status}"
    here = _meaning_on(record, code)
    general = NAMED_CODES.get(status) or STATUS_MEANS.get(status)
    meaning = here.meaning if here is not None else general
    said = _status_words(status)
    return Failure(
        tier=3 if here is not None else 2 if general is not None else 1,
        code=code,
        sentence=f"{site} answered {said}"
        + (
            f": {meaning}." if meaning else ", not a standard code." if said == str(status) else "."
        ),
        a_tunnel_would_help=(
            here.a_tunnel_would_help if here is not None else status in _LOOKS_LIKE_A_WALL
        ),
        cookies_would_help=_cookies_would_help(record, code),
        said=said,
        final=status in _FINAL_STATUSES,
    )


def reading_now(url: str, code: str | None) -> Failure | None:
    if not code:
        return None
    if code.startswith("http-"):
        try:
            status = int(code.removeprefix("http-"))
        except ValueError:
            return None
        return explain_status(url, status)
    record = match(url)
    if code.startswith("wall-"):
        return _wall_reading(record, code)
    for known, _pattern, sentence, tunnel in _CONDITION_PATTERNS:
        if known == code:
            return Failure(
                tier=2,
                code=code,
                sentence=sentence.format(site=attribute(url).site or "The Site"),
                a_tunnel_would_help=tunnel,
                cookies_would_help=_cookies_would_help(record, code),
            )
    for known, _pattern, meaning, final, tunnel in _TOOL_REASON_PATTERNS:
        if known == code:
            here = _meaning_on(record, code)
            return Failure(
                tier=3 if here is not None else 2,
                code=code,
                sentence=_named(
                    attribute(url).site or "The Site",
                    here.meaning if here is not None else meaning,
                    None,
                ),
                a_tunnel_would_help=here.a_tunnel_would_help if here is not None else tunnel,
                cookies_would_help=_cookies_would_help(record, code),
                final=final,
            )
    return None


def _wall_reading(record: SiteRecord | None, code: str) -> Failure | None:
    for wall in record.walls if record is not None else ():
        if f"wall-{wall.kind}" == code:
            return Failure(
                tier=3,
                code=code,
                sentence=wall.sentence,
                a_tunnel_would_help=wall.a_tunnel_would_help,
                cookies_would_help=_cookies_would_help(record, code),
            )
    return None


def _meaning_on(record: SiteRecord | None, code: str) -> Meaning | None:
    if record is None:
        return None
    for entry in record.failure_words:
        if entry.code == code:
            return entry
    return None


def _named(site: str, meaning: str, said: str | None) -> str:
    return f"{site}: {meaning}" + (f" ({said})." if said else ".")


def _before(words: str, pattern: re.Pattern[str], *, marks: str = "") -> str:
    found = pattern.search(words)
    if found is None:
        return words
    kept = words[: found.start()].rstrip()
    return kept[:-1] if marks and kept.endswith(tuple(marks)) else kept


def tool_words(output: str) -> str | None:
    found: tuple[int, str, str] | None = None
    for tool, pattern in (("yt-dlp", _YTDLP_ERROR), ("gallery-dl", _GALLERYDL_ERROR)):
        for hit in pattern.finditer(output):
            if found is None or hit.start() > found[0]:
                found = (hit.start(), tool, hit.group(1))
    if found is None:
        return None
    _where, tool, words = found
    words = _before(_before(words, _CAUSED_BY), _REPORT_THIS, marks=";.")
    for cut in _CUT:
        words = cut.sub("", words)
    words = words.strip().strip("'\"").rstrip(" :;,").strip()
    if not words:
        return None
    if len(words) > _QUOTE_LIMIT:
        words = words[:_QUOTE_LIMIT].rsplit(" ", 1)[0] + "..."
    return f"{tool}: {words}"


def _cookies_would_help(record: SiteRecord | None, code: str) -> bool:
    return record is not None and record.cookies_help and code in COOKIES_ANSWER


def _wall(record: SiteRecord | None, output: str) -> Wall | None:
    if record is None:
        return None
    for wall in record.walls:
        if re.search(wall.pattern, output, re.IGNORECASE):
            return wall
    return None


def _status(output: str) -> int | None:
    found = _STATUS.search(output)
    if found is None:
        return None
    for group in found.groups():
        if group:
            return int(group)
    return None  # pragma: no cover


def _status_words(status: int) -> str:
    try:
        named = HTTPStatus(status)
    except ValueError:
        return str(status)
    return f"{status} {named.phrase}"


__all__ = [
    "CODE_ADDRESS_NOT_READ",
    "CODE_COOKIES_REFUSED",
    "CODE_UNSUPPORTED",
    "COOKIES_ANSWER",
    "INTERPRETED_CODES",
    "NAMED_CODES",
    "STATUS_MEANS",
    "Failure",
    "Wall",
    "classify",
    "explain_status",
    "reading_now",
    "tool_words",
]
