# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large restrict taken back is filed after its press, as a share made is: the press decides none
of its files, a guest sees less than is shared with them until the last page, and never more."""

from __future__ import annotations

from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_filing_whole import (
    _GRANT,
    Library,
    _filing,
    _paged,
    _pressed,
    _seen,
    _settle,
    _tag_of,
)
from sift.kernel.tests.test_visibility_filing_whole import library as library

_RESTRICT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, 'tag', ?, ?, 'restrict', 0)"
)


async def test_a_large_restrict_taken_back_is_filed_after_its_press(library: Library) -> None:
    _lib, database, guest, files = library
    tag = await _tag_of(database, files)
    await _pressed(database, _GRANT, (new_id(), "global", None, guest))
    await _settle(database)
    everything = await _seen(database, guest)
    assert everything >= set(files)
    restrict = new_id()
    await _pressed(database, _RESTRICT, (restrict, tag, guest))
    await _settle(database)
    assert await _seen(database, guest) == everything - set(files)

    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (restrict,))
    assert await _filing(database) == [("tag", tag)], "left to the pages after the press"
    assert await _seen(database, guest) == everything - set(files)
    await _paged(database, guest, everything)
    assert await _seen(database, guest) == everything
