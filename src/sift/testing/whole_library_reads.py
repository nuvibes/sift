# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

from sift.kernel.db import _PLACEHOLDER, _SQL_COMMENT, _TABLE_AFTER, LIBRARY_SIZED_TABLES

_BARE_AGGREGATE = re.compile(r"\ASELECT\s+(?:COUNT|MAX|MIN|SUM|AVG|TOTAL)\s*\(", re.IGNORECASE)


def is_whole_library_read(sql: str) -> bool:
    text = _SQL_COMMENT.sub(" ", sql).strip()
    if not text.upper().startswith(("SELECT", "WITH")):
        return False
    if _PLACEHOLDER.search(text):
        return False
    if re.search(r"\bLIMIT\b", text, re.IGNORECASE):
        return False
    if _BARE_AGGREGATE.match(text) and not re.search(r"\bGROUP\s+BY\b", text, re.IGNORECASE):
        return False
    return any(table.lower() in LIBRARY_SIZED_TABLES for table in _TABLE_AFTER.findall(text))
