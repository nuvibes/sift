# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.download.sources.downloader import Downloader
from sift.slices.download.sources.errors import (
    CookiesNeeded,
    DownloadError,
    LoginRequired,
    NothingFound,
    UnsupportedURL,
)
from sift.slices.download.sources.normalize import normalize_url, url_hash
from sift.slices.download.sources.registry import (
    SITES,
    Attribution,
    Backend,
    SiteRecord,
    classify,
    match_site,
)

__all__ = [
    "SITES",
    "Attribution",
    "Backend",
    "CookiesNeeded",
    "DownloadError",
    "Downloader",
    "LoginRequired",
    "NothingFound",
    "SiteRecord",
    "UnsupportedURL",
    "classify",
    "match_site",
    "normalize_url",
    "url_hash",
]
