# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib

from sift.kernel.urls import cleaned_for_record, normalize_url, without_signature

_HASH_LENGTH = 32


def url_hash(url: str) -> str:
    normalized = normalize_url(url)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:_HASH_LENGTH]


__all__ = ["cleaned_for_record", "normalize_url", "url_hash", "without_signature"]
