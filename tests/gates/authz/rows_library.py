# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    A_FINISHED_RUN,
    A_FOLDER,
    A_MOVE,
    A_QUARANTINED,
    A_ROOT,
    A_SAMPLE_JOB,
    AN_ASSET,
    DELETABLE_ROOT,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("GET", "/api/library/grants"): Case(Policy.ADMIN),
    ("POST", "/api/library/grants"): Case(Policy.ADMIN, body={"path": "/nowhere/that/exists"}),
    ("GET", "/api/importing/folders"): Case(Policy.ADMIN),
    ("PUT", "/api/importing/folders/{root_id}"): Case(
        Policy.ADMIN, params={"root_id": A_ROOT}, body={"answers": {}}
    ),
    ("GET", "/api/importing/build"): Case(Policy.ADMIN),
    ("POST", "/api/importing/build"): Case(Policy.ADMIN, body={"products": ["pictures"]}),
    ("POST", "/api/importing/build/retry"): Case(Policy.ADMIN, body={"products": ["pictures"]}),
    ("GET", "/api/importing/run-now"): Case(Policy.ADMIN),
    ("POST", "/api/assets/run"): Case(
        Policy.ADMIN, body={"run": "details", "asset_ids": [AN_ASSET]}, answers_anyway=409
    ),
    ("GET", "/api/library/browse"): Case(Policy.ADMIN),
    ("GET", "/api/library/roots"): Case(Policy.ADMIN),
    ("POST", "/api/library/roots"): Case(Policy.ADMIN),
    ("PATCH", "/api/library/roots/{root_id}"): Case(Policy.ADMIN, params={"root_id": A_ROOT}),
    ("DELETE", "/api/library/roots/{root_id}"): Case(
        Policy.ADMIN, params={"root_id": DELETABLE_ROOT}
    ),
    ("POST", "/api/library/roots/{root_id}/rescan"): Case(Policy.ADMIN, params={"root_id": A_ROOT}),
    ("POST", "/api/library/roots/{root_id}/moved"): Case(
        Policy.ADMIN, params={"root_id": A_ROOT}, body={"abs_path": "/nowhere/at/all"}
    ),
    ("POST", "/api/library/roots/change-location/plan"): Case(
        Policy.ADMIN, body={"old_start": "/nowhere/old", "new_start": "/nowhere/new"}
    ),
    ("POST", "/api/library/roots/change-location/check"): Case(
        Policy.ADMIN,
        body={"old_start": "/nowhere/old", "new_start": "/nowhere/new", "root_ids": [A_ROOT]},
    ),
    ("GET", "/api/library/roots/change-location/check/{check_id}"): Case(
        Policy.ADMIN, params={"check_id": "nothing"}
    ),
    ("DELETE", "/api/library/roots/change-location/check/{check_id}"): Case(
        Policy.ADMIN, params={"check_id": "nothing"}
    ),
    ("GET", "/api/library/roots/change-location/last"): Case(Policy.ADMIN),
    ("POST", "/api/library/roots/change-location"): Case(
        Policy.ADMIN, body={"check_id": "nothing", "root_ids": [A_ROOT]}
    ),
    ("POST", "/api/library/roots/{root_id}/rejections/allow"): Case(
        Policy.ADMIN, params={"root_id": A_ROOT}, body={"rel_path": "nothing/was/refused.bin"}
    ),
    ("POST", "/api/library/rejections/bring-back"): Case(
        Policy.ADMIN, body={"files": [{"root_id": "nothing", "rel_path": "was/refused.bin"}]}
    ),
    ("GET", "/api/library/quarantine"): Case(Policy.ADMIN),
    ("DELETE", "/api/library/quarantine/{name}"): Case(
        Policy.ADMIN, params={"name": A_QUARANTINED}, destructive=True
    ),
    ("GET", "/api/library/folders"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/library/folders/{folder_id}"): Case(
        Policy.AUTHENTICATED, params={"folder_id": A_FOLDER}
    ),
    ("GET", "/api/library/folders/facts"): Case(Policy.ADMIN),
    ("GET", "/api/library/folders/{folder_id}/properties"): Case(
        Policy.ADMIN, params={"folder_id": A_FOLDER}
    ),
    ("POST", "/api/library/folders"): Case(
        Policy.ADMIN, body={"parent_id": A_FOLDER, "name": "nothing"}
    ),
    ("POST", "/api/library/folders/placed"): Case(
        Policy.ADMIN, body={"parent_id": A_FOLDER, "name": "nothing"}
    ),
    ("PATCH", "/api/library/folders/{folder_id}"): Case(
        Policy.ADMIN, params={"folder_id": A_FOLDER}, body={"name": "nothing"}
    ),
    ("GET", "/api/assets/{asset_id}/organize"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("POST", "/api/assets/{asset_id}/rename"): Case(Policy.ADMIN, params={"asset_id": AN_ASSET}),
    ("POST", "/api/assets/move"): Case(
        Policy.ADMIN, body={"asset_ids": [AN_ASSET], "folder_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/assets/move/into-sight"): Case(
        Policy.ADMIN, body={"asset_ids": [AN_ASSET], "folder_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/moves/{move_id}/undo"): Case(Policy.ADMIN, params={"move_id": A_MOVE}),
    ("POST", "/api/moves/undo"): Case(Policy.ADMIN, body={"move_ids": [A_MOVE]}),
    ("POST", "/api/organize/rename/preview"): Case(
        Policy.ADMIN, body={"asset_ids": [AN_ASSET], "template": "{name}"}
    ),
    ("POST", "/api/organize/rename"): Case(
        Policy.ADMIN, body={"asset_ids": [AN_ASSET], "template": "{name}"}
    ),
    ("GET", "/api/organize/rules"): Case(Policy.ADMIN),
    ("PUT", "/api/organize/rules"): Case(
        Policy.ADMIN, body={"folder_path": "/nowhere/that/exists", "target_path": "/nowhere"}
    ),
    ("POST", "/api/organize/rules/into-sight"): Case(
        Policy.ADMIN, body={"folder_path": "/nowhere/that/exists", "target_path": "/nowhere"}
    ),
    ("DELETE", "/api/organize/rules/{rule_id}"): Case(
        Policy.ADMIN,
        params={"rule_id": "01HX0000000000000000000199"},
        destructive=True,
        answers_anyway=404,
    ),
    ("POST", "/api/organize/rules/move"): Case(Policy.ADMIN),
    ("POST", "/api/organize/folders/{folder_id}/change-location"): Case(
        Policy.ADMIN,
        params={"folder_id": "01HX0000000000000000000199"},
        body={"target": "/nowhere/that/exists"},
        destructive=True,
        answers_anyway=404,
    ),
    ("POST", "/api/performance/self-test"): Case(Policy.ADMIN, destructive=True),
    ("GET", "/api/performance/self-test"): Case(Policy.ADMIN),
    ("GET", "/api/performance/benchmark"): Case(Policy.ADMIN),
    ("GET", "/api/logs"): Case(Policy.ADMIN),
    ("GET", "/api/logs/archive"): Case(Policy.ADMIN),
    ("GET", "/api/diagnosis"): Case(Policy.ADMIN),
    ("GET", "/api/diagnosis/probe"): Case(Policy.ADMIN),
    ("GET", "/api/diagnosis/probe/download"): Case(Policy.ADMIN),
    ("POST", "/api/diagnosis/start"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/diagnosis/{recording_id}/stop"): Case(
        Policy.ADMIN,
        params={"recording_id": "01HX0000000000000000000099"},
        body={},
        answers_anyway=404,
    ),
    ("GET", "/api/diagnosis/{recording_id}"): Case(
        Policy.ADMIN, params={"recording_id": "01HX0000000000000000000099"}, answers_anyway=404
    ),
    ("GET", "/api/diagnosis/{recording_id}/export"): Case(
        Policy.ADMIN, params={"recording_id": "01HX0000000000000000000099"}, answers_anyway=404
    ),
    ("GET", "/api/performance/hardware"): Case(Policy.ADMIN),
    ("GET", "/api/performance/runs/{run_id}/report"): Case(
        Policy.ADMIN, params={"run_id": A_FINISHED_RUN}
    ),
    ("GET", "/api/performance/accelerator"): Case(Policy.ADMIN),
    ("POST", "/api/performance/accelerator"): Case(Policy.ADMIN),
    ("POST", "/api/performance/accelerator/test"): Case(Policy.ADMIN),
    ("DELETE", "/api/performance/accelerator"): Case(Policy.ADMIN),
    ("GET", "/api/performance/models"): Case(Policy.ADMIN),
    ("POST", "/api/performance/models"): Case(Policy.ADMIN),
    ("POST", "/api/performance/restart"): Case(Policy.ADMIN),
    ("POST", "/api/compress/preflight"): Case(Policy.ADMIN),
    ("POST", "/api/compress"): Case(Policy.ADMIN),
    ("POST", "/api/assets/{asset_id}/compress/sample"): Case(
        Policy.ADMIN, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/edit/frame"): Case(Policy.ADMIN, params={"asset_id": AN_ASSET}),
    ("POST", "/api/assets/{asset_id}/edit/preflight"): Case(
        Policy.ADMIN, params={"asset_id": AN_ASSET}
    ),
    ("POST", "/api/assets/{asset_id}/edit"): Case(Policy.ADMIN, params={"asset_id": AN_ASSET}),
    ("GET", "/api/compress/samples/{job_id}"): Case(Policy.ADMIN, params={"job_id": A_SAMPLE_JOB}),
}
