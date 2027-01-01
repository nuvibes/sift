# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

_SHARED = "auth"


def _slices_dir() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "src" / "sift" / "slices"
        if candidate.is_dir():
            return candidate
    raise AssertionError("could not find src/sift/slices from the test file")


def _imported_slice(module: str | None) -> tuple[str, bool] | None:
    if not module:
        return None
    parts = module.split(".")
    if len(parts) >= 3 and parts[0] == "sift" and parts[1] == "slices":
        return parts[2], len(parts) == 3
    return None


def foreign_slice_imports(owning_slice: str, source: str) -> list[str]:
    tree = ast.parse(source)
    offenders: list[str] = []

    def consider(imported: tuple[str, bool] | None) -> None:
        if imported is None:
            return
        name, at_the_front_door = imported
        if name == owning_slice:
            return
        if name == _SHARED:
            if not at_the_front_door:
                offenders.append(f"{_SHARED} past its front door")
            return
        offenders.append(name)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                consider(_imported_slice(alias.name))
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            consider(_imported_slice(node.module))
    return offenders


def _slice_files() -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    for path in _slices_dir().rglob("*.py"):
        if "tests" in path.parts:
            continue
        relative = path.relative_to(_slices_dir())
        slice_name = relative.parts[0]
        if slice_name.endswith(".py"):
            continue
        out.append((slice_name, path))
    return out


def test_no_slice_imports_another_slice() -> None:
    violations: list[str] = []
    for slice_name, path in _slice_files():
        for imported in foreign_slice_imports(slice_name, path.read_text("utf-8")):
            violations.append(f"{path.name} (in {slice_name}) imports the {imported} slice")
    assert not violations, "slices may only import the kernel and the auth slice:\n" + "\n".join(
        violations
    )


def test_the_gate_catches_a_cross_slice_import() -> None:
    planted = "from sift.slices.browse.service import BrowseService\n"
    assert foreign_slice_imports("download", planted) == ["browse"]


def test_the_gate_allows_importing_the_shared_auth_slice() -> None:
    allowed = "from sift.slices.auth import current_viewer, master_key\n"
    assert foreign_slice_imports("download", allowed) == []


def test_the_gate_refuses_reaching_past_the_shared_slices_front_door() -> None:
    planted = "from sift.slices.auth.crypto import seal_secret\n"
    assert foreign_slice_imports("download", planted) == ["auth past its front door"]

    by_module = "import sift.slices.auth.tuning\n"
    assert foreign_slice_imports("media_jobs", by_module) == ["auth past its front door"]


def test_the_gate_allows_the_shared_slice_reaching_into_itself() -> None:
    own = "from sift.slices.auth.crypto import seal_secret\n"
    assert foreign_slice_imports("auth", own) == []


def test_the_gate_allows_a_slice_importing_its_own_modules() -> None:
    own = "from sift.slices.browse.service import BrowseService\n"
    assert foreign_slice_imports("browse", own) == []


def hides_its_own_module(package: str, source: str, modules: set[str]) -> list[str]:
    bound = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.ImportFrom):
            bound += [
                one.asname or one.name
                for one in node.names
                if (node.module, one.name) != (package, one.asname or one.name)
            ]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            bound.append(node.name)
        elif isinstance(node, ast.Assign):
            bound += [target.id for target in node.targets if isinstance(target, ast.Name)]
    return [name for name in bound if name in modules]


def test_no_slice_binds_a_name_over_its_own_module() -> None:
    guilty = []
    for front in sorted(_slices_dir().glob("*/__init__.py")):
        package = f"sift.slices.{front.parent.name}"
        modules = {path.stem for path in front.parent.glob("*.py")} - {"__init__"}
        modules |= {path.parent.name for path in front.parent.glob("*/__init__.py")}
        guilty += [
            f"{package}.{name}"
            for name in hides_its_own_module(package, front.read_text("utf-8"), modules)
        ]
    assert not guilty, (
        "these names hide the module of the same name, so a test that patches the module through "
        "the slice patches nothing. In the slice's __init__ write `from sift.slices.x import "
        "router`, not `from sift.slices.x.router import router`, and mount x.router.router:\n"
        + "\n".join(guilty)
    )


def test_a_name_bound_over_a_module_is_found() -> None:
    planted = (
        "from sift.slices.songs.router import router\n"
        "from sift.slices.songs.icons_router import router as icons_router\n"
        "from sift.slices.songs import schema\n"
        "from sift.slices.songs.service import SERVICE\n"
        "def jobs() -> None: ...\n"
    )
    modules = {"router", "icons_router", "schema", "service", "jobs"}
    assert hides_its_own_module("sift.slices.songs", planted, modules) == [
        "router",
        "icons_router",
        "jobs",
    ]
