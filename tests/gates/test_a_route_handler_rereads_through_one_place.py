# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
E2E = REPO / "frontend" / "e2e"
ONE_PLACE = E2E / "routes.ts"

_FETCH = re.compile(r"\.fetch\(")


def bare(folder: Path, one_place: Path) -> list[str]:
    found = []
    for path in sorted(folder.rglob("*.ts")):
        if path == one_place:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if _FETCH.search(line):
                found.append(f"{path.relative_to(folder).as_posix()}:{number}")
    return found


def test_no_browser_test_reads_through_fetch_itself() -> None:
    assert bare(E2E, ONE_PLACE) == [], "read the server's answer with reread() from ./routes"


def test_the_one_place_asks_again_and_only_for_a_read() -> None:
    source = ONE_PLACE.read_text(encoding="utf-8")
    code = [line for line in source.splitlines() if not line.lstrip().startswith(("*", "/*"))]
    assert len(_FETCH.findall("\n".join(code))) == 2, "a read in reread, a write in forward"
    assert "route.fetch({ url, maxRetries: AGAIN })" in source
    assert "route.fetch({ headers: await route.request().allHeaders(), maxRetries: 0 })" in source
    assert re.search(r"^const AGAIN = [1-9]\d*;$", source, re.MULTILINE)
    assert "if (method !== 'GET') throw" in source


def test_a_bare_fetch_in_a_spec_is_found(tmp_path: Path) -> None:
    (tmp_path / "routes.ts").write_text("return route.fetch({ url });\n", encoding="utf-8")
    (tmp_path / "made.spec.ts").write_text(
        "const a = 1;\nconst answer = await route.fetch();\n", encoding="utf-8"
    )
    (tmp_path / "other.ts").write_text("const answer = await held.fetch({ url });\n", "utf-8")
    assert bare(tmp_path, tmp_path / "routes.ts") == ["made.spec.ts:2", "other.ts:1"]
