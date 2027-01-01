# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import inspect
import textwrap

import pytest

import sift.main  # noqa: F401
from sift.kernel.db import STEPS_LAST_SHIPPED_IN, registered_components, too_old_to_bring_forward

pytestmark = [pytest.mark.gate, pytest.mark.unit]


def chained_branches(source: str) -> list[int]:
    tree = ast.parse(textwrap.dedent(source))
    function = tree.body[0]
    if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
        raise AssertionError("that source is not a single function definition")
    return [
        statement.lineno
        for statement in function.body
        if isinstance(statement, ast.If) and statement.orelse
    ]


@pytest.mark.regression
def test_no_registered_initializer_chains_its_steps() -> None:
    offenders: list[str] = []
    for component in registered_components().values():
        source = inspect.getsource(component.initialize)
        for line in chained_branches(source):
            offenders.append(f"{component.name} ({component.initialize.__qualname__}), step {line}")

    assert not offenders, (
        "these migration steps hang off a previous step, so a database more than one version "
        "behind applies the first and silently skips the rest: " + ", ".join(offenders)
    )


def test_the_check_catches_a_planted_chain() -> None:
    planted = """
        async def initialize(connection, on_disk):
            if on_disk < 1:
                await connection.execute("CREATE TABLE t (id TEXT)")
            elif on_disk < 2:
                await connection.execute("ALTER TABLE t ADD COLUMN a TEXT")
    """
    assert chained_branches(planted) == [3]


def test_the_check_passes_independent_steps() -> None:
    clean = """
        async def initialize(connection, on_disk):
            if on_disk < 1:
                await connection.execute("CREATE TABLE t (id TEXT)")
            if 0 < on_disk < 2:
                await connection.execute("ALTER TABLE t ADD COLUMN a TEXT")
            if 0 < on_disk < 3:
                await connection.execute("ALTER TABLE t ADD COLUMN b TEXT")
    """
    assert chained_branches(clean) == []


def test_a_branch_inside_a_step_is_left_alone() -> None:
    nested = """
        async def initialize(connection, on_disk):
            if on_disk < 1:
                if connection is None:
                    return
                else:
                    await connection.execute("CREATE TABLE t (id TEXT)")
    """
    assert chained_branches(nested) == []


def test_every_component_says_which_version_its_first_step_creates() -> None:
    missing = sorted(
        name for name, component in registered_components().items() if component.baseline is None
    )
    assert not missing, (
        "these components declare no baseline, so a library older than their first step would "
        "be handed to it: " + ", ".join(missing)
    )


def test_a_library_below_a_baseline_is_named_and_one_at_it_is_not() -> None:
    at_the_baseline = {
        name: component.baseline or component.version
        for name, component in registered_components().items()
    }
    assert too_old_to_bring_forward(at_the_baseline) is None
    assert too_old_to_bring_forward({}) is None, "a new library has nothing recorded"

    faces = registered_components()["faces"]
    assert faces.baseline is not None and faces.baseline > 1
    refused = too_old_to_bring_forward({**at_the_baseline, "faces": faces.baseline - 1})
    assert refused is not None
    assert f"Sift {STEPS_LAST_SHIPPED_IN}" in refused, "the refusal names the release to use"
    assert "Nothing was changed" in refused
