# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
_APP_CSS = _FRONTEND / "src" / "app.css"
_CODEPOINTS = _FRONTEND / "src" / "lib" / "generated" / "icon-codepoints.json"

_TOKEN = re.compile(r"--icon-([a-z0-9-]+)\s*:\s*'\\([0-9a-f]{4,6})'")


def test_every_icon_token_in_the_stylesheet_is_a_glyph_the_font_ships() -> None:
    written = _TOKEN.findall(_APP_CSS.read_text(encoding="utf-8"))
    assert written, "no --icon-* tokens were found in app.css; the pattern has stopped matching"

    assert _CODEPOINTS.is_file(), f"no {_CODEPOINTS}: run `npm run fonts` in frontend/"
    shipped = json.loads(_CODEPOINTS.read_text(encoding="utf-8"))
    for dashed, codepoint in written:
        name = dashed.replace("-", "_")
        assert name in shipped, (
            f"app.css draws --icon-{dashed}, but {name!r} is not in the icon font. "
            "Add it to frontend/src/lib/design/icons.ts and run `npm run fonts`."
        )
        assert shipped[name] == codepoint, (
            f"--icon-{dashed} is written as {codepoint!r} and the font ships {shipped[name]!r}."
        )
