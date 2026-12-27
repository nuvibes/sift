# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person a press made goes with that press's Undo, unless something else is kept for them."""

from __future__ import annotations

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.catalog.holding import held_among
from sift.kernel.access.catalog.people import person_is_bare_on, remove_person_on
from sift.kernel.access.sentences import many
from sift.kernel.changes import About, announce, who_may_see_this_thing
from sift.kernel.db import Connection

#: On a press's record: it made the person it is about, so its Undo lets them go.
MADE_FOR_THIS = "made_person"

#: The acts that are the press itself and its Undo: a naming's record, a join's, the join and the
#: name it wrote taken off. What any of them left standing is a row, and a row holds; a removal
#: leaves none.
_THE_PRESS = ("decided", "linked", "unlinked", "removed")

_FILED = "SELECT COUNT(*) AS total FROM asset_people WHERE person_id = ?"


def _stays(name: str, files: int) -> str:
    if files == 0:
        return f"{name} stays, because another name or a username is kept for {name}"
    counted = "1 file is" if files == 1 else f"{many(files)} files are"
    return f"{name} stays, because {counted} filed for {name}"


async def let_go_of_made_on(connection: Connection, person_id: str, name: str) -> tuple[bool, str]:
    """Whether the person went, and what to tell whoever pressed Undo."""
    if not await person_is_bare_on(connection, person_id):
        row = await (await connection.execute(_FILED, (person_id,))).fetchone()
        return False, _stays(name, int(row["total"]) if row is not None else 0)
    # Everything else that holds a person: a face, a rating, a share, what a pack gave.
    if await held_among(connection, "person", [person_id], not_acts=_THE_PRESS):
        return False, f"{name} stays, because something else in your library is kept for {name}"
    announce(await who_may_see_this_thing(connection, "person", person_id), About.LIBRARY)
    await gone_from_hidden.keep(connection, "person", person_id)
    await remove_person_on(connection, person_id)
    return True, f"{name} is removed too, because nothing else was filed for {name}"
