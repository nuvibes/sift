# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Refused:
    call: str
    faulty: Callable[[str, str], bool]
    instead: str
    home: str = ""


_METHOD = re.compile(r"\.method\(\)|['\"](?:GET|POST|PUT|PATCH|DELETE)['\"]")

REFUSED = {
    "an address pinned to its end": Refused(
        r"\.(?:toHaveURL|waitForURL)\(",
        lambda given, _after: re.search(r"\$(?:/[a-z]*|[`'\"]\))[\s,]*$", given) is not None,
        "the application may add a query or a # to any address, so a pattern that ends in $ fails on "
        "a page that is right. End a path with (?:[?#]|$) and a value with \\b",
    ),
    "the first match on the whole page": Refused(
        r"\bpage\s*\.getBy\w+\(",
        lambda _given, after: re.match(r"\s*\.(?:first|last)\(\)", after) is not None,
        "the sidebar and the toolbar hold buttons of the same name, and first() takes theirs. Name "
        "the part of the page: page.getByRole('main').getByRole(...), or drop first() where one is "
        "drawn",
    ),
    "a read of all matches that waits for none": Refused(
        r"\.evaluateAll\(",
        lambda _given, _after: True,
        "evaluateAll answers [] for what is not drawn yet. Use readAll() from ./settled, or "
        "readAny() where nothing being there is an answer",
        home="settled.ts",
    ),
    "a wait for any request of this shape": Refused(
        r"\.waitFor(?:Request|Response)\(",
        lambda given, _after: _METHOD.search(given) is None,
        "another request to the same address answers this wait. Ask the method too: "
        "(answer) => answer.request().method() === 'POST' && ...",
    ),
    "a wait for every animation": Refused(
        r"\.getAnimations\(",
        lambda _given, after: ".finished" in after.split(";")[0],
        "an endless animation never finishes, so this waits for the time limit. Use settled() from "
        "./settled, which leaves those out",
        home="settled.ts",
    ),
    "a drag in steps the page may not see": Refused(
        r"\.mouse\s*\.move\(",
        lambda given, _after: re.search(r"\bsteps\b", given) is not None,
        "the browser may hand the page one move for many steps. Use carried() from ./pointer, which "
        "draws a frame after each",
        home="pointer.ts",
    ),
}


def _given(text: str, opened: int) -> int:
    depth = 0
    for at in range(opened, len(text)):
        depth += {"(": 1, ")": -1}.get(text[at], 0)
        if depth == 0:
            return at
    return len(text)


def refused(folder: Path, rule: Refused) -> list[str]:
    found = []
    for path in sorted(folder.rglob("*.ts")):
        if path.relative_to(folder).as_posix() == rule.home:
            continue
        text = path.read_text(encoding="utf-8")
        for call in re.finditer(rule.call, text):
            closed = _given(text, call.end() - 1)
            if rule.faulty(text[call.end() : closed], text[closed + 1 :]):
                line = text.count("\n", 0, call.start()) + 1
                found.append(f"{path.relative_to(folder).as_posix()}:{line}")
    return found


@pytest.mark.parametrize("what", REFUSED)
def test_no_browser_test_holds(what: str) -> None:
    found = refused(E2E, REFUSED[what])
    assert not found, f"{what}: {REFUSED[what].instead}\n  " + "\n  ".join(found)


@pytest.mark.parametrize(
    ("what", "faulty", "right"),
    [
        (
            "an address pinned to its end",
            "await expect(page).toHaveURL(/\\/songs$/);",
            "await expect(page).toHaveURL(/\\/songs(?:[?#]|$)/);",
        ),
        (
            "an address pinned to its end",
            "await expect(page).toHaveURL(new RegExp(`/people/${id}$`));",
            "await expect(page).toHaveURL(new RegExp(`/people/${id}\\\\b`));",
        ),
        (
            "the first match on the whole page",
            "await page\n\t.getByRole('button', { name: words('Save') })\n\t.first()\n\t.click();",
            "await page.getByRole('main').getByRole('button', { name: 'Save' }).first().click();",
        ),
        (
            "a read of all matches that waits for none",
            "const all = await page.locator('.tile').evaluateAll((tiles) => tiles.length);",
            "const all = await readAll(page.locator('.tile'), (tiles) => tiles.length);",
        ),
        (
            "a wait for any request of this shape",
            "page.waitForResponse((one) => one.url().endsWith('/rating'));",
            "page.waitForResponse(\n(one) => one.request().method() === 'PUT' && rates(one));",
        ),
        (
            "a wait for any request of this shape",
            "page.waitForRequest('**/api/settings');",
            "page.waitForResponse(answered('POST'));",
        ),
        (
            "a wait for every animation",
            "el.getAnimations({ subtree: true }).map((one) => one.finished);",
            "el.getAnimations({ subtree: true }).length;\nawait one.finished;",
        ),
        (
            "a drag in steps the page may not see",
            "await page.mouse.move(from.x, from.y + 6, { steps: 6 });",
            "await page.mouse.move(from.x, from.y);",
        ),
    ],
)
def test_what_a_browser_test_may_not_hold_is_found(
    tmp_path: Path, what: str, faulty: str, right: str
) -> None:
    (tmp_path / "made.spec.ts").write_text(f"const a = 1;\n{faulty}\n", encoding="utf-8")
    (tmp_path / "right.spec.ts").write_text(f"{right}\n", encoding="utf-8")
    assert refused(tmp_path, REFUSED[what]) == ["made.spec.ts:2"]
