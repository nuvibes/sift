# SPDX-License-Identifier: AGPL-3.0-or-later
"""What this machine measured, kept per hardware profile, so a changed machine finds nothing."""

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from sift.kernel.db import Connection, Database, register_schema_initializer
from sift.kernel.log import get_logger
from sift.kernel.media import ReadRates, StorageRead
from sift.kernel.wiring import Part
from sift.slices.performance.measure_encoder import CardCurve, CardLevel
from sift.slices.performance.measure_models import ModelCurve, ModelLevel
from sift.slices.performance.measure_together import Plan, Reads, Together, Window
from sift.slices.performance.mixes import Mix, Search, Tried
from sift.slices.performance.selftest import (
    Decode,
    Level,
    Measurement,
    StorageCurve,
    StorageLevel,
)

log = get_logger(__name__)

COMPONENT = "performance"
VERSION = 5

_CREATE_MACHINE_RATES = """
CREATE TABLE IF NOT EXISTS machine_rates (
  profile      TEXT PRIMARY KEY,
  measured_at  INTEGER NOT NULL,
  decode_fps   REAL,
  seek_seconds REAL,
  storages     TEXT NOT NULL DEFAULT '{}',
  -- The whole measurement, kept beside the two rates read off it, so the screen's advice survives
  -- a restart. A row belongs to one hardware profile, so a changed machine finds nothing; how old
  -- the advice is stays the screen's to say, from `measured_at`. NULL where only the rates are
  -- known.
  measurement  TEXT
)
"""

_LOAD = "SELECT * FROM machine_rates WHERE profile = ?"

#: The `storage` a whole run's failure is kept under; any other is one storage's own.
WHOLE_LIBRARY = ""

# What could not be measured for a reason the same folders would give again, and those folders:
# Sift does not ask again until one is added. Never rates, so it stays unmeasured.
_CREATE_BENCHMARK_FAILED = """
CREATE TABLE IF NOT EXISTS benchmark_failed (
  profile   TEXT NOT NULL,
  storage   TEXT NOT NULL,
  failed    TEXT NOT NULL,
  folders   TEXT NOT NULL,
  failed_at INTEGER NOT NULL,
  PRIMARY KEY (profile, storage)
)
"""
# SQLite cannot widen a key, so the table of whole runs alone is rebuilt.
_TO_VERSION_4 = (
    "ALTER TABLE benchmark_failed RENAME TO benchmark_failed_v3",
    _CREATE_BENCHMARK_FAILED,
    "INSERT INTO benchmark_failed (profile, storage, failed, folders, failed_at)"
    " SELECT profile, '', failed, folders, failed_at FROM benchmark_failed_v3",
    "DROP TABLE benchmark_failed_v3",
)
# Whether the numbers an earlier version's benchmark wrote into the settings were put back on
# Automatic (`automatic.settle_stored_numbers`), which happens once: a person may later type the
# very number that was measured.
_CREATE_NUMBERS_SETTLED = """
CREATE TABLE IF NOT EXISTS benchmark_numbers_settled (
  id         INTEGER PRIMARY KEY CHECK (id = 1),
  settled_at INTEGER NOT NULL
)
"""
_SETTLED = "SELECT 1 FROM benchmark_numbers_settled WHERE id = 1"
_SETTLE = "INSERT OR IGNORE INTO benchmark_numbers_settled (id, settled_at) VALUES (1, ?)"

_LOAD_FAILED = """
SELECT failed, folders, failed_at FROM benchmark_failed WHERE profile = ? AND storage = ?
"""
_SAVE_FAILED = """
INSERT INTO benchmark_failed (profile, storage, failed, folders, failed_at) VALUES (?, ?, ?, ?, ?)
ON CONFLICT(profile, storage) DO UPDATE SET
  failed = excluded.failed, folders = excluded.folders, failed_at = excluded.failed_at
"""
_FORGET_FAILED = "DELETE FROM benchmark_failed WHERE profile = ? AND storage = ?"

_SAVE = """
INSERT INTO machine_rates (profile, measured_at, decode_fps, seek_seconds, storages, measurement)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(profile) DO UPDATE SET
  measured_at = excluded.measured_at,
  decode_fps = excluded.decode_fps,
  seek_seconds = excluded.seek_seconds,
  storages = excluded.storages,
  measurement = excluded.measurement
"""


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_MACHINE_RATES)
    if on_disk < 3:
        await connection.execute(_CREATE_BENCHMARK_FAILED)
    if 2 < on_disk < 4:
        for statement in _TO_VERSION_4:
            await connection.execute(statement)
    if on_disk < 5:
        await connection.execute(_CREATE_NUMBERS_SETTLED)


def measurement_to_json(
    measurement: Measurement,
    *,
    card: CardCurve | None = None,
    models: tuple[ModelCurve, ...] = (),
    together: Together | None = None,
    lengths: Mapping[str, float] | None = None,
    first_part: bool = False,
    whole_stopped: bool = False,
    pending: Pending | None = None,
    told: Mapping[str, Told] | None = None,
    numbers: Mapping[str, int] | None = None,
    unsure: frozenset[str] | None = None,
) -> str:
    """A finished run's curves, the combined run's included, as `machine_rates.measurement`."""
    kept = asdict(measurement)
    kept["pending"] = None if pending is None else pending.as_json()
    kept["card"] = None if card is None else asdict(card)
    kept["models"] = [asdict(one) for one in models]
    kept["together"] = None if together is None else asdict(together)
    kept["lengths"] = dict(lengths or {})
    kept["first_part"] = first_part
    kept["whole_stopped"] = whole_stopped
    kept["told"] = {storage: asdict(one) for storage, one in (told or {}).items()}
    kept["numbers"] = dict(numbers or {})
    kept["unsure"] = None if unsure is None else sorted(unsure)
    return json.dumps(kept)


def numbers_from_json(text: str) -> dict[str, int]:
    try:
        raw = json.loads(text).get("numbers") or {}
        return {str(key): int(number) for key, number in raw.items()}
    except (ValueError, TypeError, AttributeError):
        return {}


def unsure_from_json(text: str) -> frozenset[str] | None:
    try:
        raw = json.loads(text).get("unsure")
        return None if raw is None else frozenset(str(key) for key in raw)
    except (ValueError, TypeError, AttributeError):
        return None


def flag_from_json(text: str, key: str) -> bool:
    try:
        return bool(json.loads(text).get(key))
    except (ValueError, AttributeError):
        return False


def lengths_from_json(text: str) -> dict[str, float]:
    try:
        raw = json.loads(text).get("lengths") or {}
        return {str(kind): float(seconds) for kind, seconds in raw.items()}
    except (ValueError, TypeError, AttributeError):
        return {}


def told_from_json(text: str) -> dict[str, Told]:
    try:
        raw = json.loads(text).get("told") or {}
        return {
            str(storage): Told(
                reasons=tuple(str(why) for why in one["reasons"]),
                folders=tuple(str(folder) for folder in one["folders"]),
            )
            for storage, one in raw.items()
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


def together_from_json(text: str) -> Together | None:
    """The combined run back again; None where none was kept or it is unreadable."""
    try:
        raw = json.loads(text).get("together")
        if raw is None:
            return None
        windows = []
        for one in raw["windows"]:
            plan = one["plan"]
            kept = Plan(
                **{
                    **plan,
                    "widths": tuple((str(name), int(n)) for name, n in plan["widths"]),
                    "reads": tuple(Reads(**each) for each in plan["reads"]),
                }
            )
            windows.append(Window(**{**one, "plan": kept}))
        return Together(
            windows=tuple(windows),
            failed=raw.get("failed"),
            seconds=raw["seconds"],
            search=_search_from(raw.get("search")),
        )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("performance.selftest.kept_unreadable", error=str(exc))
        return None


def _mix_from(raw: Mapping[str, Any]) -> Mix:
    return Mix(
        tasks=int(raw["tasks"]),
        previews=int(raw["previews"]),
        models=tuple((str(name), int(n)) for name, n in raw.get("models", ())),
        reads=tuple((str(storage), int(n)) for storage, n in raw.get("reads", ())),
    )


def _search_from(raw: Mapping[str, Any] | None) -> Search | None:
    if raw is None:
        return None
    return Search(
        advised=_mix_from(raw["advised"]),
        settled=_mix_from(raw["settled"]),
        tried=tuple(
            Tried(**{**one, "mix": _mix_from(one["mix"]), "full": tuple(one.get("full", ()))})
            for one in raw.get("tried", ())
        ),
        seconds=float(raw.get("seconds", 0.0)),
    )


def more_from_json(text: str) -> tuple[CardCurve | None, tuple[ModelCurve, ...]]:
    """The card's curve and the models' back again; nothing where none was kept or unreadable."""
    try:
        raw: dict[str, Any] = json.loads(text)
        card = raw.get("card")
        return (
            None
            if card is None
            else CardCurve(**{**card, "levels": tuple(CardLevel(**one) for one in card["levels"])}),
            tuple(
                ModelCurve(
                    **{
                        **one,
                        # No model takes 0 bytes: that is memory nobody could read, not a reading.
                        "memory_bytes": one.get("memory_bytes") or None,
                        "levels": tuple(ModelLevel(**at).as_kept() for at in one["levels"]),
                    }
                )
                for one in raw.get("models", ())
            ),
        )
    except (ValueError, KeyError, TypeError) as exc:
        log.warning("performance.selftest.kept_unreadable", error=str(exc))
        return None, ()


@dataclass(frozen=True)
class Told:
    """Why a storage has no number yet, as somebody was told, and the folders it was told for: Sift
    goes on trying, and says it again only for another reason or a folder added there."""

    reasons: tuple[str, ...]
    folders: tuple[str, ...]


@dataclass(frozen=True)
class Pending:
    """The parts a whole run finished before it was stopped, carried on by the next one."""

    measurement: Measurement
    card: CardCurve | None = None
    models: tuple[ModelCurve, ...] = ()
    at: int = 0
    """When, as seconds since the epoch; a run too long after starts over."""

    def as_json(self) -> dict[str, Any]:
        kept: dict[str, Any] = json.loads(
            measurement_to_json(self.measurement, card=self.card, models=self.models)
        )
        return {**kept, "at": self.at}


def pending_from_json(text: str) -> Pending | None:
    try:
        raw = json.loads(text).get("pending")
        if not raw:
            return None
        inner = json.dumps(raw)
        measurement = measurement_from_json(inner)
        if measurement is None:
            return None
        card, models = more_from_json(inner)
        return Pending(measurement, card, models, int(raw.get("at", 0)))
    except (ValueError, TypeError, AttributeError) as exc:
        log.warning("performance.selftest.kept_unreadable", error=str(exc))
        return None


def measurement_from_json(text: str) -> Measurement | None:
    """The measurement back, or None where unreadable; a field added since takes its default."""
    try:
        raw: dict[str, Any] = json.loads(text)
        return Measurement(
            cores=int(raw["cores"]),
            levels=tuple(Level(**one) for one in raw.get("levels", ())),
            failed=raw.get("failed"),
            storages=tuple(
                StorageCurve(
                    storage=str(curve["storage"]),
                    label=str(curve["label"]),
                    remote=bool(curve["remote"]),
                    levels=tuple(StorageLevel(**one) for one in curve.get("levels", ())),
                    failed=curve.get("failed"),
                    lasting=bool(curve.get("lasting")),
                    unmeasured=curve.get("unmeasured"),
                    small=None if curve.get("small") is None else StorageLevel(**curve["small"]),
                    listed_per_second=curve.get("listed_per_second"),
                    chosen=curve.get("chosen"),
                    why=curve.get("why"),
                    sure=bool(curve.get("sure", True)),
                    rounds=int(curve.get("rounds", 0)),
                    searched=curve.get("searched"),
                )
                for curve in raw.get("storages", ())
            ),
            decode=None if raw.get("decode") is None else Decode(**raw["decode"]),
            chosen=raw.get("chosen"),
            why=raw.get("why"),
            sure=bool(raw.get("sure", True)),
            rounds=int(raw.get("rounds", 0)),
        )
    except (ValueError, KeyError, TypeError) as exc:
        log.warning("performance.selftest.kept_unreadable", error=str(exc))
        return None


register_schema_initializer(COMPONENT, VERSION, initialize, baseline=2)


@dataclass(frozen=True)
class StorageRate:
    """What one storage measured: how many files Sift reads there together, and its best rate."""

    at_once: int
    """How many files it serves at the same time without reading measurably worse."""
    megabytes_per_second: float
    """What it delivered at its best with the fewest readers, to all of them together."""
    seek_seconds: float
    """What one reader paid per seek at that best, never at the wider `at_once`: a seek and a whole
    read are priced against each other, so both are taken at one width."""


@dataclass(frozen=True)
class FailedRun:
    """What failed for a lasting reason, a whole run or one storage, and the library folders it
    failed on."""

    failed: str
    folders: tuple[str, ...]
    failed_at: int

    def stands_for(self, folders: Iterable[str]) -> bool:
        """Whether `folders` would fail the same way: none was added since."""
        return frozenset(folders) <= frozenset(self.folders)


@dataclass(frozen=True)
class MachineRates:
    """The rates of one hardware profile, as last measured."""

    profile: str
    measured_at: int
    """When, as seconds since the epoch."""
    decode_fps: float | None
    """Frames of 720p decoded a second by one task, or None where the decoder could not run."""
    seek_seconds: float | None
    """What one moment costs when taken by seeking on the local disk, or None as above."""
    storages: Mapping[str, StorageRate] = field(default_factory=dict)
    """Each storage that was measured, by the key the operating system names it with."""
    measurement: Measurement | None = None
    """The whole reading, for the screen's advice after a restart; None before v2 or unreadable."""
    card: CardCurve | None = None
    models: tuple[ModelCurve, ...] = ()
    together: Together | None = None
    lengths: Mapping[str, float] = field(default_factory=dict)
    #: Only a first folder's quick part is measured, and whether Sift no longer runs the rest itself.
    first_part: bool = False
    whole_stopped: bool = False
    pending: Pending | None = None
    """The parts of a whole run stopped part way, which the next one carries on from."""
    told: Mapping[str, Told] = field(default_factory=dict)
    """What was said of each storage no try has measured yet; its first number forgets it."""
    numbers: Mapping[str, int] = field(default_factory=dict)
    """What Automatic used before `measurement`, by setting: it stands where that run is unsure."""
    unsure: frozenset[str] | None = None
    """The settings `measurement` got only in part; None where an earlier version kept it."""

    def for_reading(self, storage: str | None) -> ReadRates | None:
        """The kernel's read rule's rates for `storage` (None: a local disk); None if never decoded."""
        if self.decode_fps is None or self.seek_seconds is None:
            return None
        share = self.storages.get(storage) if storage is not None else None
        return ReadRates(
            decode_fps=self.decode_fps,
            seek_seconds=self.seek_seconds,
            storage=None
            if share is None
            else StorageRead(
                megabytes_per_second=share.megabytes_per_second, seek_seconds=share.seek_seconds
            ),
        )

    def reads_at_once(self) -> dict[str, int]:
        """How many files each measured storage serves at the same time, for the lanes."""
        return {key: one.at_once for key, one in self.storages.items()}

    def share_reads(self) -> tuple[int, ...]:
        """How many files Sift reads together from each measured network share."""
        curves = self.measurement.storages if self.measurement is not None else ()
        return tuple(
            used.at_once for curve in curves if curve.remote and (used := curve.used) is not None
        )

    def local_limits(self) -> dict[str, int]:
        """The local drives that lose their pace with more readers (`StorageCurve.worse_wider`), each
        with the number Sift uses there: the only local drives the lanes cap."""
        curves = self.measurement.storages if self.measurement is not None else ()
        return {
            curve.storage: limit
            for curve in curves
            if not curve.remote and (limit := curve.limit) is not None
        }

    @classmethod
    def from_measurement(
        cls,
        profile: str,
        measurement: Measurement,
        *,
        now: int,
        card: CardCurve | None = None,
        models: tuple[ModelCurve, ...] = (),
        together: Together | None = None,
        lengths: Mapping[str, float] | None = None,
        first_part: bool = False,
    ) -> MachineRates:
        """The rates off a finished measurement; what was not measured is None, never zero."""
        decode = measurement.decode
        return cls(
            profile=profile,
            measured_at=now,
            decode_fps=decode.frames_per_second if decode is not None else None,
            seek_seconds=decode.seek_seconds if decode is not None else None,
            storages=storage_rates(measurement),
            measurement=measurement,
            card=card,
            models=models,
            together=together,
            lengths=dict(lengths or {}),
            first_part=first_part,
        )


def storage_rate(curve: StorageCurve) -> StorageRate | None:
    """What one storage's curve says of it by today's rule; None where it was not measured."""
    best, used = curve.best, curve.used
    if best is None or used is None:
        return None
    return StorageRate(
        at_once=used.at_once,
        megabytes_per_second=best.megabytes_per_second,
        seek_seconds=best.seconds_per_seek,
    )


def storage_rates(measurement: Measurement) -> dict[str, StorageRate]:
    """Each measured storage's rate (`storage_rate`)."""
    return {
        curve.storage: rate
        for curve in measurement.storages
        if (rate := storage_rate(curve)) is not None
    }


class RatesStore:
    """Where the rates live between runs of the application."""

    def __init__(self, database: Database) -> None:
        self._db = database
        #: What each profile last answered: asked per file of a Build, moved only by `save`.
        self._known: dict[str, MachineRates | None] = {}

    async def load(self, profile: str) -> MachineRates | None:
        """What was last measured for this profile, or None where nothing was."""
        if profile in self._known:
            return self._known[profile]
        rates = await self._read(profile)
        self._known[profile] = rates
        return rates

    async def _read(self, profile: str) -> MachineRates | None:
        row = await self._db.fetch_one(_LOAD, (profile,))
        if row is None:
            return None
        stored = json.loads(str(row["storages"]))
        storages = {
            str(key): StorageRate(
                at_once=int(one["at_once"]),
                megabytes_per_second=float(one["megabytes_per_second"]),
                seek_seconds=float(one["seek_seconds"]),
            )
            for key, one in stored.items()
        }
        text = None if row["measurement"] is None else str(row["measurement"])
        measurement = None if text is None else measurement_from_json(text)
        card, models = (None, ()) if text is None else more_from_json(text)
        together = None if text is None else together_from_json(text)
        lengths = {} if text is None else lengths_from_json(text)
        first_part = text is not None and flag_from_json(text, "first_part")
        whole_stopped = text is not None and flag_from_json(text, "whole_stopped")
        pending = None if text is None else pending_from_json(text)
        told = {} if text is None else told_from_json(text)
        numbers = {} if text is None else numbers_from_json(text)
        unsure = None if text is None else unsure_from_json(text)
        if measurement is not None:
            # Judged again by today's rule, so the lanes and the screen read one number.
            storages.update(storage_rates(measurement))
        return MachineRates(
            profile=str(row["profile"]),
            measured_at=int(row["measured_at"]),
            decode_fps=None if row["decode_fps"] is None else float(row["decode_fps"]),
            seek_seconds=None if row["seek_seconds"] is None else float(row["seek_seconds"]),
            storages=storages,
            measurement=measurement,
            card=card,
            models=models,
            together=together,
            lengths=lengths,
            first_part=first_part,
            whole_stopped=whole_stopped,
            pending=pending,
            told=told,
            numbers=numbers,
            unsure=unsure,
        )

    async def save(self, rates: MachineRates) -> None:
        """Keep these, in place of whatever this profile had."""
        storages = {
            key: {
                "at_once": one.at_once,
                "megabytes_per_second": one.megabytes_per_second,
                "seek_seconds": one.seek_seconds,
            }
            for key, one in rates.storages.items()
        }
        await self._db.execute(
            _SAVE,
            (
                rates.profile,
                rates.measured_at,
                rates.decode_fps,
                rates.seek_seconds,
                json.dumps(storages),
                None
                if rates.measurement is None
                else measurement_to_json(
                    rates.measurement,
                    card=rates.card,
                    models=rates.models,
                    together=rates.together,
                    lengths=rates.lengths,
                    first_part=rates.first_part,
                    whole_stopped=rates.whole_stopped,
                    pending=rates.pending,
                    told=rates.told,
                    numbers=rates.numbers,
                    unsure=rates.unsure,
                ),
            ),
        )
        self._known.pop(rates.profile, None)
        await self.remember_failed(rates.profile, None)

    async def numbers_settled(self) -> bool:
        """Whether this library's stored numbers were settled (`automatic.settle_stored_numbers`)."""
        return await self._db.fetch_one(_SETTLED) is not None

    async def keep_numbers_settled(self) -> None:
        await self._db.execute(_SETTLE, (now(),))

    async def failed_run(self, profile: str, storage: str = WHOLE_LIBRARY) -> FailedRun | None:
        """The lasting failure `storage`, or this profile's whole run, last ended in, or None."""
        row = await self._db.fetch_one(_LOAD_FAILED, (profile, storage))
        if row is None:
            return None
        folders = tuple(str(one) for one in json.loads(str(row["folders"])))
        return FailedRun(str(row["failed"]), folders, int(row["failed_at"]))

    async def remember_failed(
        self, profile: str, run: FailedRun | None, storage: str = WHOLE_LIBRARY
    ) -> None:
        """Keep why `storage`, or the whole run, failed, in place of any earlier failure; None
        forgets it."""
        if run is None:
            await self._db.execute(_FORGET_FAILED, (profile, storage))
            return
        folders = json.dumps(list(run.folders))
        await self._db.execute(_SAVE_FAILED, (profile, storage, run.failed, folders, run.failed_at))


def now() -> int:
    return int(time.time())


MACHINE_RATES: Part[RatesStore] = Part("machine_rates")
