# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    AN_ASSET,
    AN_UNMARKED_BACKUP,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("GET", "/api/theater/arrangements"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/theater/arrangements"): Case(Policy.AUTHENTICATED),
    ("PATCH", "/api/theater/arrangements/{arrangement_id}"): Case(
        Policy.AUTHENTICATED, params={"arrangement_id": "01HX0000000000000000000092"}
    ),
    ("DELETE", "/api/theater/arrangements/{arrangement_id}"): Case(
        Policy.AUTHENTICATED, params={"arrangement_id": "01HX0000000000000000000092"}
    ),
    ("POST", "/api/theater/watching"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/theater/sessions/{session}"): Case(
        Policy.AUTHENTICATED, params={"session": "an-evening-wall"}
    ),
    ("GET", "/api/remote/screens"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/remote/screens/{screen}"): Case(
        Policy.AUTHENTICATED, params={"screen": "a-matrix-screen"}
    ),
    ("DELETE", "/api/remote/screens/{screen}"): Case(
        Policy.AUTHENTICATED, params={"screen": "a-matrix-screen"}
    ),
    ("POST", "/api/remote/screens/{screen}/commands"): Case(
        Policy.AUTHENTICATED, params={"screen": "a-matrix-screen"}
    ),
    ("PUT", "/api/remote/screens/{screen}/controllers/{controller}"): Case(
        Policy.AUTHENTICATED, params={"screen": "a-matrix-screen", "controller": "a-matrix-phone"}
    ),
    ("DELETE", "/api/remote/screens/{screen}/controllers/{controller}"): Case(
        Policy.AUTHENTICATED, params={"screen": "a-matrix-screen", "controller": "a-matrix-phone"}
    ),
    ("PUT", "/api/remote/quiet/{screen}"): Case(
        Policy.AUTHENTICATED, params={"screen": "a-matrix-screen"}
    ),
    ("DELETE", "/api/remote/quiet/{screen}"): Case(
        Policy.AUTHENTICATED, params={"screen": "a-matrix-screen"}
    ),
    ("POST", "/api/backup/export"): Case(Policy.ADMIN),
    ("POST", "/api/backup/restore"): Case(Policy.ADMIN),
    ("GET", "/api/library/repair"): Case(Policy.PUBLIC),
    ("POST", "/api/library/repair"): Case(Policy.ADMIN),
    ("GET", "/api/backup/schedule"): Case(Policy.ADMIN),
    ("PUT", "/api/backup/schedule"): Case(Policy.ADMIN),
    ("GET", "/api/backup/contents"): Case(Policy.ADMIN),
    ("GET", "/api/backup/unmarked"): Case(Policy.ADMIN),
    ("GET", "/api/backup/kept"): Case(Policy.ADMIN),
    ("POST", "/api/backup/kept"): Case(Policy.ADMIN),
    ("DELETE", "/api/backup/unmarked/{name}"): Case(
        Policy.ADMIN, params={"name": AN_UNMARKED_BACKUP}, destructive=True
    ),
    ("GET", "/api/backup/saved/{name}"): Case(Policy.ADMIN, params={"name": AN_UNMARKED_BACKUP}),
    ("GET", "/api/libraries"): Case(Policy.ADMIN),
    ("POST", "/api/libraries"): Case(Policy.ADMIN),
    ("POST", "/api/libraries/open"): Case(Policy.ADMIN),
    ("POST", "/api/libraries/import"): Case(Policy.ADMIN),
    ("POST", "/api/libraries/delete"): Case(Policy.ADMIN),
    ("POST", "/api/libraries/forget"): Case(Policy.ADMIN),
    ("PUT", "/api/libraries/opens-at-start"): Case(Policy.ADMIN),
    ("GET", "/api/desktop"): Case(Policy.ADMIN),
    ("PUT", "/api/desktop/start-with-windows"): Case(Policy.ADMIN),
    ("GET", "/api/desktop/firewall"): Case(Policy.ADMIN),
    ("POST", "/api/desktop/firewall"): Case(Policy.ADMIN),
    ("PUT", "/api/desktop/sharing"): Case(Policy.ADMIN, body={"on": True}),
    ("GET", "/api/desktop/storage"): Case(Policy.ADMIN),
    ("POST", "/api/desktop/storage/move"): Case(Policy.ADMIN, body={"folder": "E:\\Sift"}),
    ("POST", "/api/desktop/update"): Case(Policy.ADMIN),
    ("GET", "/api/desktop/log"): Case(Policy.ADMIN),
    ("GET", "/api/desktop/libraries"): Case(Policy.ADMIN),
    ("POST", "/api/desktop/libraries/open"): Case(
        Policy.ADMIN, body={"data_dir": "D:\\Other\\data"}
    ),
    ("GET", "/api/stash-migration"): Case(Policy.ADMIN),
    ("GET", "/api/stash-migration/waiting"): Case(Policy.ADMIN),
    ("POST", "/api/stash-migration/read"): Case(Policy.ADMIN),
    ("POST", "/api/stash-migration/run"): Case(Policy.ADMIN),
    ("POST", "/api/stash-migration/new-library"): Case(Policy.ADMIN),
    ("GET", "/api/libraries/duplicate"): Case(Policy.ADMIN),
    ("POST", "/api/libraries/duplicate"): Case(Policy.ADMIN),
    ("GET", "/api/update/check"): Case(Policy.ADMIN),
    ("POST", "/api/update/dismiss"): Case(Policy.ADMIN),
    ("GET", "/api/update/version"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/assets/{asset_id}/faces"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/messages"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/messages/unread"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/messages/read"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/messages/{message_id}/read"): Case(
        Policy.AUTHENTICATED,
        params={"message_id": "01HX0000000000000000000093"},
        answers_anyway=404,
    ),
    ("DELETE", "/api/messages/{message_id}"): Case(
        Policy.AUTHENTICATED,
        params={"message_id": "01HX0000000000000000000093"},
        answers_anyway=404,
    ),
    ("POST", "/api/messages/{message_id}/answers/{action}"): Case(
        Policy.AUTHENTICATED,
        params={"message_id": "01HX0000000000000000000093", "action": "approve"},
        answers_anyway=404,
    ),
}
