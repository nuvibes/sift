# SPDX-License-Identifier: AGPL-3.0-or-later
"""An advisory the Python audit passes is written down once, with why and what ends it.

Every run of pip-audit over the lock reads the same list, so a push, the weekly run and the local
run pass the same ids and no command line carries an id of its own.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
LIST = REPO / "scripts" / "python_advisories_accounted.tsv"
RUNS = (".github/workflows/quick.yml", ".github/workflows/advisories.yml", "scripts/ci-local.sh")


def entries() -> list[list[str]]:
    lines = LIST.read_text(encoding="utf-8").splitlines()
    return [line.split("\t") for line in lines if line and not line.startswith("#")]


def test_every_entry_says_why_and_what_takes_it_out() -> None:
    for entry in entries():
        assert len(entry) == 3, entry
        ident, why, until = entry
        assert re.fullmatch(r"[A-Z][A-Z0-9-]+", ident), ident
        assert len(why) > 40 and len(until) > 20, ident
    assert len({entry[0] for entry in entries()}) == len(entries())


def test_every_run_of_the_audit_reads_the_list_and_names_no_id() -> None:
    for run in RUNS:
        text = (REPO / run).read_text(encoding="utf-8")
        audits = [line for line in text.splitlines() if "pip-audit --strict" in line]
        assert audits, run
        for line in audits:
            assert "scripts/python_advisories_accounted.tsv" in line, (run, line)
        assert not re.search(r"--ignore-vuln\s+[A-Z]", text), f"{run} passes an id of its own"
