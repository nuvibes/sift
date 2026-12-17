# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each model was measured to do best on this machine: how many pictures it reads in one run,
from how many rows DirectML pads a group, and which device Automatic runs a feature on.

The benchmark measures and keeps them here (`keep`, `keep_automatic`); the features and the model
runtime only read them. A figure holds for the facts it was measured under (`Holds`: the model's
digest, the device, the card, its driver and the pinned runtime's version) and for nothing else, so
a new model, card, driver or runtime reads as unmeasured until the benchmark runs again. Until
then a card reads `GROUP` pictures together and the processor one.

A new figure is taken up at a model's next load, never in the middle of a run.
"""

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
    """The facts a figure was measured under; another fact is another, unmeasured, machine."""

    digest: str
    device: str
    card: str
    driver: str
    runtime: str


@dataclass(frozen=True, slots=True)
class Tuned:
    """How one model reads on one device: `rows` in one run, and on DirectML a group of
    `pad_from` rows or more padded up to `rows` (0: never padded, read a row at a time)."""

    rows: int
    pad_from: int = 0


def runtime_version(device: str) -> str:
    """The runtime a device runs on: the pinned card builds by their pins, the processor's by the
    version installed with Sift."""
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
    """The machine's facts for `device`, read now, with no model named."""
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
    """The facts a figure for `weight` on `device` holds for, read now."""
    return dataclasses.replace(_facts(device, hardware), digest=weight.digest)


def default(device: str) -> Tuned:
    """Before any measurement: a group of `GROUP` on a card, padded on DirectML from 4 rows (8
    cost 18.4 ms on a 7800 XT and one 5.0), and one at a time on the processor."""
    if device == "cpu":
        return Tuned(rows=1)
    return Tuned(rows=GROUP, pad_from=4 if device == "amd" else 0)


_KEPT: dict[tuple[str, str], tuple[Holds, Tuned]] = {}
_AUTOMATIC: dict[str, tuple[str, str]] = {}


def chosen(weight: Weight, device: str, hardware: HardwareReport) -> Tuned:
    """What `weight` reads at on `device`: the kept figure while its facts still hold, else
    `default`."""
    kept = _KEPT.get((weight.id, device))
    if kept is not None and kept[0] == holds(weight, device, hardware):
        return kept[1]
    return default(device)


def measured(weight: Weight, device: str, hardware: HardwareReport) -> bool:
    """Whether the figure `chosen` gives was measured here, under facts that still hold."""
    kept = _KEPT.get((weight.id, device))
    return kept is not None and kept[0] == holds(weight, device, hardware)


def for_load(weight: Weight, device: str, hardware: HardwareReport) -> Weight:
    """`weight` as a model process loads it on `device`: carrying its DirectML group figures."""
    if device != "amd" or not measured(weight, device, hardware):
        return weight
    tuned = chosen(weight, device, hardware)
    return dataclasses.replace(weight, group_rows=tuned.rows, pad_from=tuned.pad_from)


def _automatic_key(weight: Weight, card: str, hardware: HardwareReport) -> str:
    """What the choice of Automatic holds for: the model on the processor and on the card."""
    return json.dumps([dataclasses.astuple(holds(weight, one, hardware)) for one in ("cpu", card)])


def automatic(weights: Sequence[Weight], card: str, hardware: HardwareReport) -> str | None:
    """The device Automatic was measured to do best on for a feature's `weights` (`card` or
    `cpu`), or None where none of them was measured under facts that still hold, or one was and
    no longer holds. Kept per model, so it is known as soon as the feature's first model loads."""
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
    """A measured figure, kept for the next load and the next start."""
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
    """Automatic's measured device for a feature's models, kept for their next model process."""
    for weight in weights:
        key = _automatic_key(weight, card, hardware)
        _AUTOMATIC[weight.id] = (key, device)
        await database.execute(_SAVE_AUTOMATIC, (weight.id, key, device))
    log.info("ml.tuned.automatic", weights=[one.id for one in weights], device=device)


async def read(database: Database) -> None:
    """Everything kept, read once at start; a row whose facts no longer hold reads as unmeasured."""
    for row in await database.fetch_all(_READ):
        held = Holds(*json.loads(str(row["holds"])))
        tuned = Tuned(rows=int(row["rows"]), pad_from=int(row["pad_from"]))
        _KEPT[(str(row["weight_id"]), str(row["device"]))] = (held, tuned)
    for row in await database.fetch_all(_READ_AUTOMATIC):
        _AUTOMATIC[str(row["weight_id"])] = (str(row["holds"]), str(row["device"]))


#: Read behind every start, so the first load after it takes up what was measured before.
after_boot(read)


def forget() -> None:
    """Every figure dropped from memory (tests, and a library closing)."""
    _KEPT.clear()
    _AUTOMATIC.clear()
