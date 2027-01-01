# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

HAS_A_PRESENT_COPY = (
    "EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id AND l.status = 'present')"
)
