# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the triggers on a hidden thing read of its files, and the step of each kind they call."""

from __future__ import annotations

from sift.kernel.access import visibility_deferred, visibility_hiding, visibility_owing
from sift.kernel.access.visibility_tables import (
    _HIDING_TABLES,
    _MEMBERS_OF,
    _ONE_USER_IN_ROOT,
    _ONE_USER_UNDER_FOLDER,
    _filled,
)

# Many files: `DEFER_FROM` or more pairs, read no further than that.
_MANY = "((SELECT COUNT(*) FROM (SELECT 1 FROM (<<PAIRS>>) LIMIT <<N>>)) >= <<N>>)".replace(
    "<<N>>", str(visibility_deferred.DEFER_FROM)
)
# Of a thing with a kept count of its own, read off the count: either way of deciding is exact,
# so a count off by what is owed only decides a large change in its press.
_MANY_COUNTED = (
    "(COALESCE((SELECT permitted FROM viewer_entity_counts WHERE user_id = <<ROW>>.user_id"
    " AND kind = '<<KIND>>' AND object_id = <<ROW>>.<<COLUMN>>), 0) >= <<N>>)"
).replace("<<N>>", str(visibility_deferred.DEFER_FROM))

# Said of a hide of few files too: the verdict before it leaves none, and one it left shown would be
# held back here with nothing owed for it.
_CONCEALED = (
    "UPDATE viewer_assets SET concealed = 1 WHERE user_id = NEW.user_id AND concealed = 0"
    " AND asset_id IN (<<FILES>>)"
)

_KIND_OF = {"root_user_state": "root", "folder_user_state": "folder"} | {
    table: kind for kind, (table, _column) in _HIDING_TABLES.items()
}


def _reach(members: str, row: str, column: str) -> str:
    return members.format(user=row + ".user_id", object=row + "." + column)


def _many_of(kind: str, column: str, members: str, row: str) -> str:
    if kind == "root":
        return _MANY.replace("<<PAIRS>>", _reach(members, row, column))
    return _filled(_MANY_COUNTED, ROW=row, KIND=kind, COLUMN=column)


def hide_steps() -> list[tuple[str, list[str]]]:
    """After a hide's few files are decided, a step a kind: many are owed to the counts and then
    held back."""
    made: list[tuple[str, list[str]]] = []
    for table, column, members in _hidden_things():
        kind = _KIND_OF[table]
        many = _many_of(kind, column, members, "NEW")
        # Never staged: a staged row costs as much as the one it hides.
        files = _reach(members, "NEW", column).replace(
            "SELECT DISTINCT NEW.user_id AS user_id,", "SELECT", 1
        )
        # None of few, as a limit: a filter reads every file to keep none.
        lost = f"{files} LIMIT -({many})"
        body = [
            *visibility_owing.lost("= NEW.user_id", lost, many, still_theirs=True),
            _filled(_CONCEALED, FILES=files),
        ]
        made.append((visibility_hiding.STEP + kind, body))
    return made


def _hidden_things() -> list[tuple[str, str, str]]:
    """Each table of things a User hides, its thing's column, and the pairs of a thing."""
    return [
        ("root_user_state", "root_id", _ONE_USER_IN_ROOT.replace("{root}", "{object}")),
        ("folder_user_state", "folder_id", _ONE_USER_UNDER_FOLDER.replace("{folder}", "{object}")),
        *((table, column, _MEMBERS_OF[kind]) for kind, (table, column) in _HIDING_TABLES.items()),
    ]
