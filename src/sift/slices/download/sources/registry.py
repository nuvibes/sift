# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from sift.kernel.access.sites import host_key
from sift.slices.download.sources.hosts import source_host
from sift.slices.download.sources.sites.catalog import SITES, Backend, SiteRecord, match

__all__ = [
    "CHOOSABLE_DOWNLOADERS",
    "SITES",
    "Attribution",
    "Backend",
    "ChoosableDownloader",
    "SiteRecord",
    "backend_for",
    "chosen_backend",
    "classify",
    "fallback_backend_for",
    "is_a_downloader",
    "match_site",
    "site_key",
]


@dataclass(frozen=True, slots=True)
class ChoosableDownloader:
    value: str
    label: str
    help: str


CHOOSABLE_DOWNLOADERS: tuple[ChoosableDownloader, ...] = (
    ChoosableDownloader(
        value="",
        label="Sift",
        help=(
            "Sift chooses the best way to download from the Site. For TikTok, this downloads"
            " videos without a watermark."
        ),
    ),
    ChoosableDownloader(
        value=Backend.YTDLP.value,
        label="yt-dlp",
        help=("Downloads from most video Sites. Slower than Sift, but supports more Sites."),
    ),
    ChoosableDownloader(
        value=Backend.GALLERYDL.value,
        label="gallery-dl",
        help="Downloads photo galleries.",
    ),
)


def is_a_downloader(value: str) -> bool:
    return any(one.value == value for one in CHOOSABLE_DOWNLOADERS if one.value)


def chosen_backend(value: str | None) -> Backend | None:
    if not value:
        return None
    return next((backend for backend in Backend if backend.value == value), None)


@dataclass(frozen=True, slots=True)
class Attribution:
    site: str | None
    username: str | None
    username_is_a_person: bool = False
    names_creators: bool = False
    names_music: bool = False


def _segments_of(url: str) -> list[str]:
    return [segment for segment in urlsplit(url).path.split("/") if segment]


def match_site(url: str) -> SiteRecord | None:
    return match(url)


def backend_for(url: str) -> Backend:
    record = match(url)
    return record.backend if record is not None else Backend.YTDLP


def fallback_backend_for(url: str) -> Backend | None:
    record = match(url)
    return record.fallback_backend if record is not None else None


_TWO_LABEL_ENDINGS = frozenset(
    {
        "co.uk",
        "org.uk",
        "me.uk",
        "com.au",
        "net.au",
        "org.au",
        "co.nz",
        "co.jp",
        "co.kr",
        "co.za",
        "com.br",
        "com.mx",
        "com.tr",
        "com.cn",
        "co.in",
        "com.sg",
    }
)


def _site_from_host(host: str) -> str | None:
    labels = [label for label in host.split(".") if label not in {"www", "m", "mobile"}]
    if len(labels) < 2:
        return None
    if len(labels) > 2 and ".".join(labels[-2:]) in _TWO_LABEL_ENDINGS:
        return labels[-3].capitalize()
    return labels[-2].capitalize()


def site_key(url: str) -> str | None:
    record = match(url)
    if record is not None:
        return record.key
    return host_key(source_host(url))


def classify(url: str) -> Attribution:
    record = match(url)
    if record is None:
        return Attribution(
            site=_site_from_host(source_host(url)), username=None, names_creators=True
        )

    username = record.username_rule(_segments_of(url)) if record.username_rule is not None else None
    return Attribution(
        site=record.site,
        username=username,
        username_is_a_person=record.username_is_a_person and username is not None,
        names_creators=record.username_is_a_person,
        names_music=record.names_music,
    )
