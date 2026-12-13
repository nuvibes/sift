# SPDX-License-Identifier: AGPL-3.0-or-later
"""Picture preparation that has moved into a step process stays out of the backend's process.

A job's cropping, fitting and aligning in the backend shares the interpreter's lock with every
request being answered. Once a function has moved into a preparation step (`kernel.ml.steps`),
it is named in `MOVED`, and its module in `STEP_MODULES`: the modules only a step process
imports. Three rules hold them there:

1. a moved function is called only from a step module;
2. a moved function is defined in a step module;
3. no other module of the application imports a step module (the backend names a step by a
   string, `Step(module, function)`, which imports nothing).

Tests are exempt: they run steps in their own process on purpose.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "src" / "sift"

#: Each moved function, as `package.module.function`.
MOVED: frozenset[str] = frozenset(
    {
        "sift.slices.watermarks.read.apply_tables",
        "sift.slices.watermarks.read.cuts",
        "sift.slices.watermarks.read.for_detector",
        "sift.slices.watermarks.read.for_reader",
        "sift.slices.watermarks.read.pieces_of",
        "sift.slices.watermarks.read.resample",
        "sift.slices.watermarks.read.stretch",
        "sift.slices.watermarks.read.stretch_tables",
        "sift.slices.watermarks.read.strips",
        "sift.slices.faces.fitting.add_border",
        "sift.slices.faces.fitting.align",
        "sift.slices.faces.fitting.anchor_blob",
        "sift.slices.faces.fitting.fit",
        "sift.slices.faces.fitting.letterbox",
        "sift.slices.faces.fitting.pyramid_blob",
        "sift.slices.faces.fitting.read",
        "sift.slices.faces.fitting.read_anchor",
        "sift.slices.faces.fitting.read_pyramid",
        "sift.slices.faces.fitting.similarity_transform",
        "sift.slices.faces.fitting.suppress",
        "sift.slices.faces.fitting.warp",
        "sift.slices.faces.prepare.looked_closer",
        "sift.slices.faces.prepare.measure",
        "sift.slices.faces.prepare.ranked",
        "sift.slices.faces.regroup_steps.grouped",
        "sift.slices.faces.regroup_steps.matched",
        "sift.slices.faces.regroup_steps.middle",
        "sift.slices.semantic.prepare.picture_input",
    }
)

#: Each module only a step process imports, as `package.module`.
STEP_MODULES: frozenset[str] = frozenset(
    {
        "sift.slices.watermarks.prepare",
        "sift.slices.watermarks.read",
        "sift.slices.faces.fitting",
        "sift.slices.faces.prepare",
        "sift.slices.faces.regroup_steps",
        "sift.slices.semantic.prepare",
        "sift.slices.media_jobs.fingerprinting",
        "sift.slices.media_jobs.interleave",
    }
)


def module_of(path: Path) -> str:
    parts = list(path.relative_to(SOURCE.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def production_files() -> list[Path]:
    return [
        path
        for path in sorted(SOURCE.rglob("*.py"))
        if "tests" not in path.relative_to(SOURCE).parts
    ]


def _names(tree: ast.AST, module: str) -> dict[str, str]:
    """What each local name stands for, as a dotted name, from this source's imports."""
    names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
                else:
                    root = alias.name.split(".")[0]
                    names[root] = root
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = module.split(".")[: -node.level]
                base = ".".join([*anchor, base] if base else anchor)
            for alias in node.names:
                names[alias.asname or alias.name] = f"{base}.{alias.name}"
    return names


def _dotted(node: ast.expr, names: dict[str, str], module: str) -> str | None:
    """The dotted name an expression like `read.stretch` or `stretch` stands for, or None."""
    attributes: list[str] = []
    while isinstance(node, ast.Attribute):
        attributes.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    root = names.get(node.id, f"{module}.{node.id}")
    return ".".join([root, *reversed(attributes)])


def calls_of_moved(source: str, module: str, moved: frozenset[str]) -> list[str]:
    """Each call in this source of a moved function, by line."""
    tree = ast.parse(source)
    names = _names(tree, module)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            target = _dotted(node.func, names, module)
            if target in moved:
                found.append(f"line {node.lineno}: {target}")
    return found


def imports_of_step_modules(source: str, module: str, step_modules: frozenset[str]) -> list[str]:
    """Each import in this source that reaches a step module."""
    tree = ast.parse(source)
    found: list[str] = []
    for name in set(_names(tree, module).values()):
        for step in step_modules:
            if name == step or name.startswith(f"{step}."):
                found.append(name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in step_modules or any(
                    alias.name.startswith(f"{step}.") for step in step_modules
                ):
                    found.append(alias.name)
    return sorted(set(found))


def test_a_moved_function_is_called_only_where_a_step_runs() -> None:
    offenders: list[str] = []
    for path in production_files():
        module = module_of(path)
        if module in STEP_MODULES:
            continue
        source = path.read_text(encoding="utf-8")
        for found in calls_of_moved(source, module, MOVED):
            offenders.append(f"{path.relative_to(REPO)} {found}")
        for found in imports_of_step_modules(source, module, STEP_MODULES):
            offenders.append(f"{path.relative_to(REPO)} imports {found}")
    assert not offenders, (
        "\nPreparation that runs in a step process is called or imported in the backend's own:\n  "
        + "\n  ".join(offenders)
        + "\nAsk for it through its Step (kernel.ml.steps) instead.\n"
    )


def test_every_name_on_the_lists_exists_and_each_moved_function_lives_in_a_step_module() -> None:
    known = {module_of(path): path for path in production_files()}
    for step in STEP_MODULES:
        assert step in known, f"{step} is not a module of the application"
    for name in MOVED:
        module, _, function = name.rpartition(".")
        assert module in STEP_MODULES, f"{name} is moved but its module is not a step module"
        tree = ast.parse(known[module].read_text(encoding="utf-8"))
        defined = {
            node.name
            for node in tree.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        assert function in defined, f"{name} is not defined in {module}"


# --- the rule's own checks ------------------------------------------------------------------------

_PLANTED = frozenset({"sift.slices.thing.prepare.fit"})
_STEPS = frozenset({"sift.slices.thing.prepare"})


@pytest.mark.parametrize(
    "source",
    [
        "from sift.slices.thing import prepare\nprepare.fit(x)\n",
        "from sift.slices.thing.prepare import fit\nfit(x)\n",
        "from sift.slices.thing.prepare import fit as f\nf(x)\n",
        "import sift.slices.thing.prepare as p\np.fit(x)\n",
        "import sift.slices.thing.prepare\nsift.slices.thing.prepare.fit(x)\n",
        "from .prepare import fit\nfit(x)\n",
        "from . import prepare\nprepare.fit(x)\n",
    ],
)
def test_the_rule_catches_every_spelling_of_a_call(source: str) -> None:
    assert calls_of_moved(source, "sift.slices.thing.service", _PLANTED)
    assert imports_of_step_modules(source, "sift.slices.thing.service", _STEPS)


def test_the_rule_catches_a_call_inside_the_defining_module() -> None:
    assert calls_of_moved("def g():\n    fit(x)\n", "sift.slices.thing.prepare", _PLANTED)


def test_the_rule_passes_a_step_named_by_its_string_and_another_function() -> None:
    named = (
        "from sift.kernel.ml.steps import Step\n"
        "FIT = Step('sift.slices.thing.prepare', 'fit')\n"
        "from sift.slices.thing import read\nread.fit(x)\nfit2(x)\n"
    )
    assert calls_of_moved(named, "sift.slices.thing.service", _PLANTED) == []
    assert imports_of_step_modules(named, "sift.slices.thing.service", _STEPS) == []


def test_module_names_are_read_from_paths() -> None:
    assert module_of(SOURCE / "kernel" / "ml" / "steps.py") == "sift.kernel.ml.steps"
    assert module_of(SOURCE / "kernel" / "ml" / "__init__.py") == "sift.kernel.ml"
