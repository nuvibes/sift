# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every sentence an older version of Sift stored in a receipt is said in today's words.

A receipt keeps the title and the line under it as they were written, so each shape a released
version wrote is held here, as it was stored, and read the way History reads it. Two checks: no
reading keeps a pronoun or a "this file", and no phrase of the table is one no stored shape needs.
"""

from __future__ import annotations

import re

import pytest

from sift.kernel.access import sentences_retired
from sift.kernel.access.sentences import today_words
from sift.kernel.tests.test_history_names_and_links import _old_and_now
from tests.gates.test_no_provenance_line_says_them_or_this import refused

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_NO_FILE = " No file is touched and nothing is deleted."

#: The titles and the lines under them, as versions 0.2.0 to 0.2.4 stored them, and the phrases
#: older ones did.
STORED: tuple[str, ...] = (
    # --- faces
    f"Sift learns from it. Taking this back takes the name off it, and removes the pictures.{_NO_FILE}",
    f"Sift learns from them. Taking this back takes the name off them, and removes the pictures.{_NO_FILE}",
    "Sift learns from them. Taking this back leaves them waiting under Needs your input, as before,"
    f" and removes the pictures.{_NO_FILE}",
    "Sift added 14 faces it recognized as Neve Alder to their reference pictures",
    "Each was recognized at 80% or more, and 12 faces of Neve Alder were confirmed by people. Undo"
    " takes the name off every one, takes them out of the reference pictures and asks you about"
    f" them under Needs your input.{_NO_FILE}",
    "It was recognized at 80% or more, and 1 face of Neve Alder was confirmed by people. Undo takes"
    " the name off it, takes it out of the reference pictures and asks you about it under Needs"
    f" your input.{_NO_FILE}",
    "Until now it waited under Needs your input, and Undo puts it back there.",
    "Until now they waited under Needs your input, and Undo puts them back there.",
    "Undo takes the name off and asks you about them under Needs your input.",
    "Until now 3 of them waited under Needs your input. Undo takes the name off every one and asks"
    " you about them there.",
    "The Undo left no picture of Neve Alder, and 3 questions about them went back to nobody",
    "They are asked about again once Neve Alder has a picture. Undo puts them back under Needs your"
    f" input now.{_NO_FILE}",
    "It no longer looks enough like Neve Alder to ask about: under 40%. Undo puts it back under"
    f" Needs your input.{_NO_FILE}",
    "They no longer look enough like Neve Alder to ask about: under 40%. Undo puts them back under"
    f" Needs your input.{_NO_FILE}",
    "9 faces are now Confirmed, and Sift learned from 4 faces of them. The other 2 faces in them are"
    " waiting under Needs your input. Taking this back takes the name off all of them and removes"
    f" the pictures.{_NO_FILE}",
    "They were waiting under Needs your input. Taking this back puts the name on them again, as it"
    f" was, and lets Sift offer it there in future.{_NO_FILE}",
    f"Sift learned from 4 faces of theirs. Taking this back leaves the faces as they were.{_NO_FILE}",
    "The face in them is named as another person. Taking this back puts Neve Alder on them again."
    f"{_NO_FILE}",
    "3 faces from that group will not be offered again. Nothing was deleted and no file was touched.",
    "Sift keeps no more of its own picks of a person than the faces you confirmed of them. The faces"
    " keep the name; no file is touched.",
    "Undo clears the name from every one and asks you about them again.",
    "Sift won't offer it as Neve Alder again.",
    "You named its group as Neve Alder.",
    "You named their groups as Neve Alder.",
    "Undo lets Sift ask about that appearance again.",
    "Undo lets Sift ask about those appearances again.",
    "Sift compared one of that person's faces.",
    "Neve Alder had more of the faces it recognized than of the faces you confirmed.",
    # --- files, Sites and usernames
    "Undo removes what was recorded about it.",
    "pier.mp4 has the same fingerprint as this file.",
    "Undo removes the tag from this file, and Sift won't add it again.",
    "Sift filed it under wren.",
    "Learned this username's number from 3 pictures.",
    "Carried from pier.mp4, which is identical to it on the fingerprint. Undo puts this file back as"
    " it was and leaves the other copies alone. 2 more were carried with it.",
    "Carried from a copy of this file, which is identical to it on the fingerprint. Undo puts this"
    " file back as it was and leaves the other copies alone. 1 more was carried with it.",
    "All 3 files were kept, and these will not be raised again.",
    "pier.mp4 carries the same song. Undo takes the name off this file and keeps it off.",
    "Undo puts every one of them back to the name it had.",
    "Took off 2 people. Removed 1 tag that nothing else held. Undo puts them all back.",
    "12 files moved to wren on Harbor. The Site Pier keeps the rest. Undo puts the Site back with"
    " its files.",
    "Undo asks about it again.",
    "The files under this username are now theirs. Taking this back takes the username and its files"
    " off this person, and the other name it gave them. The person stays.",
)


@pytest.mark.parametrize("stored", STORED)
def test_a_stored_shape_names_its_things_today(stored: str) -> None:
    now = today_words(stored)

    assert refused(now) is None, f"{now!r} says {refused(now)!r}"
    assert "Taking this back" not in now
    # Reading twice is reading once.
    assert today_words(now) == now


def test_no_phrase_of_the_table_is_one_no_stored_shape_needs() -> None:
    """Each phrase met, in the table's own order: one after another that has already said its words
    is never reached."""
    met: set[re.Pattern[str]] = set()
    for text in (*STORED, *(old for old, _now in _old_and_now())):
        for shape, now in sentences_retired._RETIRED:
            text, times = shape.subn(now, text)
            if times:
                met.add(shape)

    unmet = [shape.pattern for shape, _now in sentences_retired._RETIRED if shape not in met]
    assert not unmet, "\n".join(unmet)
