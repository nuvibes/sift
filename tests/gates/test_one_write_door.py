# SPDX-License-Identifier: AGPL-3.0-or-later
"""One place decides whether Sift may change a file in somebody's library.

Sift runs as the logged-in user with write access to every drive, so the only thing between a
mistake and somebody's library is the code that decides; a granted folder is a permission, not a
read-only mount. So there is one door, `kernel/library_write.py`, which asks the filesystem, per
folder and at the moment of the write, whether Sift may write there. This proves:

- nobody else asks the filesystem that question (`check_folder_writable`): asking is deciding;
- the two features that may change a file somebody else put there, delete and organize, are the
  two the removal fence in `semgrep/python.yml` trusts, and each asks the door;
- a new file is made in a library folder in one place, the organizer's `stage_beside`, and given
  its name in one place, its `keep`, and both ask the door first.

Removing, renaming and moving anywhere else is refused by that semgrep fence, which leaves only
Sift's own folders (a cache, a staging area, the quarantine bin) to the files it exempts.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "sift"
FENCE = ROOT / "semgrep" / "python.yml"

#: The one module allowed to decide.
DOOR = SOURCE / "kernel" / "library_write.py"

#: The filesystem half of the decision, and the door's own ways in.
THE_FILESYSTEM_HALF = "check_folder_writable"
THE_DOOR = frozenset(
    {"check_may_change", "check_folder_may_change", "create_directory", "move_directory"}
)

#: Where the filesystem half may be named without deciding anything.
ALLOWED = {
    "kernel/library_write.py",
    # Where it is written, and where the content package says it out loud.
    "kernel/content/library.py",
    "kernel/content/__init__.py",
}

#: The features that may change a file somebody else put in a library, each reached from a press.
OWNERS = {
    "slices/delete/service.py": "Delete, pressed on a file or a pile",
    "slices/organize/service.py": "rename and move, pressed, or the batch rename a press queued",
}

#: What makes a new file in a library folder, and the method of the organizer that makes it.
NEW_FILE = "Staged"
MAKES_NEW_FILES = ("slices/organize/service.py", "stage_beside")
#: The organizer's methods that write into a library folder, each asking the door first.
ORGANIZER_WRITES = ("stage_beside", "keep")
#: The organizer's own way of asking the door, which turns a refusal into its own sentence.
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
    """Every module outside the door that asks the filesystem the door's question itself."""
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
    """Every function that makes a `Staged` new file other than the organizer's `stage_beside`,
    and every organizer write that does not ask the door first."""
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
    # A walk that read a handful of modules is pointed somewhere wrong.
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
    """The semgrep fence on removing, renaming and moving exempts the owners: if a feature were
    added there, this gate would have to learn that it asks the door too."""
    fence = FENCE.read_text(encoding="utf-8")
    assert "id: sift-no-file-removal-outside-delete-trash" in fence
    for where in OWNERS:
        assert f"- src/sift/{where}\n" in fence, where
    for primitive in ("os.replace(...)", "os.unlink(...)", "shutil.move(...)", "$P.unlink(...)"):
        assert f"pattern: {primitive}" in fence, primitive


def test_a_new_file_is_made_in_a_library_only_past_the_door() -> None:
    assert not new_files_past_the_door(SOURCE)


def test_the_door_is_where_this_gate_says_it_is() -> None:
    """The door is where this gate says it is, or every check would measure a moved file."""
    assert DOOR.is_file()
    body = DOOR.read_text(encoding="utf-8")
    # The door asks the FILESYSTEM, per folder, at the moment of the write.
    for named in ("check_may_change", "check_folder_may_change"):
        assert f"def {named}" in body, named
    assert f"{THE_FILESYSTEM_HALF}," in body or f"{THE_FILESYSTEM_HALF}(" in body


def _planted_tree(tmp_path: Path, planted: dict[str, str]) -> Path:
    """A copy of the parts of the tree these checks read, with `planted` written over it."""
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
    """Every exemption names a file that exists."""
    named = sorted({*ALLOWED, *OWNERS, MAKES_NEW_FILES[0]})
    missing = [one for one in named if not (SOURCE / one).is_file()]
    assert not missing, f"exempted files that are not there any more: {missing}"
