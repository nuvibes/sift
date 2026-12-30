# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file call a move, a rename or a folder removal makes goes through `long_paths`.

Where the long-path setting of Windows is off, an ordinary path over the limit fails as if the
file were not there. So in the files listed here a call that names a file is handed
`system_path(...)`, or `system_tree(...)` for a walk, written in the call itself. A path that skips
it works until somebody's folders are deep enough, which no other test would notice.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

#: Where the seam holds. A file joins the list with its calls routed, and never leaves it.
HELD = (
    *sorted((SOURCE / "slices" / "organize").glob("*.py")),
    *(
        SOURCE / "kernel" / name
        for name in ("library_write.py", "paths.py", "storage_waits.py", "uncached.py")
    ),
)

SEAM = frozenset({"system_path", "system_tree"})

#: More paths than any call is given: `real_path` stands for `os.path.realpath`, whose answer can
#: come back in the extended form and must not travel on in it.
NEVER = 99

#: How many leading arguments of each call are paths.
_OS = {
    **dict.fromkeys(
        (
            *("access", "chmod", "listdir", "lstat", "makedirs", "mkdir", "open", "readlink"),
            *("remove", "removedirs", "rmdir", "scandir", "stat", "statvfs", "truncate"),
            *("unlink", "utime", "walk"),
        ),
        1,
    ),
    **dict.fromkeys(("link", "rename", "renames", "replace", "symlink"), 2),
}
_OS_PATH = dict.fromkeys(
    (
        *("exists", "getatime", "getctime", "getmtime", "getsize", "isdir", "isfile"),
        *("isjunction", "islink", "ismount", "lexists"),
    ),
    1,
) | {"samefile": 2, "realpath": NEVER}
_SHUTIL = {
    **dict.fromkeys(("disk_usage", "rmtree"), 1),
    **dict.fromkeys(("copy", "copy2", "copyfile", "copytree", "move"), 2),
}
_MODULES = {"os": _OS, "os.path": _OS_PATH, "shutil": _SHUTIL, "io": {"FileIO": 1, "open": 1}}

#: Windows' own calls that take a path, by the argument it is in.
_WINDOWS_CALLS = {"CreateFileW", "GetVolumePathNameW", "RtlDosPathNameToNtPathName_U"}

#: What a `Path` asks the disk by itself, which no seam can reach.
_PATH_METHODS = frozenset(
    {
        *("exists", "glob", "hardlink_to", "is_dir", "is_file", "is_junction", "is_mount"),
        *("is_symlink", "iterdir", "lstat", "mkdir", "read_bytes", "read_text", "readlink"),
        *("rename", "resolve", "rglob", "rmdir", "samefile", "stat", "symlink_to", "touch"),
        *("unlink", "walk", "write_bytes", "write_text"),
    }
)

#: Objects that are not a path, whose method has a path method's name.
_NOT_A_PATH = {
    ("batch.py", "self._organizer.rename"),
    ("router.py", "organizer.rename"),
}


#: What calls the function it is given, with the arguments after it.
_HANDS_ON = frozenset({"partial", "asyncio.to_thread"})


def _dotted(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _paths_of(node: ast.expr) -> int | None:
    """How many paths the function named here is given, or None where it names no file."""
    name = _dotted(node)
    if name == "open":
        return 1
    module, _, called = name.rpartition(".")
    if called in _WINDOWS_CALLS:
        return 1
    return _MODULES.get(module, {}).get(called)


def _through_the_seam(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and _dotted(node.func) in SEAM


def _declares(node: ast.Attribute, parents: dict[ast.AST, ast.AST]) -> bool:
    """`library.CreateFileW.argtypes = ...`, which calls nothing."""
    parent = parents.get(node)
    return isinstance(parent, ast.Attribute) and parent.attr in {"argtypes", "restype"}


def bare_calls(source: str, name: str) -> Iterator[str]:
    """Each place in `source` that hands the system a path the seam has not made whole."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute | ast.Name) or not isinstance(node.ctx, ast.Load):
            continue
        parent = parents.get(node)
        said = f"{name}:{node.lineno}: {ast.unparse(node)}"
        count = _paths_of(node)
        if count is None:
            if (
                isinstance(node, ast.Attribute)
                and node.attr in _PATH_METHODS
                and (name, _dotted(node)) not in _NOT_A_PATH
            ):
                yield said
            continue
        if isinstance(node, ast.Attribute) and _declares(node, parents):
            continue
        given: list[ast.expr] = []
        if isinstance(parent, ast.Call):
            if parent.func is node:
                given = parent.args[:count]
            elif _dotted(parent.func) in _HANDS_ON and parent.args[0] is node:
                given = parent.args[1 : 1 + count]
        elif not isinstance(parent, ast.keyword) and _dotted(node) == "io.FileIO":
            continue  # a type, in an annotation
        if len(given) < count or not all(_through_the_seam(one) for one in given):
            yield said


def test_every_file_call_is_handed_a_whole_path() -> None:
    found = [
        one for path in HELD for one in bare_calls(path.read_text(encoding="utf-8"), path.name)
    ]
    assert not found, (
        "Hand each of these `system_path(path)` from sift.kernel.long_paths in the call itself, "
        "so a path past Windows' limit works:\n" + "\n".join(found)
    )


@pytest.mark.parametrize(
    "bare",
    [
        "os.stat(path)",
        "os.replace(system_path(one), other)",
        "partial(os.path.lexists, path)",
        "ask(base, os.path.isdir)",
        "Path(os.path.realpath(system_path(path)))",
        "open(path, 'rb')",
        "path.exists()",
        "ask(base, path.is_dir)",
        "shutil.disk_usage(folder)",
        "library.CreateFileW(str(path), 0)",
    ],
)
def test_a_bare_call_is_seen(bare: str) -> None:
    assert list(bare_calls(bare, "planted.py"))


@pytest.mark.parametrize(
    "routed",
    [
        "os.stat(system_path(path))",
        "os.rename(system_path(one), system_path(other))",
        "partial(os.path.lexists, system_path(path))",
        "asyncio.to_thread(os.mkdir, system_path(path))",
        "os.walk(system_tree(folder))",
        "library.CreateFileW(system_path(path), 0)",
        "library.CreateFileW.restype",
        "path.name",
    ],
)
def test_a_routed_call_is_not(routed: str) -> None:
    assert not list(bare_calls(routed, "planted.py"))
