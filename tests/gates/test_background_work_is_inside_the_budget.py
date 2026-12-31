# SPDX-License-Identifier: AGPL-3.0-or-later
"""Refuses background work outside the share of the processor it is held to in eco mode.

Work put on a thread either waits (on storage, a tool or another process) or computes in this
process. What waits costs nothing meanwhile. What computes goes through `threads.in_turn`, or in
eco mode every such thread takes a core of its own while it waits for the interpreter.

`asyncio.to_thread(work)` is therefore taken only where `work` can be seen to wait: a call of the
standard library that waits, a function that reaches one, in whichever module it is written, or
one marked `@waits_on_storage`.

A process is started through the tool runner, which puts a background one in the group held to the
share (`kernel.background_group`).
"""

from __future__ import annotations

import ast
import functools
from dataclasses import dataclass, field
from pathlib import Path

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "src" / "sift"

#: The standard library's calls that wait, by name. A name an in-memory object shares counts only
#: on its module (`ON_ITS_MODULE`).
WAITS = frozenset(
    {
        "open", "read_bytes", "read_text", "write_bytes", "write_text",
        "stat", "lstat", "exists", "is_file", "is_dir", "is_symlink", "isdir",
        "isfile", "samefile", "lexists",
        "mkdir", "rmdir", "unlink", "rename", "chmod", "touch", "utime", "access",
        "iterdir", "glob", "rglob", "walk", "listdir", "scandir", "resolve", "realpath",
        "getsize", "makedirs", "link", "symlink", "readlink",
        "copyfile", "copyfileobj", "copy2", "copytree", "move", "rmtree", "disk_usage",
        "mkdtemp", "mkstemp", "TemporaryDirectory", "NamedTemporaryFile", "fsync",
        "Popen", "check_output", "check_call", "communicate", "sleep", "terminate", "kill",
        "getaddrinfo", "gethostbyname", "getpass", "input",
        "execute", "executescript",
    }
)  # fmt: skip
ON_ITS_MODULE = {"copy": "shutil", "replace": "os", "remove": "os", "connect": "sqlite3"}
#: Handles and processes given to a thread directly.
ON_A_HANDLE = frozenset({"write", "read", "close", "wait", "cleanup", "replace"})

MARKER = "waits_on_storage"
#: Where threads are handed out: the one module that may put unnamed work on one.
HANDS_OUT = "sift.kernel.threads"

#: Pools of threads of their own, and what each does there. Everything else uses the shared pool.
OWN_THREADS = {
    "sift.kernel.threads": "the two pools",
    "sift.kernel.media_stills": "waits on the photo decoders",
    "sift.kernel.subprocess": "waits on one tool's pipes",
    "sift.slices.library_roots.walking": "waits on folder listings",
    "sift.slices.semantic.kept_small": "ranks for a search somebody typed, or in its own turn",
}

_CALLERS_READ = "a read or write its callers hand it, by its own contract"
#: Work the source cannot name where it is put on a thread, and what it is.
HANDED_ON = {
    ("sift.kernel.lanes", "question"): _CALLERS_READ,
    ("sift.kernel.lanes", "work"): _CALLERS_READ,
    ("sift.kernel.storage_waits", "work"): _CALLERS_READ,
    ("sift.slices.organize.asking", "remove"): _CALLERS_READ,
    ("sift.slices.swap.leftovers", "is_ours"): _CALLERS_READ,
    ("sift.slices.swap.leftovers", "remove"): _CALLERS_READ,
    ("sift.slices.swap.receiving", "write"): _CALLERS_READ,
    ("sift.slices.swap.receiving", "owner.staged_is_ours"): _CALLERS_READ,
    ("sift.slices.backup.libraries", "recycle"): "moves a library's folder to the Recycle Bin",
    ("sift.slices.backup.service", "QuickCheck(target).run"): "SQLite reading a whole file",
    ("sift.kernel.db_damage", "check.run"): "SQLite reading a whole file",
    ("sift.kernel.db", "self._check.finished"): "waits for that check to let go",
    ("sift.kernel.ml.gather", "self._run"): "asks the model's own process",
    ("sift.slices.performance.measure_models", "load"): "starts a model's own process",
    ("sift.slices.performance.selftest", "read_one"): "reads a file, to time its storage",
    ("sift.slices.auth.service", "fn"): "one password checked for somebody signing in",
    ("sift.slices.settings_hub.service", "setting.refuse"): "a setting somebody is saving",
    ("sift.kernel.diagnostics", "self._clock"): "nothing: timed to see how soon a thread is free",
}

#: Every place that starts a process. A tool started with `Priority.BACKGROUND` goes in the group
#: in `_contain`; a new place starts its child through the tool runner instead of being listed.
STARTS = {
    ("sift.kernel.subprocess", "Popen"): "the tool runner, which contains what it starts",
    ("sift.kernel.subprocess", "create_subprocess_exec"): "the same, for a tool read as it runs",
    ("sift.kernel.long_lived", "Popen"): "the tunnel's client, which a person's visits go through",
    ("sift.kernel.ml.child", "Popen"): "the models, through `started_contained`",
    ("sift.kernel.ml.steps", "Popen"): "the preparation processes, the same way",
    ("sift.kernel.subprocess_confine", "CreateProcess"): "a tool's own start, confined; its proof",
    ("sift.kernel.subprocess_confine", "CreateProcessAsUserW"): "the same call underneath",
    ("sift.kernel.subprocess_confine", "run"): "asks Windows whose account this is, once",
}
_STARTERS = frozenset(name for _, name in STARTS) - {"run"} | {
    "create_subprocess_shell", "Process", "ProcessPoolExecutor", "system", "startfile", "spawnv",
}  # fmt: skip


def _starts(name: str, module: _Module) -> list[tuple[str, str, int]]:
    """Each call that starts a process: its module, the call's name and its line."""
    found = []
    for node in ast.walk(module.tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name | ast.Attribute):
            continue
        called = _last(node.func) or ""
        on = node.func.value if isinstance(node.func, ast.Attribute) else None
        told = module.imports.get(on.id) if isinstance(on, ast.Name) else None
        library = told is not None and told[0] in ("subprocess", "os", "multiprocessing")
        if called in _STARTERS - {"Process", "system"} or (library and called in (
            "run", "call", "check_call", "check_output", "Process", "system",
        )):  # fmt: skip
            found.append((name, called, node.lineno))
    return found


@dataclass
class _Module:
    tree: ast.Module
    #: Each function's calls, by its name.
    functions: dict[str, list[ast.expr]] = field(default_factory=dict)
    #: A name here to the module and function it is, or the module alone.
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)


@dataclass
class _Tree:
    modules: dict[str, _Module] = field(default_factory=dict)
    #: (module, function) known to wait.
    waits: set[tuple[str, str]] = field(default_factory=set)
    #: Every function of a name, for a call on an object whose class the source does not show.
    named: dict[str, set[tuple[str, str]]] = field(default_factory=dict)

    def add(self, name: str, source: str) -> None:
        module = _Module(ast.parse(source))
        for node in ast.walk(module.tree):
            if isinstance(node, ast.FunctionDef) and not _only_declares(node):
                calls = module.functions.setdefault(node.name, [])
                calls.extend(one.func for one in _runs(node) if isinstance(one, ast.Call))
                self.named.setdefault(node.name, set()).add((name, node.name))
                if any(_last(one) == MARKER for one in node.decorator_list):
                    self.waits.add((name, node.name))
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for alias in node.names:
                    here = alias.asname or alias.name
                    module.imports[here] = (node.module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    module.imports[alias.asname or alias.name] = (alias.name, None)
        for node in module.tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                same = _same_as(node.value, module.imports)
                if same is not None:
                    module.imports[node.targets[0].id] = same
        self.modules[name] = module

    def settle(self) -> None:
        """Follow the calls until no further function is found to wait."""
        grown = True
        while grown:
            grown = False
            for name, module in self.modules.items():
                for function, calls in module.functions.items():
                    if (name, function) in self.waits:
                        continue
                    if any(self.waiting(name, one) for one in calls):
                        self.waits.add((name, function))
                        grown = True

    def _reaches(self, module: str, body: ast.AST) -> bool:
        return any(
            self.waiting(module, node.func) for node in _runs(body) if isinstance(node, ast.Call)
        )

    def _function(self, module: str, name: str) -> tuple[str, str] | None:
        """Where a function named in a module is written, through any re-export."""
        for _ in range(5):
            held = self.modules.get(module)
            if held is None:
                return None
            if name in held.functions:
                return module, name
            found = held.imports.get(name)
            if found is None or found[1] is None:
                return None
            module, name = found[0], found[1]
        return None

    def waiting(self, module: str, callee: ast.expr) -> bool:
        """Whether calling this waits, as it can be read from the source."""
        if isinstance(callee, ast.Name):
            found = self._function(module, callee.id)
            if found is not None:
                return found in self.waits
            return callee.id in WAITS
        if not isinstance(callee, ast.Attribute):
            return False
        name = callee.attr
        if isinstance(callee.value, ast.Name):
            told = self.modules[module].imports.get(callee.value.id)
            if told is not None:
                inside = told[0] if told[1] is None else f"{told[0]}.{told[1]}"
                found = self._function(inside, name)
                if found is not None:
                    return found in self.waits
            if name in ON_ITS_MODULE:
                return callee.value.id == ON_ITS_MODULE[name]
            if callee.value.id == "self" and name in self.modules[module].functions:
                return (module, name) in self.waits
        return name in WAITS or self._every_one_waits(module, name)

    def _every_one_waits(self, module: str, name: str) -> bool:
        """Whether each function this could be waits: those of the name in the modules this one
        imports from, else in this one, else anywhere."""
        named = self.named.get(name, set())
        near: set[str] = set()
        for inside, what in self.modules[module].imports.values():
            near |= {inside, f"{inside}.{what}"}
        could = (
            {one for one in named if one[0] in near}
            or {one for one in named if one[0] == module}
            or named
        )
        return bool(could) and could <= self.waits

    def findings(self, name: str) -> list[str]:
        module = self.modules[name]
        found: list[str] = []
        for node in _runs(module.tree, everything=True):
            if not isinstance(node, ast.Call):
                continue
            called = _last(node.func)
            if called in ("ThreadPoolExecutor", "Thread"):
                if called == "ThreadPoolExecutor" and name not in OWN_THREADS:
                    found.append(f"{name}:{node.lineno}: a pool of threads of its own")
                continue
            if called == "to_thread":
                work = node.args[0] if node.args else None
            elif called == "run_in_executor" and _is_none(node.args[0]):
                work = node.args[1]
            else:
                continue
            if name == HANDS_OUT or (name, ast.unparse(work) if work else "") in HANDED_ON:
                continue
            if not self._waits_here(name, work):
                found.append(f"{name}:{node.lineno}: {ast.unparse(node)[:100]}")
        return found

    def _waits_here(self, module: str, work: ast.expr | None) -> bool:
        if isinstance(work, ast.Lambda):
            return self._reaches(module, work.body)
        if isinstance(work, ast.Call) and _last(work.func) == "partial" and work.args:
            return self._waits_here(module, work.args[0])
        if isinstance(work, ast.Attribute) and work.attr in ON_A_HANDLE:
            return True
        return work is not None and self.waiting(module, work)


def _same_as(
    value: ast.expr, imports: dict[str, tuple[str, str | None]]
) -> tuple[str, str | None] | None:
    """What `name = value` names again, where the value is an imported function."""
    if isinstance(value, ast.Name):
        return imports.get(value.id)
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
        told = imports.get(value.value.id)
        if told is not None:
            return (told[0] if told[1] is None else f"{told[0]}.{told[1]}"), value.attr
    return None


def _only_declares(node: ast.FunctionDef) -> bool:
    """A protocol's method: no body of its own."""
    last = node.body[-1]
    return isinstance(last, ast.Expr) and isinstance(last.value, ast.Constant)


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _last(node: ast.expr) -> str | None:
    if isinstance(node, ast.Call):
        return _last(node.func)
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", None)


def _runs(body: ast.AST, *, everything: bool = False) -> list[ast.AST]:
    """What a function runs itself, top to bottom: not the coroutines it only defines."""
    found: list[ast.AST] = [body]
    for child in ast.iter_child_nodes(body):
        if everything or not isinstance(child, ast.AsyncFunctionDef):
            found.extend(_runs(child, everything=everything))
    return found


def _read(**modules: str) -> _Tree:
    tree = _Tree()
    for name, source in modules.items():
        tree.add(name.replace("__", "."), source)
    tree.settle()
    return tree


@functools.cache
def _shipped() -> _Tree:
    tree = _Tree()
    for path in sorted(SOURCE.rglob("*.py")):
        parts = path.relative_to(SOURCE.parent).with_suffix("").parts
        if "tests" in parts or "testing" in parts:
            continue
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        tree.add(name, path.read_text(encoding="utf-8"))
    tree.settle()
    return tree


def test_work_on_a_thread_waits_or_takes_a_turn() -> None:
    tree = _shipped()
    found = [one for name in tree.modules for one in tree.findings(name)]
    assert not found, (
        "computes in this process outside the share eco mode holds: use `threads.in_turn`, or mark "
        "what only waits `@waits_on_storage`:\n" + "\n".join(found)
    )


def test_every_process_is_started_where_the_group_can_take_it() -> None:
    tree = _shipped()
    found = [one for name, module in tree.modules.items() for one in _starts(name, module)]
    strays = [
        f"{name}:{line}: {called}" for name, called, line in found if (name, called) not in STARTS
    ]
    assert not strays, "started outside the background's group:\n" + "\n".join(strays)
    assert {(name, called) for name, called, _ in found} == set(STARTS)


def test_only_the_tunnel_and_the_question_of_devices_run_outside_the_group() -> None:
    """Each contained child says whether it is background work, and two are not: the tunnel, which
    people's connections go through, and the child asked which devices there are, a few seconds of
    work that a person or a held queue waits on."""
    told = {
        (name, ast.unparse(keyword.value))
        for name, module in _shipped().modules.items()
        for node in ast.walk(module.tree)
        if isinstance(node, ast.Call) and _last(node.func) == "started_contained"
        for keyword in node.keywords
        if keyword.arg == "background"
    }
    assert told == {
        ("sift.kernel.long_lived", "False"),
        ("sift.kernel.ml.child", "True"),
        ("sift.kernel.ml.child", "False"),
        ("sift.kernel.ml.steps", "True"),
    }


def test_each_pool_of_its_own_is_still_there() -> None:
    tree = _shipped()
    gone = [
        name
        for name in OWN_THREADS
        if not any(
            isinstance(node, ast.Call) and _last(node.func) == "ThreadPoolExecutor"
            for node in ast.walk(tree.modules[name].tree)
        )
    ]
    assert not gone


def test_each_handed_on_piece_is_still_there() -> None:
    tree = _shipped()
    seen = {
        (name, ast.unparse(one))
        for name in {module for module, _ in HANDED_ON}
        for node in ast.walk(tree.modules[name].tree)
        if isinstance(node, ast.Call) and _last(node.func) == "to_thread"
        for one in node.args[:1]
    }
    assert not set(HANDED_ON) - seen


def test_the_check_sees_a_process_started_elsewhere() -> None:
    tree = _read(
        stray="import subprocess\nimport os\nfrom sift.kernel import subprocess as tools\n"
        "subprocess.run(['a'])\nsubprocess.Popen(['a'])\nos.system('a')\ntools.run(['a'])\n",
    )
    assert [line for _, _, line in _starts("stray", tree.modules["stray"])] == [4, 5, 6]


def test_the_check_sees_what_computes_and_passes_what_waits() -> None:
    """The green above is for the right reason: both halves, through a module's own helper and one
    imported from another."""
    tree = _read(
        reader="from sift.kernel.threads import waits_on_storage\n"
        "def load(path):\n    return path.read_bytes()\n"
        "def tally(rows):\n    return sum(rows)\n"
        "@waits_on_storage\ndef asked(child):\n    return child.answer()\n",
        user="import asyncio\nimport reader\nfrom reader import asked, load\n"
        "def _both(path):\n    return len(load(path))\n"
        "async def fine(path, child):\n"
        "    await asyncio.to_thread(load, path)\n"
        "    await asyncio.to_thread(reader.load, path)\n"
        "    await asyncio.to_thread(_both, path)\n"
        "    await asyncio.to_thread(asked, child)\n"
        "    await asyncio.to_thread(path.unlink)\n"
        "    await asyncio.to_thread(lambda: [load(one) for one in path])\n"
        "async def computes(rows):\n"
        "    await asyncio.to_thread(reader.tally, rows)\n"
        "    await asyncio.to_thread(sum, rows)\n"
        "    await asyncio.to_thread(lambda: sorted(rows))\n"
        "    await asyncio.get_running_loop().run_in_executor(None, sum, rows)\n"
        "    ThreadPoolExecutor(4)\n",
    )
    assert [int(one.split(":")[1]) for one in tree.findings("user")] == [14, 15, 16, 17, 18]
