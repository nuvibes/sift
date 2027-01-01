# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from sift.kernel.redaction import redact
from sift.slices.diagnosis.judge import judge

FOLDER = "diagnosis"

KEEP_MOST = 10
KEEP_SECONDS = 30 * 24 * 3600

_ID = "[0-9A-HJKMNP-TV-Z]" * 26


def folder_of(data_dir: Path) -> Path:
    return Path(data_dir) / FOLDER


def detail(document: dict[str, Any]) -> dict[str, Any]:
    browser = document.get("browser") or {}
    samples = [
        {key: value for key, value in one.items() if key != "storages"}
        for one in (document.get("server") or {}).get("samples", [])
    ]
    return {
        "id": document["id"],
        "started_at": document["started_at"],
        "seconds": document["seconds"],
        "ended_by_itself": document["ended_by_itself"],
        **judge(document),
        "samples": samples,
        "device": browser.get("device"),
        "probe": browser.get("probe"),
    }


def save(data_dir: Path, document: dict[str, Any], *, now: float | None = None) -> None:
    where = folder_of(data_dir)
    where.mkdir(parents=True, exist_ok=True)
    (where / f"{document['id']}.json").write_text(
        json.dumps(document), encoding="utf-8", newline="\n"
    )
    trim(where, now=time.time() if now is None else now)


def trim(where: Path, *, now: float) -> None:
    kept = sorted(where.glob(f"{_ID}.json"), key=lambda one: one.name, reverse=True)
    for at, one in enumerate(kept):
        try:
            old = now - one.stat().st_mtime > KEEP_SECONDS
        except OSError:
            continue
        if at >= KEEP_MOST or old:
            one.unlink(missing_ok=True)


def load(data_dir: Path, recording_id: str) -> dict[str, Any] | None:
    one = folder_of(data_dir) / f"{recording_id}.json"
    try:
        held: Any = json.loads(one.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return held if isinstance(held, dict) else None


def listed(data_dir: Path) -> list[dict[str, Any]]:
    where = folder_of(data_dir)
    out = []
    for one in sorted(where.glob(f"{_ID}.json"), key=lambda one: one.name, reverse=True):
        document = load(data_dir, one.stem)
        if document is None:
            continue
        findings = judge(document)["findings"]
        out.append(
            {
                "id": document["id"],
                "started_at": document["started_at"],
                "seconds": document["seconds"],
                "headline": findings[0]["headline"] if findings else "",
            }
        )
    return out[:KEEP_MOST]


def exported(document: dict[str, Any]) -> str:
    return json.dumps(redact(detail(document), personal=True), indent=2)
