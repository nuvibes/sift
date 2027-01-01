# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
import json
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import metadata

from sift.kernel.db import Connection, Database, after_boot, register_schema_initializer
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.ml.gather import GROUP
from sift.kernel.ml.weights import Weight

log = get_logger(__name__)

COMPONENT = "ml_tuned"
VERSION = 1

_CREATE = (
    """
CREATE TABLE IF NOT EXISTS ml_tuned (
  weight_id TEXT NOT NULL,
  device    TEXT NOT NULL,
  holds     TEXT NOT NULL,
  rows      INTEGER NOT NULL,
  pad_from  INTEGER NOT NULL,
  PRIMARY KEY (weight_id, device)
)
""",
    """
CREATE TABLE IF NOT EXISTS ml_automatic (
  weight_id TEXT PRIMARY KEY,
  holds     TEXT NOT NULL,
  device    TEXT NOT NULL
)
""",
)
_READ = "SELECT weight_id, device, holds, rows, pad_from FROM ml_tuned"
_READ_AUTOMATIC = "SELECT weight_id, holds, device FROM ml_automatic"
_SAVE = """
INSERT INTO ml_tuned (weight_id, device, holds, rows, pad_from) VALUES (?, ?, ?, ?, ?)
ON CONFLICT(weight_id, device) DO UPDATE SET
  holds = excluded.holds, rows = excluded.rows, pad_from = excluded.pad_from
"""
_SAVE_AUTOMATIC = """
INSERT INTO ml_automatic (weight_id, holds, device) VALUES (?, ?, ?)
ON CONFLICT(weight_id) DO UPDATE SET holds = excluded.holds, device = excluded.device
"""


async def _initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        for statement in _CREATE:
            await connection.execute(statement)


register_schema_initializer(COMPONENT, VERSION, _initialize, baseline=1)


@dataclass(frozen=True, slots=True)
class Holds:
    digest: str
    device: str
    card: str
    driver: str
    runtime: str


@dataclass(frozen=True, slots=True)
class Tuned:
    rows: int
    pad_from: int = 0


def runtime_version(device: str) -> str:
    if device == "nvidia":
        from sift.kernel.ml import accel

        return accel.PIN
    if device == "amd":
        from sift.kernel.ml import dml

        return dml.PIN
    try:
        return metadata.version("onnxruntime")
    except metadata.PackageNotFoundError:
        return ""


def _facts(device: str, hardware: HardwareReport) -> Holds:
    if device in ("nvidia", "amd"):
        named = hardware.gpu_name if device == "nvidia" else hardware.dml_card
        card = named or ""
        listed = next((one for one in hardware.gpu_cards if one.name == named), None)
        driver = (listed.driver if listed is not None else None) or hardware.gpu_driver or ""
        if device == "amd":
            driver = (listed.driver if listed is not None else None) or ""
    else:
        card, driver = hardware.cpu_model or "", ""
    return Holds("", device, card, driver, runtime_version(device))


def holds(weight: Weight, device: str, hardware: HardwareReport) -> Holds:
    return dataclasses.replace(_facts(device, hardware), digest=weight.digest)


def default(device: str) -> Tuned:
    if device == "cpu":
        return Tuned(rows=1)
    return Tuned(rows=GROUP, pad_from=4 if device == "amd" else 0)


_KEPT: dict[tuple[str, str], tuple[Holds, Tuned]] = {}
_AUTOMATIC: dict[str, tuple[str, str]] = {}


def chosen(weight: Weight, device: str, hardware: HardwareReport) -> Tuned:
    kept = _KEPT.get((weight.id, device))
    if kept is not None and kept[0] == holds(weight, device, hardware):
        return kept[1]
    return default(device)


def measured(weight: Weight, device: str, hardware: HardwareReport) -> bool:
    kept = _KEPT.get((weight.id, device))
    return kept is not None and kept[0] == holds(weight, device, hardware)


def for_load(weight: Weight, device: str, hardware: HardwareReport) -> Weight:
    if device != "amd" or not measured(weight, device, hardware):
        return weight
    tuned = chosen(weight, device, hardware)
    return dataclasses.replace(weight, group_rows=tuned.rows, pad_from=tuned.pad_from)


def _automatic_key(weight: Weight, card: str, hardware: HardwareReport) -> str:
    return json.dumps([dataclasses.astuple(holds(weight, one, hardware)) for one in ("cpu", card)])


def automatic(weights: Sequence[Weight], card: str, hardware: HardwareReport) -> str | None:
    found: set[str] = set()
    for weight in weights:
        kept = _AUTOMATIC.get(weight.id)
        if kept is None:
            continue
        if kept[0] != _automatic_key(weight, card, hardware):
            return None
        found.add(kept[1])
    return found.pop() if len(found) == 1 else None


async def keep(
    database: Database, weight: Weight, device: str, hardware: HardwareReport, tuned: Tuned
) -> None:
    held = holds(weight, device, hardware)
    _KEPT[(weight.id, device)] = (held, tuned)
    await database.execute(
        _SAVE,
        (weight.id, device, json.dumps(dataclasses.astuple(held)), tuned.rows, tuned.pad_from),
    )
    log.info("ml.tuned.kept", weight=weight.id, device=device, rows=tuned.rows, pad=tuned.pad_from)


async def keep_automatic(
    database: Database,
    weights: Sequence[Weight],
    card: str,
    hardware: HardwareReport,
    device: str,
) -> None:
    for weight in weights:
        key = _automatic_key(weight, card, hardware)
        _AUTOMATIC[weight.id] = (key, device)
        await database.execute(_SAVE_AUTOMATIC, (weight.id, key, device))
    log.info("ml.tuned.automatic", weights=[one.id for one in weights], device=device)


async def read(database: Database) -> None:
    for row in await database.fetch_all(_READ):
        held = Holds(*json.loads(str(row["holds"])))
        tuned = Tuned(rows=int(row["rows"]), pad_from=int(row["pad_from"]))
        _KEPT[(str(row["weight_id"]), str(row["device"]))] = (held, tuned)
    for row in await database.fetch_all(_READ_AUTOMATIC):
        _AUTOMATIC[str(row["weight_id"])] = (str(row["holds"]), str(row["device"]))


after_boot(read)


def forget() -> None:
    _KEPT.clear()
    _AUTOMATIC.clear()
