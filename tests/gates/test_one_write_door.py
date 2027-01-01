# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "sift"
FENCE = ROOT / "semgrep" / "python.yml"

DOOR = SOURCE / "kernel" / "library_write.py"

THE_FILESYSTEM_HALF = "check_folder_writable"
THE_DOOR = frozenset(
    {"check_may_change", "check_folder_may_change", "create_directory", "move_directory"}
)

ALLOWED = {
    "kernel/library_write.py",
    "kernel/content/library.py",
    "kernel/content/__init__.py",
}

OWNERS = {
    "slices/delete/service.py": "Delete, pressed on a file or a pile",
    "slices/organize/service.py": "rename and move, pressed, or the batch rename a press queued",
}

NEW_FILE = "Staged"
MAKES_NEW_FILES = ("slices/organize/service.py", "stage_beside")
ORGANIZER_WRITES = ("stage_beside", "keep")
ORGANIZER_ASKS = "_check_writable"


def _python_files(source: Path) -> list[Path]:
    return [
        path
        for path in source.rglob("*.py")
        if "tests" not in path.parts and "testing" not in path.parts
    ]


def _names(tree: ast.AST) -> set[str]:
    named: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            named.add(node.id)
        elif isinstance(node, ast.Attribute):
            named.add(node.attr)
        elif isinstance(node, ast.alias):
            named.add(node.name.rsplit(".", 1)[-1])
    return named


def _asks_the_door(tree: ast.AST) -> bool:
    return bool(_names(tree) & (THE_DOOR | {ORGANIZER_ASKS}))


def _functions(tree: ast.AST) -> dict[str, ast.AST]:
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }


def second_doors(source: Path) -> list[str]:
    found: list[str] = []
    for path in _python_files(source):
        where = path.relative_to(source).as_posix()
        if where in ALLOWED:
            continue
        if THE_FILESYSTEM_HALF in _names(ast.parse(path.read_text(encoding="utf-8"))):
            found.append(f"{where} asks `{THE_FILESYSTEM_HALF}` itself")
    return found


def owners_past_the_door(source: Path) -> list[str]:
    found: list[str] = []
    for where in OWNERS:
        tree = ast.parse((source / where).read_text(encoding="utf-8"))
        if not _asks_the_door(tree):
            found.append(f"{where} changes files without asking the door")
    return found


def new_files_past_the_door(source: Path) -> list[str]:
    found: list[str] = []
    for path in _python_files(source):
        where = path.relative_to(source).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name, function in _functions(tree).items():
            makes = any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == NEW_FILE
                for node in ast.walk(function)
            )
            if makes and (where, name) != MAKES_NEW_FILES:
                found.append(f"{where}:{name} makes a new file in a library itself")
    organizer = ast.parse((source / MAKES_NEW_FILES[0]).read_text(encoding="utf-8"))
    methods = _functions(organizer)
    for name in ORGANIZER_WRITES:
        if name not in methods or not _asks_the_door(methods[name]):
            found.append(f"{MAKES_NEW_FILES[0]}:{name} writes without asking the door")
    return found


def test_only_the_door_asks_whether_a_library_folder_may_be_changed() -> None:
    scanned = _python_files(SOURCE)
    assert len(scanned) > 200, f"only {len(scanned)} modules scanned: the walk is wrong"
    offenders = second_doors(SOURCE)
    assert not offenders, (
        "\nThe permission to change somebody's library is decided outside the one place that may "
        "decide it.\n\n"
        + "\n".join(f"  {one}" for one in offenders)
        + "\n\nAsk `sift.kernel.library_write` instead: `check_may_change` for one folder, or "
        "`check_folder_may_change` for each folder of a move.\n"
    )


def test_the_features_that_change_somebodys_files_ask_the_door() -> None:
    assert not owners_past_the_door(SOURCE)


def test_the_removal_fence_trusts_exactly_these_features() -> None:
    fence = FENCE.read_text(encoding="utf-8")
    assert "id: sift-no-file-removal-outside-delete-trash" in fence
    for where in OWNERS:
        assert f"- src/sift/{where}\n" in fence, where
    for primitive in ("os.replace(...)", "os.unlink(...)", "shutil.move(...)", "$P.unlink(...)"):
        assert f"pattern: {primitive}" in fence, primitive


def test_a_new_file_is_made_in_a_library_only_past_the_door() -> None:
    assert not new_files_past_the_door(SOURCE)


def test_the_door_is_where_this_gate_says_it_is() -> None:
    assert DOOR.is_file()
    body = DOOR.read_text(encoding="utf-8")
    for named in ("check_may_change", "check_folder_may_change"):
        assert f"def {named}" in body, named
    assert f"{THE_FILESYSTEM_HALF}," in body or f"{THE_FILESYSTEM_HALF}(" in body


def _planted_tree(tmp_path: Path, planted: dict[str, str]) -> Path:
    source = tmp_path / "sift"
    for where in {*OWNERS, MAKES_NEW_FILES[0]}:
        (source / where).parent.mkdir(parents=True, exist_ok=True)
        (source / where).write_text((SOURCE / where).read_text(encoding="utf-8"), encoding="utf-8")
    for where, text in planted.items():
        (source / where).parent.mkdir(parents=True, exist_ok=True)
        (source / where).write_text(text, encoding="utf-8")
    return source


def _without_the_door(where: str) -> str:
    text = (SOURCE / where).read_text(encoding="utf-8")
    for name in sorted(THE_DOOR | {ORGANIZER_ASKS}):
        text = text.replace(name, "nothing_at_all")
    return text


def _caught(source: Path) -> list[str]:
    return [*second_doors(source), *owners_past_the_door(source), *new_files_past_the_door(source)]


@pytest.mark.parametrize(
    "planted",
    [
        {"slices/sneaky.py": "from x import check_folder_writable\n"},
        {"slices/sneaky.py": "def sneak():\n    return Staged(asset_id='a')\n"},
        {"slices/delete/service.py": _without_the_door("slices/delete/service.py")},
        {"slices/organize/service.py": _without_the_door("slices/organize/service.py")},
    ],
    ids=["second door", "new file elsewhere", "delete without the door", "organize without it"],
)
def test_a_way_past_the_door_is_caught(planted: dict[str, str], tmp_path: Path) -> None:
    assert _caught(_planted_tree(tmp_path / "clean", {})) == [], "the untouched copy passes"
    assert _caught(_planted_tree(tmp_path / "planted", planted))


def test_the_allowed_list_is_all_still_real() -> None:
    named = sorted({*ALLOWED, *OWNERS, MAKES_NEW_FILES[0]})
    missing = [one for one in named if not (SOURCE / one).is_file()]
    assert not missing, f"exempted files that are not there any more: {missing}"
