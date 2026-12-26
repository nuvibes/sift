# SPDX-License-Identifier: AGPL-3.0-or-later
"""When work reads Paused: the one rule behind Activity's rows and the rows on Tasks."""

from __future__ import annotations

import pytest

from sift.kernel.jobs import register_handler
from sift.kernel.jobs.holding import Pause

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("clean_handlers")]

FACES = ("faces",)
PAIR = ("faces", "watermarks")


@pytest.mark.parametrize(
    ("pause", "types", "live", "own", "paused"),
    [
        (Pause(), ["scan"], [("scan", ())], (), False),
        (Pause(everything=True), ["scan"], [], (), True),
        (Pause(types=frozenset({"scan"})), ["scan"], [], (), True),
        # Its own pause holds whatever another pass's run still does for it.
        (Pause(types=frozenset({"scan"})), ["scan"], [("run", FACES)], (), True),
        (Pause(types=frozenset({"scan"})), ["scan", "probe"], [], (), False),
        (Pause(types=frozenset({"scan"})), ["scan", "probe"], [("scan", ())], (), True),
        (Pause(types=frozenset({"scan"})), ["scan", "probe"], [("probe", ())], (), False),
        # A run is held only once every product it makes is.
        (Pause(products=frozenset(FACES)), ["find"], [("run", PAIR)], (), False),
        (Pause(products=frozenset(PAIR)), ["find"], [("run", PAIR)], (), True),
        # Held by another pass's run, it is that pass's to resume.
        (Pause(types=frozenset({"run"})), ["find"], [("run", FACES)], (), False),
        (Pause(types=frozenset({"run"})), ["find"], [("run", FACES)], ("run",), True),
        (Pause(), [], [], (), False),
    ],
)
def test_what_reads_paused(
    pause: Pause,
    types: list[str],
    live: list[tuple[str, tuple[str, ...]]],
    own: tuple[str, ...],
    paused: bool,
) -> None:
    assert pause.covers(types, live, own) is paused


def test_work_a_person_is_watching_is_not_paused_with_everything() -> None:
    async def nothing(_context: object) -> None:
        return None

    register_handler("watched_swap", nothing, name="Swapping", watched=True)

    assert not Pause(everything=True).covers(["watched_swap"], [("watched_swap", ())])
    assert Pause(types=frozenset({"watched_swap"})).covers(["watched_swap"], [])
