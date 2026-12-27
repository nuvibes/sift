# SPDX-License-Identifier: AGPL-3.0-or-later
"""The waits of a swap that was cut off: the guest's dials, and when each side asks for a token."""

from __future__ import annotations

import pytest

from sift.slices.swap import handshake
from sift.slices.swap.guest import redial_gap


@pytest.mark.unit
def test_a_cut_off_guest_dials_at_growing_gaps_and_asks_for_a_token_after_the_host_has_one() -> (
    None
):
    first, most = handshake.RETRY_SECONDS, handshake.REDIAL_GAP_MOST
    gaps = [redial_gap(failures, first, most) for failures in range(1, 9)]
    assert gaps == [10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0, 300.0]
    assert redial_gap(10_000, first, most) == most
    # The two sides see the cut up to a watchdog apart, and the host needs a try to host anew.
    apart = handshake.WATCHDOG_SECONDS + handshake.RETRY_SECONDS
    assert handshake.REHOST_AFTER_SECONDS + apart <= handshake.REJOIN_AFTER_SECONDS
    assert (handshake.REHOST_AFTER_SECONDS, handshake.REJOIN_AFTER_SECONDS) == (300.0, 330.0)
