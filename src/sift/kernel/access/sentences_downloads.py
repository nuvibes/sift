# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Mapping

from sift.kernel.access.sentences_pieces import (
    VANTAGE_ENTITY,
    VANTAGE_PERSON,
    Line,
    Part,
    Piece,
    _fill,
    files,
    said,
)
from sift.kernel.text import non_empty_str

_DOWNLOAD_AWAY: Mapping[str, Mapping[str, str]] = {
    "downloaded": {
        VANTAGE_PERSON: "{by} downloaded {file} for {page}",
        VANTAGE_ENTITY: "{by} downloaded {file} from {page}",
    },
    "download_failed": {
        VANTAGE_PERSON: "{by} couldn't finish a download for {page}",
        VANTAGE_ENTITY: "{by} couldn't finish a download from {page}",
    },
}

A_FILE = files(1)


def downloads_folded(by: str, what: Part, vantage: str, page: Piece) -> Line:
    away = _DOWNLOAD_AWAY["downloaded"][vantage]
    return _fill(away, {"by": said(by), "file": said(what), "page": said(page)})


FAILED_BECAUSE: Mapping[str, str] = {
    "wall-login": "the Site needs cookies",
    "login-failed": "the Site rejected the saved cookies",
    "cookies-refused": "the Site rejected the saved cookies",
    "wall-age": "the Site requires age verification",
    "wall-region": "the Site blocks this post in your region",
    "unsupported": "Sift doesn't support the Site yet",
    "no-answer": "the Site stopped responding",
}


def failed_because(payload: Mapping[str, object]) -> str:
    from http import HTTPStatus

    code = non_empty_str(payload.get("code"))
    if code is None:
        return ""
    status = re.fullmatch(r"http-(\d{3})", code)
    if status is not None:
        number = int(status.group(1))
        try:
            phrase = f" {HTTPStatus(number).phrase}"
        except ValueError:
            phrase = ""
        return f" because the Site answered {number}{phrase}"
    reason = FAILED_BECAUSE.get(code)
    return "" if reason is None else f" because {reason}"


def download_line(
    by: str,
    verb: str,
    vantage: str | None,
    site: Part,
    subject: Part = None,
    payload: Mapping[str, object] | None = None,
    page: Piece | None = None,
) -> Line:
    why = failed_because(payload or {}) if verb == "download_failed" else ""
    if vantage in (VANTAGE_PERSON, VANTAGE_ENTITY):
        away = _DOWNLOAD_AWAY[verb][vantage]
        return said(
            _fill(away, {"by": said(by), "file": said(subject or A_FILE), "page": said(page)}), why
        )
    what: Part = (subject if vantage is None else page) or A_FILE
    if verb == "downloaded":
        return said(by, " downloaded ", what, " from ", site or "the web")
    if not site:
        return said(by, " couldn't download ", what, why)
    return said(by, " couldn't download ", what, " from ", site, why)


A_SITE = "The Site"

_TURNED_THE_COOKIES_AWAY = "{site} rejected the saved cookies"

DOWNLOAD_SAID: Mapping[str, str] = {
    "no-answer": "{site} stopped responding",
    "wall-login": "{site} needs cookies to show this post",
    "login-failed": _TURNED_THE_COOKIES_AWAY,
    "cookies-refused": _TURNED_THE_COOKIES_AWAY,
    "http-401": "{site} returned 401 Unauthorized. You need to be signed in to see this post",
    "wall-age": "{site} requires age verification. Add cookies from a browser where you're signed"
    " in",
    "wall-region": "{site} blocks this post in your region. Use a tunnel to download the post",
    "unsupported": "Sift doesn't support {site} yet",
    "http-404": "{site} returned 404 Not Found. The post doesn't exist",
    "http-410": "{site} returned 410 Gone. The post was deleted",
    "http-408": "{site} returned 408 Request Timeout. Try again later",
    "http-502": "{site} returned 502 Bad Gateway. Try again later",
    "http-503": "{site} returned 503 Service Unavailable. Try again later",
    "http-504": "{site} returned 504 Gateway Timeout. Try again later",
    "http-429": "{site} returned 429 Too Many Requests. Try again later",
}


def download_failed(code: str | None, site: str | None, tier: int | None = None) -> str | None:
    if tier == 3 and (code or "").startswith("http-"):
        return None
    said = DOWNLOAD_SAID.get(code or "")
    return None if said is None else said.format(site=site or A_SITE)


STALE_FAILURES: Mapping[str, str] = {
    (
        r"The download did not finish\. This is often temporary -- try it again in a little"
        r" while\."
    ): "The download didn't finish. Try again in a few minutes.",
    (
        r"(?P<site>.+) needs you to be logged in\. Add a Platform Connection for it, then try the"
        r" download again\."
    ): (
        "{site} needs cookies to show this post. Add cookies for {site}, then try the"
        " download again."
    ),
    (
        r"Sift cannot download from (?P<site>.+) -- it is not a site any of its downloaders"
        r" support\."
    ): "Sift doesn't support downloads from {site}.",
}


def failure_today(stored: str | None) -> str | None:
    for pattern, now in STALE_FAILURES.items():
        found = re.fullmatch(pattern, (stored or "").strip())
        if found is not None:
            return now.format(**found.groupdict())
    return None
