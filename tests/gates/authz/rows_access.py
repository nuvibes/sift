# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signing in, users, sharing, settings, the workbench, jobs and tasks."""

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
    # The sign-in screen asks this before anyone has signed in.
    ("GET", "/api/auth/status"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/setup"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/login"): Case(Policy.PUBLIC),
    # The first-run admin form's strength meter asks before any session exists; it names no user.
    ("POST", "/api/auth/password/check"): Case(Policy.PUBLIC),
    ("POST", "/api/auth/logout"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/auth/me"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/password"): Case(Policy.AUTHENTICATED),
    # Puts a signed-in user's master key back after a restart, for the password sign-in takes.
    ("POST", "/api/auth/unlock-secrets"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/auth/pin"): Case(Policy.AUTHENTICATED),
    # The app lock: unlocking is reachable from a session that is already locked.
    ("POST", "/api/auth/lock"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/unlock"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/unlock/password"): Case(Policy.AUTHENTICATED),
    # User management, admin throughout: who else has a user here is a fact about the household.
    ("POST", "/api/auth/again"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/auth/again"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/auth/codes"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/codes"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/codes/offer"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/codes/off"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/auth/master-key"): Case(Policy.ADMIN),
    ("GET", "/api/auth/failed"): Case(Policy.ADMIN),
    ("GET", "/api/auth/sessions"): Case(Policy.AUTHENTICATED),
    # Only the caller's own: an id that is somebody else's is answered as one that is nobody's.
    ("DELETE", "/api/auth/sessions/{session_id}"): Case(
        Policy.AUTHENTICATED, params={"session_id": "no-such-session"}, answers_anyway=404
    ),
    # An invited guest has no session yet: the link's token is the credential, and it names nobody
    # until it is the right one.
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
    # Every other session ends, so the users the rest of the matrix signs in as would too.
    ("POST", "/api/auth/sign-out-everyone"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/auth/users"): Case(Policy.ADMIN),
    ("POST", "/api/auth/users/generate"): Case(Policy.ADMIN),
    # Renaming acts on the caller's OWN user, so it is open to every user ("you, or an admin").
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
    # Sharing, the reads included: who else something is shared with is somebody else's access.
    ("GET", "/api/sharing/users"): Case(Policy.ADMIN),
    ("GET", "/api/sharing"): Case(Policy.ADMIN),
    ("GET", "/api/sharing/sources"): Case(Policy.ADMIN),
    # What one User can see, by kind and named: somebody else's access, so an admin's alone.
    ("GET", "/api/sharing/granted"): Case(Policy.ADMIN, query={"user": A_GUEST_USER}),
    ("GET", "/api/sharing/granted/things"): Case(
        Policy.ADMIN, query={"user": A_GUEST_USER, "kind": "folder", "effect": "share"}
    ),
    # Names what the CALLER has hidden, and answers nothing while their Hidden is shut.
    ("GET", "/api/sharing/hidden-by"): Case(Policy.AUTHENTICATED),
    # The grants on several things in one request: other users' access, as the read of one is.
    ("POST", "/api/sharing/on"): Case(
        Policy.ADMIN, body={"things": [{"object_type": "global", "object_id": None}]}
    ),
    ("PUT", "/api/sharing"): Case(Policy.ADMIN),
    ("POST", "/api/sharing/revoke"): Case(Policy.ADMIN),
    ("PUT", "/api/sharing/selection"): Case(Policy.ADMIN),
    ("POST", "/api/sharing/selection/revoke"): Case(Policy.ADMIN),
    # A group of guests, its name, its size and what it was given: other users' access, so every
    # route is an admin's and a guest learns of no group, their own included.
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
    # A guest may write their own settings; a global key is refused inside the handler with a 403.
    ("GET", "/api/settings"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/settings"): Case(Policy.AUTHENTICATED),
    # Each user's own rail, guest included.
    ("GET", "/api/settings/interface"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/settings/interface"): Case(Policy.AUTHENTICATED),
    # Admin work; an empty board for a guest would still tell them the queues exist.
    ("GET", "/api/workbench"): Case(Policy.ADMIN),
    # Names which user decided what. `folders` is the queue every install has.
    ("POST", "/api/workbench/decisions/{decision_id}/undo"): Case(
        Policy.ADMIN, params={"decision_id": A_DECISION}
    ),
    # The feed is admin-only, and a bulk door must be no easier to reach than its single one.
    ("POST", "/api/ledger/{event_id}/undo-all"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}
    ),
    # The seeded decision is no run's match, so an admin's answer is the 404 of nothing to undo.
    ("POST", "/api/ledger/{event_id}/undo-run"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}, answers_anyway=404
    ),
    ("GET", "/api/ledger"): Case(Policy.ADMIN),
    # A press's files are the feed's, read under the same vault, so the same admin-only door. The
    # seeded decision names no file, so an admin's answer is the 404 of a line with none to list.
    ("GET", "/api/ledger/{event_id}/files"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}, answers_anyway=404
    ),
    # The jobs dashboard, admin throughout: what Sift does with the files is a picture of them.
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
    # A guest is a person waiting on reads too: their use steps background work back.
    ("POST", "/api/jobs/in-use"): Case(Policy.AUTHENTICATED),
    # A guest's screen goes stale as an admin's does; a message names a kind, never carries a row.
    ("GET", "/api/live"): Case(Policy.AUTHENTICATED),
    (WEBSOCKET, "/api/live/stream"): Case(Policy.AUTHENTICATED),
    # The count describes the whole library, and the run is one job per file.
    ("GET", "/api/jobs/rebuild-thumbnails"): Case(Policy.ADMIN),
    ("POST", "/api/jobs/rebuild-thumbnails"): Case(Policy.ADMIN),
    ("GET", "/api/jobs/rebuild-previews"): Case(Policy.ADMIN),
    ("POST", "/api/jobs/rebuild-previews"): Case(Policy.ADMIN),
    # Every task acts on the whole installation, and the reply names its schedule.
    ("GET", "/api/tasks"): Case(Policy.ADMIN),
    ("POST", "/api/tasks/run-all"): Case(Policy.ADMIN, body={"tasks": ["scan"]}),
    ("POST", "/api/tasks/{task_id}/run"): Case(
        Policy.ADMIN, params={"task_id": "backup"}, body={"at": "quiet"}
    ),
}
