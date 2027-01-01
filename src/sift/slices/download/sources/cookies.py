# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import re
import tempfile
import time
import warnings
from dataclasses import dataclass
from http.cookiejar import Cookie, MozillaCookieJar
from pathlib import Path

from sift.kernel.refused import Answered

NETSCAPE_HEADER = "# Netscape HTTP Cookie File"

_PAIR = re.compile(r"^\s*([^=;\s]+)=([^;]*)\s*$")

_ASSUMED_LIFETIME_SECONDS = 365 * 24 * 60 * 60


class CookieInvalid(Answered):
    status = 400


@dataclass(frozen=True, slots=True)
class CookieSummary:
    count: int
    domains: tuple[str, ...]
    expires_at: int | None
    expires_last: int | None
    expired: bool


async def understand(text: str, *, domain: str | None = None) -> tuple[str, CookieSummary]:
    return await asyncio.to_thread(_understand, text, domain)


def _understand(text: str, domain: str | None) -> tuple[str, CookieSummary]:
    body = text.strip()
    if not body:
        raise CookieInvalid("There aren't any cookies here to save.")
    if _looks_like_a_header_string(body):
        body = _from_header_string(body, domain)
    elif not body.startswith("#"):
        body = f"{NETSCAPE_HEADER}\n{body}"
    return body, _describe(body)


def _looks_like_a_header_string(body: str) -> bool:
    if "\t" in body or "\n" in body:
        return False
    return any(_PAIR.match(part) for part in body.split(";"))


def _from_header_string(body: str, domain: str | None) -> str:
    if not domain:
        raise CookieInvalid(
            "These cookies don't include the Site's name. Export a cookies file from the Site"
            " instead."
        )
    pairs = [match.groups() for part in body.split(";") if (match := _PAIR.match(part))]
    expiry = int(time.time()) + _ASSUMED_LIFETIME_SECONDS
    lines = [NETSCAPE_HEADER]
    lines += [
        "\t".join([f".{domain}", "TRUE", "/", "TRUE", str(expiry), name, value])
        for name, value in pairs
    ]
    return "\n".join(lines) + "\n"


def _describe(body: str) -> CookieSummary:
    return _summarize(_read(body))


def _read(body: str) -> list[Cookie]:
    with tempfile.TemporaryDirectory(prefix="sift-cookie-") as workspace:
        path = Path(workspace) / "cookies.txt"
        path.write_text(body, encoding="utf-8", newline="\n")
        jar = MozillaCookieJar(str(path))
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                jar.load(ignore_discard=True, ignore_expires=True)
        except Exception as exc:
            raise CookieInvalid(_expected_message()) from exc
        cookies = list(jar)
    if not cookies:
        raise CookieInvalid(_expected_message())
    return cookies


def _summarize(cookies: list[Cookie]) -> CookieSummary:
    expiries = sorted(cookie.expires for cookie in cookies if cookie.expires)
    now = int(time.time())
    return CookieSummary(
        count=len(cookies),
        domains=tuple(sorted({cookie.domain.lstrip(".") for cookie in cookies if cookie.domain})),
        expires_at=expiries[0] if expiries else None,
        expires_last=expiries[-1] if expiries else None,
        expired=bool(expiries) and expiries[-1] <= now,
    )


def header_for(body: str, host: str) -> str:
    wanted = host.lower().lstrip(".")
    pairs = []
    for cookie in _read(body):
        domain = (cookie.domain or "").lower().lstrip(".")
        if domain and (wanted == domain or wanted.endswith("." + domain)):
            pairs.append(cookie.name + "=" + (cookie.value or ""))
    return "; ".join(pairs)


def _expected_message() -> str:
    return (
        "Sift doesn't recognize these as cookies. Paste the contents of an exported"
        " cookies file, or the name=value pairs from your browser's developer tools."
    )


__all__ = ["NETSCAPE_HEADER", "CookieInvalid", "CookieSummary", "header_for", "understand"]
