# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    A_RECAP,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("GET", "/api/insights/path"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/insights"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/insights/visits"): Case(Policy.AUTHENTICATED),
    ("DELETE", "/api/insights/history"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/insights/recaps"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/insights/recaps/{recap_id}"): Case(
        Policy.AUTHENTICATED, params={"recap_id": A_RECAP}, answers_anyway=404
    ),
    ("POST", "/api/insights/recaps/{recap_id}/dismiss"): Case(
        Policy.AUTHENTICATED, params={"recap_id": A_RECAP}, answers_anyway=404
    ),
    ("POST", "/api/insights/recaps/{recap_id}/video"): Case(
        Policy.AUTHENTICATED, params={"recap_id": A_RECAP}, answers_anyway=404
    ),
    ("GET", "/api/insights/recaps/{recap_id}/session"): Case(
        Policy.AUTHENTICATED, params={"recap_id": A_RECAP}, answers_anyway=404
    ),
    ("GET", "/api/insights/recaps/{recap_id}/keep"): Case(
        Policy.ADMIN, params={"recap_id": A_RECAP}, answers_anyway=404
    ),
    ("PUT", "/api/insights/recaps/{recap_id}/left-out"): Case(
        Policy.AUTHENTICATED, params={"recap_id": A_RECAP}, body={"ids": []}, answers_anyway=404
    ),
    ("GET", "/{path:path}"): Case(Policy.PUBLIC, params={"path": ""}),
}
