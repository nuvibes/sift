# SPDX-License-Identifier: AGPL-3.0-or-later
"""The readers whose kept counts hold files they have since lost: a write that takes many files from
one owes those files to their counts and names them here, in place of dropping the counts. Until
the pages behind it fold the last of them, every read of the counts takes off what is owed
(`visibility_due`)."""

from __future__ import annotations

from sift.kernel.access import visibility_tables as vt

#: The readers whose counts hold files they have since lost. `theirs` 1: read from the files still
#: theirs, the smaller read where no more of those are left than are owed.
CREATE = """
CREATE TABLE IF NOT EXISTS visibility_owing (
  user_id TEXT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  theirs  INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID
"""
COLUMNS = ("theirs",)
CLEAR = "DELETE FROM visibility_owing"
#: A reader whose last owed file was folded reads their counts as they are kept.
PAID = (
    "DELETE FROM visibility_owing WHERE NOT EXISTS (SELECT 1 FROM visibility_owed o"
    " WHERE o.owed = 1 AND o.user_id = visibility_owing.user_id)"
)

# A reader losing many files in a write: named here, each file owed with the answer the counts hold,
# before its row goes or is held back. A file this write already recorded keeps what was recorded;
# one past the reader's refill is counted by it. Last, so a reader who loses nothing is not named.
_OWED = (
    "INSERT INTO visibility_owed (asset_id, user_id, concealed, owed)"
    " SELECT v.asset_id, v.user_id, v.concealed, 1 FROM viewer_assets v"
    " WHERE v.user_id <<IS_READER>> AND v.asset_id IN (<<FILES>>)<<LOST>> AND <<WHEN>>"
    " AND NOT EXISTS (SELECT 1 FROM visibility_refill"
    " WHERE user_id = v.user_id AND v.asset_id > after)"
    " ON CONFLICT DO NOTHING"
)
#: Whether no more files are left to `<<WHO>>` than a write owes: `<<WEIGHED>>` is twice the files
#: it takes and once those it holds back, which are still theirs.
FEWER_LEFT = (
    "(<<WEIGHED>> >= COALESCE((SELECT s.permitted FROM viewer_stats s"
    " WHERE s.user_id = <<WHO>>), 0))"
)
#: The step that names a reader, called last: one who loses nothing is not named.
STEP = "owing"
CREATE_STEP = (
    "CREATE VIEW IF NOT EXISTS visibility_step_owing (user_id, weighed)"
    " AS SELECT NULL, NULL WHERE 0"
)
STEP_BODY = (
    vt._filled(
        "INSERT INTO visibility_owing (user_id, theirs) SELECT NEW.user_id, <<FEWER_LEFT>>"
        " WHERE EXISTS (SELECT 1 FROM visibility_owed WHERE user_id = NEW.user_id AND owed = 1)"
        " ON CONFLICT (user_id) DO UPDATE SET theirs = MAX(theirs, excluded.theirs)",
        FEWER_LEFT=vt._filled(FEWER_LEFT, WEIGHED="NEW.weighed", WHO="NEW.user_id"),
    ),
)
_OWING = (
    "INSERT INTO visibility_step_owing (user_id, weighed) SELECT u.id, <<WEIGHED>> FROM users u"
    " WHERE u.id <<IS_READER>> AND <<WHEN>>"
)
#: What a write naming one reader takes from them: the files the statement before owed.
JUST_OWED = "changes()"
# What the counts hold of the thing `:kind`, `:id` for each User: what its move takes.
_OF_THE_THING = (
    "COALESCE((SELECT c.permitted FROM viewer_entity_counts c WHERE c.user_id = u.id"
    " AND c.kind = :kind AND c.object_id = :id), 0)"
)


def lost(
    reader: str,
    files: str,
    when: str,
    *,
    still_theirs: bool = False,
    taking: str = JUST_OWED,
    the_thing: bool = False,
) -> list[str]:
    """What the write takes from `reader` (`= NEW.user_id`, or `IN (...)`) where `when` holds:
    `files`, or with `still_theirs` those of them not in Hidden already; `taking` is how many,
    from the reader `u.id`: with `the_thing`, what the counts hold of the thing moved."""
    if the_thing:
        taking = _OF_THE_THING
    weighed = f"({taking})" if still_theirs else f"2 * ({taking})"
    return [
        vt._filled(
            one,
            IS_READER=reader,
            FILES=files,
            WHEN=when,
            WEIGHED=weighed,
            LOST=" AND v.concealed = 0" if still_theirs else "",
        )
        for one in (_OWED, _OWING)
    ]
