# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping

import pytest

from sift.kernel import wiring
from sift.kernel.access import history  # noqa: F401
from sift.kernel.access import sentences as say
from sift.kernel.access.history_faces import _faces_found
from sift.kernel.access.history_sources import NOT_SAID_ON_A_FILE, SAID_ON_A_FILE
from sift.kernel.db import registered_point_reads
from sift.kernel.jobs.worker_pool import (
    by_itself_job_types,
    counted_as,
    registered_job_names,
    registered_product_carriers,
)
from sift.kernel.ledger import VERBS
from sift.slices import importing
from sift.slices.music import MUSIC_LOOKUP
from sift.slices.stash_boxes import STASH_SCAN
from sift.testing.authz import booted

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_LEDGER = "ledger:"
_READ = "history."


def unsaid(
    passes: Iterable[str], said: Mapping[str, object], excused: Mapping[str, str]
) -> list[str]:
    return sorted({one for one in passes if one not in said and one not in excused})


def stale(
    passes: Collection[str], said: Mapping[str, object], excused: Mapping[str, str]
) -> list[str]:
    return sorted(name for name in (*said, *excused) if name not in passes)


def unread(
    said: Mapping[str, Iterable[str]], reads: Collection[str], verbs: Collection[str]
) -> list[str]:
    wrong: list[str] = []
    for name, sources in said.items():
        named = tuple(sources)
        if not named:
            wrong.append(f"{name}: names nothing")
        for source in named:
            if source.startswith(_LEDGER):
                if source.removeprefix(_LEDGER) not in verbs:
                    wrong.append(f"{name}: {source}")
            elif not (source.startswith(_READ) and source in reads):
                wrong.append(f"{name}: {source}")
    return sorted(wrong)


def unreasoned(excused: Mapping[str, str]) -> list[str]:
    return sorted(name for name, why in excused.items() if not why.strip())


@pytest.fixture(scope="module")
def passes(tmp_path_factory: pytest.TempPathFactory) -> frozenset[str]:
    with booted(tmp_path_factory.mktemp("passes")) as client:
        products = wiring.part_of_app(client.app, importing.PRODUCTS)  # type: ignore[arg-type]
        offered = {*products.keys(), *(one.key for one in products.readings())}
        names = registered_job_names()
        claimed = {
            *by_itself_job_types(),
            *registered_product_carriers(),
            *(job_type for job_type, name in names.items() if counted_as(job_type) != name),
        }
    return frozenset({*offered, *claimed, STASH_SCAN, MUSIC_LOOKUP})


@pytest.mark.regression
def test_every_pass_over_a_file_names_what_says_it_ran(passes: frozenset[str]) -> None:
    assert len(passes) > 10, f"the started application offered too few passes to be read: {passes}"
    missing = unsaid(passes, SAID_ON_A_FILE, NOT_SAID_ON_A_FILE)
    assert not missing, (
        "these passes over a file name nothing that says on its History that they ran; name the"
        " reads in `history_sources.SAID_ON_A_FILE`, or the reason in `NOT_SAID_ON_A_FILE`: "
        + ", ".join(missing)
    )
    gone = stale(passes, SAID_ON_A_FILE, NOT_SAID_ON_A_FILE)
    assert not gone, "declared for a pass the application does not offer: " + ", ".join(gone)


def test_every_declared_source_is_a_history_read_or_a_ledger_act() -> None:
    wrong = unread(SAID_ON_A_FILE, registered_point_reads(), VERBS)
    assert not wrong, "these name no History read and no ledger verb: " + "; ".join(wrong)
    assert not unreasoned(NOT_SAID_ON_A_FILE), "an excuse with no reason"
    both = sorted(set(SAID_ON_A_FILE) & set(NOT_SAID_ON_A_FILE))
    assert not both, f"declared both said and not said: {both}"


def test_a_made_up_pass_with_nothing_said_is_refused() -> None:
    said = {"thumbnails": ("history.derivatives",)}
    assert unsaid({"thumbnails", "invented_pass"}, said, {}) == ["invented_pass"]
    assert unsaid({"invented_pass"}, said, {"invented_pass": "a reason"}) == []
    assert stale({"faces"}, said, {}) == ["thumbnails"]
    reads = {"history.derivatives"}
    assert unread({"music": ("history.nothing_here",)}, reads, {"scanned"}) == [
        "music: history.nothing_here"
    ]
    assert unread({"music": ("ledger:hummed",)}, reads, {"scanned"}) == ["music: ledger:hummed"]
    assert unread({"music": ("downloads",)}, {"downloads"}, set()) == ["music: downloads"]
    assert unread({"music": ()}, reads, set()) == ["music: names nothing"]
    assert unread(said, reads, set()) == []
    assert unreasoned({"invented_pass": "  "}) == ["invented_pass"]


FILE = say.thing("asset", "a1", "holiday.mp4")

PRESSED_LINES: Mapping[str, Callable[[str], say.Line]] = {
    "history.derivatives": lambda by: say.made_ready(FILE, ["thumb"], by=by),
    "history.left_out": lambda by: say.could_not(FILE, "faces", again=False, by=by),
    "ledger:scanned": lambda by: say.fingerprinted_by(by, FILE, empty=False),
    "history.music_fingerprint": lambda by: say.music_fingerprinted(FILE, empty=False, by=by),
    "history.music_lookup": lambda by: say.acoustid_answered(FILE, "nothing", by=by),
    "history.face_scan": lambda by: say.looked_for_faces(FILE, 0, (), by=by),
    "ledger:face_run": lambda by: say.looked_for_faces(FILE, 0, (), by=by),
    "history.indexed": lambda by: say.read_its_meaning(FILE, by=by),
    "history.watermark_scan": lambda by: say.watermark_none(FILE, by=by),
    "history.watermark_read": lambda by: say.watermark_found(
        FILE, "site", "quillmark", "Quillhouse", None, filed=True, by=by
    ),
    "history.details_read": lambda by: say.details_read(FILE, by=by, again=True),
    "history.asked": lambda by: say.asked_and_found_nothing("Quillbox", FILE, by=by),
    "history.asked_waiting": lambda by: say.asked_and_waiting("Quillbox", FILE, by=by),
}

NOT_PRESSED_LINES: Mapping[str, str] = {
    "history.enriched": "the stash-box's own act on the file, said by the box, with whether a"
    " person applied its answer",
    "ledger:song_named": "the song's own line, said by the service that named it",
}


def unpressed(
    said: Mapping[str, Iterable[str]],
    pressed: Mapping[str, object],
    excused: Mapping[str, str],
) -> list[str]:
    named = {source for sources in said.values() for source in sources}
    return sorted(one for one in named if one not in pressed and one not in excused)


def test_every_line_a_pass_says_has_a_form_for_a_press() -> None:
    missing = unpressed(SAID_ON_A_FILE, PRESSED_LINES, NOT_PRESSED_LINES)
    assert not missing, (
        "these lines say a pass ran and have no form that names who pressed it; give the sentence"
        " function a `by` (`sentences.had_sift`) and name it in PRESSED_LINES: "
        + ", ".join(missing)
    )
    for source, line in PRESSED_LINES.items():
        words = say.text_of(line("Wren Halloway"))
        assert words.startswith("Wren Halloway had Sift "), f"{source}: {words}"
    assert not unreasoned(NOT_PRESSED_LINES), "an excuse with no reason"


def test_a_made_up_line_with_no_pressed_form_is_refused() -> None:
    said = {"faces": ("history.face_scan", "history.invented")}
    assert unpressed(said, {"history.face_scan": None}, {}) == ["history.invented"]
    assert unpressed(said, {"history.face_scan": None}, {"history.invented": "a reason"}) == []


def test_the_scan_line_says_each_of_the_three_kinds_of_face() -> None:
    rows = [
        {"person_id": None, "name": None, "pile_id": "pile-1", "attribution": None},
        {"person_id": "p-2", "name": "Ada Lumen", "pile_id": None, "attribution": "suggested"},
        {"person_id": "p-1", "name": "Neve Alder", "pile_id": None, "attribution": "matched"},
        {"person_id": "p-1", "name": "Neve Alder", "pile_id": None, "attribution": "suggested"},
    ]
    line = _faces_found(rows)  # type: ignore[arg-type]
    assert say.text_of(line) == "Neve Alder, a face that may be Ada Lumen and a face"
    assert [one.text for one in line[2:5]] == ["a face", " that may be ", "Ada Lumen"]
    assert [(one.kind, one.id, one.href) for one in say.things_in(line)] == [
        ("person", "p-1", None),
        ("faces", "p-2", "/organize/known-people/p-2?show=suggested"),
        ("person", "p-2", None),
        ("face_pile", "pile-1", None),
    ]
    assert say.text_of(_faces_found(rows, asks=False)) == "Neve Alder and 2 faces"  # type: ignore[arg-type]
