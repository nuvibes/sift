# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cancel all, with a swap still waiting for a worker."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel.jobs import JobQueue
from sift.slices.swap import lock
from sift.slices.swap import session as swap
from sift.slices.swap.tests.test_session import _database, _Hoster, _sessions, _start_host


@pytest.mark.integration
@pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13")
async def test_cancel_all_takes_down_the_hosting_of_a_swap_still_waiting(tmp_path: Path) -> None:
    database = await _database(tmp_path / "s.sqlite3")
    hoster = _Hoster()
    queue = JobQueue(database)
    sessions = _sessions(database, tmp_path, hoster=hoster, jobs=queue)
    swap.register_handlers(sessions)
    queue.listen_for_settled(swap.SWAP_SESSION, sessions.on_settled)
    try:
        started = await _start_host(sessions)
        assert sessions.any_live()

        assert (await queue.cancel_everything()).rows == 1

        row = await sessions.row(started.session_id)
        assert row is not None and (row.state, row.end_reason) == ("ended", swap.ENDED_BY_YOU)
        assert not sessions.any_live() and hoster.stopped == ["tunnel-host"]
    finally:
        await database.close()
