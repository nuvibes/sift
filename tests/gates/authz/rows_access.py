# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    A_DECISION,
    A_DELETABLE_GUEST_USER,
    A_GROUP,
    A_GUEST_USER,
    CANCELABLE_JOB,
    FAILED_JOB,
    WEBSOCKET,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("GET", "/health"): Case(Policy.PUBLIC),
    ("GET", "/api/auth/status"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/setup"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/login"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/password/check"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/logout"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/auth/me"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/password"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/unlock-secrets"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/auth/pin"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/lock"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/unlock"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/unlock/password"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/again"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/auth/again"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/auth/codes"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/codes"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/codes/offer"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/codes/off"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/master-key"): Case(Policy.ADMIN),
    ("GET", "/api/auth/failed"): Case(Policy.ADMIN),
    ("GET", "/api/auth/sessions"): Case(Policy.AUTHENTICATED),
    ("DELETE", "/api/auth/sessions/{session_id}"): Case(
        Policy.AUTHENTICATED, params={"session_id": "no-such-session"}, answers_anyway=404
    ),
    ("POST", "/api/auth/invite/look"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/invite"): Case(Policy.PUBLIC),
    ("GET", "/api/auth/users"): Case(Policy.ADMIN),
    ("POST", "/api/auth/users/{user_id}/invite"): Case(
        Policy.ADMIN, params={"user_id": A_GUEST_USER}
    ),
    ("DELETE", "/api/auth/users/{user_id}/invite"): Case(
        Policy.ADMIN, params={"user_id": A_GUEST_USER}
    ),
    ("POST", "/api/auth/users/{user_id}/sign-out"): Case(
        Policy.ADMIN, params={"user_id": A_GUEST_USER}
    ),
    ("POST", "/api/auth/sign-out-everyone"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/auth/users"): Case(Policy.ADMIN),
    ("POST", "/api/auth/users/generate"): Case(Policy.ADMIN),
    ("POST", "/api/auth/users/{user_id}/username"): Case(
        Policy.AUTHENTICATED, params={"user_id": A_GUEST_USER}
    ),
    ("PUT", "/api/auth/users/{user_id}/disabled"): Case(
        Policy.ADMIN, params={"user_id": A_GUEST_USER}
    ),
    ("POST", "/api/auth/users/{user_id}/password"): Case(
        Policy.ADMIN, params={"user_id": A_GUEST_USER}
    ),
    ("DELETE", "/api/auth/users/{user_id}"): Case(
        Policy.ADMIN, params={"user_id": A_DELETABLE_GUEST_USER}, destructive=True
    ),
    ("GET", "/api/sharing/users"): Case(Policy.ADMIN),
    ("GET", "/api/sharing"): Case(Policy.ADMIN),
    ("GET", "/api/sharing/sources"): Case(Policy.ADMIN),
    ("GET", "/api/sharing/granted"): Case(Policy.ADMIN, query={"user": A_GUEST_USER}),
    ("GET", "/api/sharing/granted/things"): Case(
        Policy.ADMIN, query={"user": A_GUEST_USER, "kind": "folder", "effect": "share"}
    ),
    ("GET", "/api/sharing/hidden-by"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/sharing/on"): Case(
        Policy.ADMIN, body={"things": [{"object_type": "global", "object_id": None}]}
    ),
    ("PUT", "/api/sharing"): Case(Policy.ADMIN),
    ("POST", "/api/sharing/revoke"): Case(Policy.ADMIN),
    ("PUT", "/api/sharing/selection"): Case(Policy.ADMIN),
    ("POST", "/api/sharing/selection/revoke"): Case(Policy.ADMIN),
    ("GET", "/api/sharing/groups"): Case(Policy.ADMIN),
    ("POST", "/api/sharing/groups"): Case(Policy.ADMIN, body={"name": "Seeded group"}),
    ("GET", "/api/sharing/groups/on"): Case(Policy.ADMIN, query={"object_type": "global"}),
    ("PUT", "/api/sharing/groups/grants"): Case(Policy.ADMIN),
    ("POST", "/api/sharing/groups/grants/revoke"): Case(Policy.ADMIN),
    ("PUT", "/api/sharing/groups/grants/selection"): Case(Policy.ADMIN),
    ("POST", "/api/sharing/groups/grants/selection/revoke"): Case(Policy.ADMIN),
    ("GET", "/api/sharing/groups/{group_id}"): Case(Policy.ADMIN, params={"group_id": A_GROUP}),
    ("GET", "/api/sharing/groups/{group_id}/things"): Case(
        Policy.ADMIN, params={"group_id": A_GROUP}
    ),
    ("GET", "/api/sharing/groups/{group_id}/losing"): Case(
        Policy.ADMIN, params={"group_id": A_GROUP}
    ),
    ("PUT", "/api/sharing/groups/{group_id}"): Case(
        Policy.ADMIN, params={"group_id": A_GROUP}, body={"name": "Renamed group"}
    ),
    ("DELETE", "/api/sharing/groups/{group_id}"): Case(
        Policy.ADMIN, params={"group_id": A_GROUP}, destructive=True
    ),
    ("PUT", "/api/sharing/groups/{group_id}/members"): Case(
        Policy.ADMIN, params={"group_id": A_GROUP}, body={"user_ids": [A_GUEST_USER]}
    ),
    ("DELETE", "/api/sharing/groups/{group_id}/members/{user_id}"): Case(
        Policy.ADMIN, params={"group_id": A_GROUP, "user_id": A_GUEST_USER}
    ),
    ("GET", "/api/settings"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/settings"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/settings/interface"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/settings/interface"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/workbench"): Case(Policy.ADMIN),
    ("POST", "/api/workbench/decisions/{decision_id}/undo"): Case(
        Policy.ADMIN, params={"decision_id": A_DECISION}
    ),
    ("POST", "/api/ledger/{event_id}/undo-all"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}
    ),
    ("POST", "/api/ledger/{event_id}/undo-run"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}, answers_anyway=404
    ),
    ("GET", "/api/ledger"): Case(Policy.ADMIN),
    ("GET", "/api/ledger/{event_id}/files"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}, answers_anyway=404
    ),
    ("GET", "/api/jobs"): Case(Policy.ADMIN),
    ("GET", "/api/jobs/glance"): Case(Policy.ADMIN),
    ("GET", "/api/jobs/{job_id}/steps"): Case(Policy.ADMIN, params={"job_id": FAILED_JOB}),
    ("POST", "/api/jobs/{job_id}/retry"): Case(Policy.ADMIN, params={"job_id": FAILED_JOB}),
    ("POST", "/api/jobs/{job_id}/cancel"): Case(Policy.ADMIN, params={"job_id": CANCELABLE_JOB}),
    ("POST", "/api/jobs/retry-failed"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/jobs/clear-failed"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/jobs/pause"): Case(Policy.ADMIN, body={}),
    ("POST", "/api/jobs/resume"): Case(Policy.ADMIN, body={}),
    ("POST", "/api/jobs/resume-all"): Case(Policy.ADMIN),
    ("POST", "/api/jobs/cancel-work"): Case(Policy.ADMIN, destructive=True, body={"type": "scan"}),
    ("POST", "/api/jobs/cancel-all"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/jobs/retry-canceled"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/jobs/clear-canceled"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/jobs/turbo-mode"): Case(Policy.ADMIN, body={"on": False}),
    ("POST", "/api/jobs/in-use"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/live"): Case(Policy.AUTHENTICATED),
    (WEBSOCKET, "/api/live/stream"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/jobs/rebuild-thumbnails"): Case(Policy.ADMIN),
    ("POST", "/api/jobs/rebuild-thumbnails"): Case(Policy.ADMIN),
    ("GET", "/api/jobs/rebuild-previews"): Case(Policy.ADMIN),
    ("POST", "/api/jobs/rebuild-previews"): Case(Policy.ADMIN),
    ("GET", "/api/tasks"): Case(Policy.ADMIN),
    ("POST", "/api/tasks/run-all"): Case(Policy.ADMIN, body={"tasks": ["scan"]}),
    ("POST", "/api/tasks/{task_id}/run"): Case(
        Policy.ADMIN, params={"task_id": "backup"}, body={"at": "quiet"}
    ),
}
