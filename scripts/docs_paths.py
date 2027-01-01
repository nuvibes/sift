# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

START = re.compile(r"\bSettings\s*>")
LINKED = re.compile(r"\[(Settings\s*>[^\]`]*)\]\(([^)\s]+)\)")
TICKED = re.compile(r"`(Settings\s*>[^`]*)`")
PLAIN = re.compile(r"\bSettings(?:\s*>\s*[^.,;:`>()\[\]\n]+)+")
DEEP_LINK = re.compile(r"^/settings/([a-z0-9-]+)(?:#([\w.-]+))?$")


def link(path_text: str, address: str) -> str:
    return f"[{path_text}]({address})"
