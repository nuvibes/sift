# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

import pytest

import sift.main  # noqa: F401
from sift.kernel.access import visibility, waiting

pytestmark = [pytest.mark.gate, pytest.mark.unit]

LEDGER = Path(__file__).parent / "data" / "trigger_names.json"

RETIRABLE = "vis_"


def _ledger() -> list[str]:
    names = json.loads(LEDGER.read_text(encoding="utf-8"))["names"]
    assert isinstance(names, list)
    return [str(name) for name in names]


def built_today() -> set[str]:
    names = {name for name, _table, _ddl in visibility.triggers()}
    for spec in waiting.registered():
        names |= set(waiting.triggers(spec))
    return names


def unaccounted(ledger: Iterable[str], built: set[str], retired: Iterable[str]) -> list[str]:
    dropped = set(retired)
    return sorted(
        name
        for name in ledger
        if name not in built and not (name.startswith(RETIRABLE) and name in dropped)
    )


def unrecorded(ledger: Iterable[str], names: Iterable[str]) -> list[str]:
    recorded = set(ledger)
    return sorted(name for name in names if name not in recorded)


def test_every_trigger_ever_shipped_is_built_or_retired() -> None:
    missing = unaccounted(_ledger(), built_today(), visibility.RETIRED_TRIGGERS)
    assert not missing, (
        "these trigger names were shipped and are no longer built. A database that has one keeps "
        "running it: add each `vis_` name to visibility.RETIRED_TRIGGERS; any other name belongs "
        "to a waiting table, which cannot retire one yet (see this gate's docstring):\n"
        + "\n".join(missing)
    )


def test_every_trigger_built_today_is_in_the_ledger() -> None:
    missing = unrecorded(_ledger(), built_today())
    assert not missing, (
        "add these to tests/gates/data/trigger_names.json. A name goes in when it is first "
        "built and never comes out:\n" + "\n".join(missing)
    )


def test_every_retired_trigger_is_in_the_ledger() -> None:
    missing = unrecorded(_ledger(), visibility.RETIRED_TRIGGERS)
    assert not missing, "add these to tests/gates/data/trigger_names.json:\n" + "\n".join(missing)


def test_the_ledger_names_each_trigger_once() -> None:
    names = _ledger()
    assert len(names) == len(set(names)), "a name is listed twice"


def test_the_gate_catches_a_name_nobody_retired() -> None:
    built = {"vis_kept_insert", "music_waiting_done"}
    ledger = ["vis_kept_insert", "music_waiting_done", "vis_planted_unknown"]
    assert unaccounted(ledger, built, retired=()) == ["vis_planted_unknown"]
    assert unaccounted(ledger, built, retired=("vis_planted_unknown",)) == []
    assert unrecorded(["vis_kept_insert"], built) == ["music_waiting_done"]
    gone_waiting = ["music_waiting_gone"]
    assert unaccounted(gone_waiting, built, retired=gone_waiting) == gone_waiting
