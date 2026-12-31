# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file call on a library path goes through `long_paths`.

Where the long-path setting of Windows is off, an ordinary path over the limit fails as if the
file were not there. So in a HELD file a call that names a file is handed `system_path(...)`, or
`system_tree(...)` for a walk, written in the call itself, on Sift's own files too: a path that
fits keeps its form. Which are held is in `data/whole_paths.json` with organize's, and there is every other file
that calls the disk: `own`,
with why it is never given a library path, or `owed`, which only shrinks.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from functools import cache
from itertools import pairwise
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

RECORD = json.loads(
    (Path(__file__).parent / "data" / "whole_paths.json").read_text(encoding="utf-8")
)

#: Where the seam holds. A file joins the list with its calls routed, and never leaves it.
HELD = (
    *sorted((SOURCE / "slices" / "organize").glob("*.py")),
    *(SOURCE / name for name in RECORD["held"]),
)

SEAM = frozenset({"system_path", "system_tree", "tool_path"})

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
_MODULES = {
    **{"os": _OS, "os.path": _OS_PATH, "shutil": _SHUTIL, "io": {"FileIO": 1, "open": 1}},
    **{"zipfile": {"ZipFile": 1}, "sqlite3": {"connect": 1}, "Image": {"open": 1}},
}

#: Windows' own calls that take a path, which is their first argument.
_WINDOWS_CALLS = frozenset(
    {
        *("CreateFileW", "FindFirstFileExW", "GetVolumePathNameW", "RtlDosPathNameToNtPathName_U"),
        "SetNamedSecurityInfoW",
    }
)

#: What makes a scratch file or folder where its `dir` says.
_SCRATCH = frozenset({"NamedTemporaryFile", "TemporaryDirectory", "mkdtemp", "mkstemp"})

#: What a `Path` asks the disk by itself, which no seam can reach.
_PATH_METHODS = frozenset(
    {
        *("chmod", "exists", "glob", "hardlink_to", "is_dir", "is_file", "is_junction", "is_mount"),
        *("is_symlink", "iterdir", "lstat", "mkdir", "read_bytes", "read_text", "readlink"),
        *("rename", "resolve", "rglob", "rmdir", "samefile", "stat", "symlink_to", "touch"),
        *("unlink", "walk", "write_bytes", "write_text"),
    }
)

#: Objects that are not a path, whose method has a path method's name.
_NOT_A_PATH = {
    ("archives.py", "entry.is_dir"),
    ("batch.py", "self._organizer.rename"),
    ("changing.py", "self._changes.open"),
    ("opened.py", "opened.stat"),
    ("opened.py", "self.stat"),
    # Sift's own source, and files of Linux's own: never a library's.
    ("unpacking.py", "member.is_dir"),
    ("ingress.py", "module.read_text"),
    ("ingress.py", "source_root.rglob"),
    ("mounts.py", "_MOUNTS.read_text"),
    ("mounts.py", "rotational.read_text"),
    ("router.py", "held.stat"),
    ("router.py", "organizer.rename"),
    ("service.py", "self._cache.touch"),
    ("transfer.py", "self._store.open"),
}

#: What a file is opened for, which no other `open` is told.
_MODE = re.compile(r"[rwxa][bt+]*")

#: What calls the function it is given, with the arguments after it.
_HANDS_ON = frozenset({"partial", "asyncio.to_thread"})

#: What is called to open a file, and also written as a type.
_ALSO_TYPES = ("FileIO", "FileResponse", "ZipFile")

#: What a call is made whole by, or a path that makes itself whole.
_WHOLE = SEAM | {"HeardPath", "BytesIO"}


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
    if (called or getattr(node, "attr", "")) in _WINDOWS_CALLS or called == "FileResponse":
        return 1
    return _MODULES.get(module, {}).get(called)


def _through_the_seam(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if _dotted(node.func).endswith("create_unicode_buffer") and node.args:
        return _through_the_seam(node.args[0])
    return _dotted(node.func) in _WHOLE


def _declares(node: ast.Attribute, parents: dict[ast.AST, ast.AST]) -> bool:
    """`library.CreateFileW.argtypes = ...`, which calls nothing."""
    parent = parents.get(node)
    return isinstance(parent, ast.Attribute) and parent.attr in {"argtypes", "restype"}


def _asks_as_a_path(node: ast.Attribute, parent: ast.AST | None) -> bool:
    """Whether this is a `Path` asking the disk itself, by the method and what it is given."""
    call = parent if isinstance(parent, ast.Call) and parent.func is node else None
    if node.attr == "open":
        if call is None or (isinstance(node.value, ast.Call) and _through_the_seam(node.value)):
            return False
        first = call.args[0] if call.args else None
        told = isinstance(first, ast.Constant) and _MODE.fullmatch(str(first.value))
        return bool(told) or not call.args
    if node.attr == "replace":
        # Of text and of a date it takes two, or names what it changes.
        return call is not None and len(call.args) == 1 and not call.keywords
    if node.attr not in _PATH_METHODS or _dotted(node).startswith("ast."):
        return False
    # A path is renamed or resolved with one argument; a store's own method takes more.
    return call is None or node.attr not in {"rename", "resolve"} or len(call.args) < 2


def _scratch_beside(node: ast.AST) -> Iterator[ast.expr]:
    """The folder a scratch file is made in, where the call names one."""
    if not isinstance(node, ast.Call):
        return
    makes = node.args[0] if _dotted(node.func) in _HANDS_ON else node.func
    if _dotted(makes).rpartition(".")[2] in _SCRATCH:
        yield from (one.value for one in node.keywords if one.arg == "dir")


def _lists(node: ast.AST, bound: set[str]) -> bool:
    """Whether this goes through a folder's own entries."""
    return any(
        (isinstance(one, ast.Name) and one.id in bound)
        or (isinstance(one, ast.Call) and _dotted(one.func) in {"os.scandir", "listed"})
        for one in ast.walk(node)
    )


def _scope(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.AST:
    """The function this stands in, or the module."""
    while node in parents and not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        node = parents[node]
    return node


def _entries_in(scope: ast.AST) -> set[str]:
    """The names that are a folder's entries here, which ask of themselves what a listing said."""
    found = {
        one.arg
        for one in ast.walk(scope)
        if isinstance(one, ast.arg) and one.annotation and "DirEntry" in ast.unparse(one.annotation)
    }
    bound = {
        one.optional_vars.id
        for node in ast.walk(scope)
        if isinstance(node, ast.With)
        for one in node.items
        if isinstance(one.optional_vars, ast.Name) and _lists(one.context_expr, set())
    }
    bound |= {
        one.id
        for node in ast.walk(scope)
        if isinstance(node, ast.Assign) and _lists(node.value, set())
        for one in node.targets
        if isinstance(one, ast.Name)
    }
    for node in ast.walk(scope):
        if isinstance(node, ast.For | ast.comprehension) and _lists(node.iter, bound):
            last = node.target.elts[-1] if isinstance(node.target, ast.Tuple) else node.target
            found |= {last.id} if isinstance(last, ast.Name) else set()
    return found


def _bare(node: ast.Attribute | ast.Name, parent: ast.AST | None, name: str) -> bool:
    """Whether this names a call that is not handed every path whole."""
    count = _paths_of(node)
    if count is None:
        return (
            isinstance(node, ast.Attribute)
            and _asks_as_a_path(node, parent)
            and (name, _dotted(node)) not in _NOT_A_PATH
        )
    given: list[ast.expr] = []
    if isinstance(parent, ast.Call):
        if parent.func is node:
            given = parent.args[:count]
        elif _dotted(parent.func) in _HANDS_ON and parent.args[0] is node:
            given = parent.args[1 : 1 + count]
    elif _dotted(node).endswith(_ALSO_TYPES) and not (
        isinstance(parent, ast.keyword) and parent.arg != "response_class"
    ):
        return False  # a type, in an annotation
    return len(given) < count or not all(_through_the_seam(one) for one in given)


def bare_calls(source: str, name: str) -> Iterator[str]:
    """Each place in `source` that hands the system a path the seam has not made whole."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    entries = cache(_entries_in)

    def is_bare(node: ast.AST) -> bool:
        if not isinstance(node, ast.Attribute | ast.Name) or not isinstance(node.ctx, ast.Load):
            return False
        if isinstance(node, ast.Attribute):
            if _declares(node, parents):
                return False
            if isinstance(node.value, ast.Name) and node.value.id in entries(_scope(node, parents)):
                # An entry's own path has the form its folder was asked in; `listed` answers plain.
                return node.attr == "path"
        return _bare(node, parents.get(node), name)

    for node in ast.walk(tree):
        yield from (
            f"{name}:{one.lineno}: {ast.unparse(one)}"
            for one in _scratch_beside(node)
            if not _through_the_seam(one)
        )
        if is_bare(node):
            assert isinstance(node, ast.expr)
            yield f"{name}:{node.lineno}: {ast.unparse(node)}"


def _bare_in(path: Path) -> list[str]:
    return list(bare_calls(path.read_text(encoding="utf-8"), path.name))


def test_every_file_call_is_handed_a_whole_path() -> None:
    found = [one for path in HELD for one in _bare_in(path)]
    assert not found, (
        "Hand each of these `system_path(path)` from sift.kernel.long_paths in the call itself "
        "(`open_whole` for a `Path.open`, `listed` for an entry's `path`), so a path past Windows' "
        "limit works:\n" + "\n".join(found)
    )


def test_every_other_file_that_calls_the_disk_says_why_it_may() -> None:
    held = {path.relative_to(SOURCE).as_posix() for path in HELD}
    calls = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if "tests" not in path.parts and "testing" not in path.parts and _bare_in(path)
    }
    assert len(calls) > 80, "the walk that finds the files stopped finding them"
    listed = {*RECORD["own"], *RECORD["owed"]}
    assert not calls - held - listed, (
        "These call the disk without the seam. Route the calls and add the file to `held`, or, if "
        "it is never given a library path, to `own` in data/whole_paths.json with why: "
        f"{sorted(calls - held - listed)}"
    )
    assert not listed - calls, f"nothing there to excuse: {sorted(listed - calls)}"
    assert not held & listed, f"held, so no longer excused: {sorted(held & listed)}"
    assert not {*RECORD["own"]} & {*RECORD["owed"]}
    assert all(RECORD["own"].values())


def bare_inputs(source: str) -> Iterator[int]:
    """The lines where ffmpeg is told to read a path as `str(...)` writes it."""
    for node in ast.walk(ast.parse(source)):
        words = node.args if isinstance(node, ast.Call) else getattr(node, "elts", [])
        for word, told in pairwise(words):
            if ast.unparse(word) == "'-i'" and ast.unparse(told).startswith("str("):
                yield told.lineno


#: Whose slice is still owed.
_INPUTS_OWED = {"slices/swap/transfer.py"}


def test_a_program_is_told_a_path_it_can_open() -> None:
    found = {
        f"{path.relative_to(SOURCE).as_posix()}:{line}"
        for path in SOURCE.rglob("*.py")
        if "tests" not in path.parts and path.relative_to(SOURCE).as_posix() not in _INPUTS_OWED
        for line in bare_inputs(path.read_text(encoding="utf-8"))
    }
    assert not found, f"name the input `tool_path(path)`: {sorted(found)}"
    assert list(bare_inputs("argv += ['-i', str(source)]")) == [1]
    assert not list(bare_inputs("argv += ['-i', tool_path(source)]"))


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
        "library().CreateFileW(str(path), 0)",
        "adv.SetNamedSecurityInfoW(ctypes.create_unicode_buffer(str(path)), 1)",
        "path.open('rb')",
        "path.open()",
        "made.replace(copy)",
        "FileResponse(path, media_type=kind)",
        "zipfile.ZipFile(archive)",
        "tempfile.mkdtemp(dir=folder)",
        "asyncio.to_thread(tempfile.mkdtemp, dir=folder)",
        "for one in os.scandir(system_path(folder)):\n    one.path",
        "def one():\n    found = os.scandir(system_path(folder))\n    return [one.path for one in found]",
        "with os.scandir(system_path(folder)) as found:\n    [one.path for one in found]",
    ],
)
def test_a_bare_call_is_seen(bare: str) -> None:
    assert list(bare_calls(bare, "planted.py"))


@pytest.mark.parametrize(
    "routed",
    [
        "os.stat(system_path(path))",
        "adv.SetNamedSecurityInfoW(ctypes.create_unicode_buffer(system_path(path)), 1)",
        "os.rename(system_path(one), system_path(other))",
        "partial(os.path.lexists, system_path(path))",
        "asyncio.to_thread(os.mkdir, system_path(path))",
        "os.walk(system_tree(folder))",
        "library.CreateFileW(system_path(path), 0)",
        "library.CreateFileW.restype",
        "path.name",
        "HeardPath(path, waited).open('rb')",
        "archive.open(member)",
        "tempfile.mkdtemp(dir=system_tree(folder))",
        "tempfile.TemporaryDirectory(prefix='sift-')",
        "for one, entry in listed(folder):\n    entry.stat(follow_symlinks=False)",
        "def one(entry: os.DirEntry[str]):\n    return entry.is_dir()",
        "def one() -> FileResponse: ...",
        "service.rename(collection_id, name)",
        "ast.walk(tree)",
        "text.replace(one, other)",
    ],
)
def test_a_routed_call_is_not(routed: str) -> None:
    assert not list(bare_calls(routed, "planted.py"))
