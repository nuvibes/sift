# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

_MARKER = re.compile(r"\{\{[A-Z_]+\}\}")


def _refuse_a_marker_in_a_comment(template: str) -> None:
    for line in template.splitlines():
        comment = line.find("--")
        if comment >= 0 and _MARKER.search(line[comment:]) is not None:
            raise RuntimeError(f"a fragment marker is written inside a comment: {line.strip()}")


def splice(template: str, **fragments: str) -> str:
    _refuse_a_marker_in_a_comment(template)
    text = template
    for name, fragment in fragments.items():
        marker = "{{" + name + "}}"
        if marker not in text:
            raise RuntimeError(f"the statement never names {marker}")
        text = text.replace(marker, fragment)
    left = _MARKER.search(text)
    if left is not None:
        raise RuntimeError(f"the statement still names {left.group(0)} and nothing filled it")
    return text
