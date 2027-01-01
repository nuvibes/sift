# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import functools
import re
import textwrap
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

pytestmark = pytest.mark.gate


def _source_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "src" / "sift"
        if candidate.is_dir():
            return candidate
    raise AssertionError("could not find src/sift from the test file")


CALLED_FROM_OUTSIDE: dict[str, str] = {
    "kernel/config.py:Settings.settings_customise_sources": "pydantic-settings",
    "kernel/config.py:_SharedDotEnvSource.get_field_value": "pydantic-settings, of every source",
    "kernel/connections.py:BoundedProtocol.connection_lost": "asyncio, of a protocol",
    "kernel/connections.py:BoundedProtocol.connection_made": "asyncio, of a protocol",
    "kernel/connections.py:BoundedProtocol.data_received": "asyncio, of a protocol",
    "kernel/connections.py:BoundedProtocol.on_headers_complete": "httptools, at the end of them",
    "kernel/log.py:_CappedRotatingFileHandler.doRollover": "logging, when the file is full",
    "kernel/records_registry.py:Subject._missing_": "enum, of a value it has no member for",
    "kernel/storage_waits.py:Heard.seekable": "io, before it wraps a file in a buffer",
    "kernel/storage_waits.py:HeardPath.with_segments": "pathlib, for every path made from one",
    "kernel/tunnels/natpmp.py:_Replies.datagram_received": "asyncio, of a datagram protocol",
    "kernel/tunnels/natpmp.py:_Replies.error_received": "asyncio, of a datagram protocol",
    "slices/faces/matching.py:build_gallery": "scripts/check_face_runtime.py",
    "slices/faces/packs.py:Pack.face_count": "scripts/check_face_runtime.py",
    "slices/library_roots/native_watch.py:SafeWindowsApiEmitter._read_events": "watchdog",
    "slices/library_roots/native_watch.py:SafeWindowsApiEmitter.on_thread_start": "watchdog",
    "slices/library_roots/native_watch.py:SafeWindowsApiEmitter.on_thread_stop": "watchdog",
    "slices/library_roots/watcher.py:_Events.on_any_event": "watchdog",
    "slices/library_roots/watcher.py:_PacedPollingEmitter.queue_events": "watchdog",
}

_COUNTED_AFRESH = "what is kept is held against the same counted afresh"
_WHAT_IS_REGISTERED = "what a registry holds, read where it stands"

A_TESTS_OWN: dict[str, str] = {
    "kernel/access/gone_from_hidden.py:say_never_hidden": (
        "says that nothing held was ever in Hidden: a backup carries the answer, no screen asks"
    ),
    "kernel/access/history_events.py:events_of_entity": "a thing's History as the ledger has it",
    "kernel/access/history_events.py:events_recent": "the whole ledger, newest first",
    "kernel/access/history_held_differences.py:held_differences": _COUNTED_AFRESH,
    "kernel/access/history_press_totals.py:totals_differences": _COUNTED_AFRESH,
    "kernel/access/history_seen_presses.py:seen_differences": _COUNTED_AFRESH,
    "kernel/access/repository/read_waiting.py:WaitingReads.waiting_pile_count": _COUNTED_AFRESH,
    "kernel/access/repository/read_waiting.py:WaitingReads.waiting_pile_position": _COUNTED_AFRESH,
    "kernel/access/repository/read_waiting.py:WaitingReads.waiting_piles": _COUNTED_AFRESH,
    "kernel/access/viewer_orders.py:differences": _COUNTED_AFRESH,
    "kernel/access/viewer_words.py:differences": _COUNTED_AFRESH,
    "kernel/access/visibility.py:differences": _COUNTED_AFRESH,
    "kernel/access/visibility.py:row_differences": _COUNTED_AFRESH,
    "kernel/access/waiting.py:differences": _COUNTED_AFRESH,
    "kernel/content/identity_arrivals.py:Arrivals.add_location": "puts a place in the library",
    "kernel/content/identity_arrivals.py:Arrivals.upsert_asset": "puts a file in the library",
    "kernel/content/identity_places.py:Places.mark_missing": "a file that went from its place",
    "kernel/db.py:Database.after_boot_settled": "waits for what the start left running",
    "kernel/db_boot.py:SchemaAtStart.schema_version": "the version a part's tables are at",
    "kernel/db_readers.py:registered_point_reads": _WHAT_IS_REGISTERED,
    "kernel/db_schema.py:registered_invariants": _WHAT_IS_REGISTERED,
    "kernel/db_two_texts.py:texts_of": "both texts of a statement, for the gate over its plans",
    "kernel/device_load.py:DeviceLoad.tick": "one reading of the device's load, without a loop",
    "kernel/foreground.py:statements_answering": "how many statements hold the background back",
    "kernel/forgetting.py:registered_forgettings": _WHAT_IS_REGISTERED,
    "kernel/jobs/registry.py:registered_follows": _WHAT_IS_REGISTERED,
    "kernel/jobs/switchboard.py:Switchboard.switch_of": "the setting that switches a task off",
    "kernel/jobs/waking.py:Waking.idle_workers": "how many workers wait for a job",
    "kernel/landing.py:registered_landings": _WHAT_IS_REGISTERED,
    "kernel/log.py:root_handed_back": "the root logger, which one module alone may touch",
    "kernel/log.py:root_handlers": "the root logger, which one module alone may touch",
    "kernel/log.py:root_level": "the root logger, which one module alone may touch",
    "kernel/log.py:user_safe_message": "the plain words for an error a guest provokes: no answer asks",
    "kernel/ml/shared.py:unclaimed": "the shared blocks nobody has opened or let go",
    "kernel/public_net.py:ToolProxy.chained_to": "the way out an address of the proxy leads to",
    "kernel/subprocess.py:background_rate": "the share of the processor a tool is held to",
    "kernel/subprocess_priority.py:PriorityHandle.disk_and_memory": "what Windows says it set",
    "kernel/tidy.py:registered_tidyings": _WHAT_IS_REGISTERED,
    "kernel/use_history.py:registered_clearings": _WHAT_IS_REGISTERED,
    "slices/download/router_connections.py:forget_checks": "empties when each site was last asked",
    "slices/semantic/kept.py:Kept.read_through": "waits for the kept vectors to be read",
    "slices/semantic/kept_prints.py:KeptPrints.read_through": "waits for the kept prints to be read",
    "slices/stash_boxes/taken_back.py:left_by_a_refusal": "how many rows a refusal left behind",
}

EXCUSED: Mapping[str, str] = CALLED_FROM_OUTSIDE | A_TESTS_OWN


def service_classes(source: str) -> list[str]:
    return [
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ClassDef) and node.name.endswith("Service")
    ]


def public_methods(source: str, *, only: str | None = None) -> dict[str, int]:
    found: dict[str, int] = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ClassDef) or not node.name.endswith("Service"):
            continue
        if only is not None and node.name != only:
            continue
        for item in node.body:
            if isinstance(item, ast.AsyncFunctionDef | ast.FunctionDef) and item.name[0] != "_":
                found[item.name] = item.lineno
    return found


def methods_of(source: str, name: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef) and node.name == name:
            for item in node.body:
                if isinstance(item, ast.AsyncFunctionDef | ast.FunctionDef) and item.name[0] != "_":
                    found[item.name] = item.lineno
    return found


def parts_of(module: Path, service: str) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    queue = [(module, service)]
    while queue:
        path, name = queue.pop()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        siblings = {
            alias.asname or alias.name: path.parent / f"{node.module.rsplit('.', 1)[1]}.py"
            for node in tree.body
            if isinstance(node, ast.ImportFrom) and node.module
            for alias in node.names
            if node.module.rsplit(".", 1)[0] == f"sift.slices.{path.parent.name}"
        }
        for node in tree.body:
            if not (isinstance(node, ast.ClassDef) and node.name == name):
                continue
            for base in node.bases:
                if isinstance(base, ast.Name) and base.id in siblings:
                    part = (siblings[base.id], base.id)
                    if part not in found and part[0].exists():
                        found.append(part)
                        queue.append(part)
    return found


def held_as(service: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", service).lower()


def seams_declaring(name: str) -> frozenset[str]:
    from sift.kernel import seams as seam_module

    found = set()
    for seam_name in seam_module.__all__:
        interface = getattr(seam_module, seam_name, None)
        if interface is not None and name in getattr(interface, "__protocol_attrs__", frozenset()):
            found.add(seam_name)
    return frozenset(found)


@functools.cache
def interfaces_of(source: str) -> frozenset[str]:
    return frozenset(
        item.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ClassDef)
        and any(isinstance(base, ast.Name) and base.id == "Protocol" for base in node.bases)
        for item in node.body
        if isinstance(item, ast.AsyncFunctionDef | ast.FunctionDef)
    )


def could_hold(service: str, source: str, *, method: str | None = None) -> bool:
    if _names(service, source) or _names(held_as(service), source):
        return True
    if method is None:
        return False
    return any(_names(seam, source) for seam in seams_declaring(method)) or (
        "Protocol" in source and method in interfaces_of(source)
    )


@functools.cache
def _names(word: str, source: str) -> bool:
    return re.search(rf"\b{re.escape(word)}\b", source) is not None


COMPOSITION_ROOT = ("sift", "wiring")


def in_composition_root(path: Path) -> bool:
    return (path.parent.parent.name, path.parent.name) == COMPOSITION_ROOT


def _mentioned(
    name: str,
    *,
    service: str,
    defined_in: Path,
    on_line: int,
    files: dict[Path, list[str]],
    parts: frozenset[Path] = frozenset(),
    texts: dict[Path, str] | None = None,
) -> bool:
    needle = re.compile(rf"\.{re.escape(name)}\b")
    texts = (
        texts if texts is not None else {path: "\n".join(lines) for path, lines in files.items()}
    )
    root = "\n".join(text for path, text in texts.items() if in_composition_root(path))
    root_holds = could_hold(service, root, method=name)
    for path, lines in files.items():
        if in_composition_root(path):
            holds = root_holds
        else:
            holds = could_hold(service, texts[path], method=name)
        if path not in parts and not holds:
            continue
        for number, line in enumerate(lines, start=1):
            if path == defined_in and number == on_line:
                continue
            if needle.search(line):
                return True
    return False


def service_modules(root: Path) -> list[Path]:
    return [
        path
        for path in sorted(root.glob("slices/*/*.py"))
        if service_classes(path.read_text(encoding="utf-8"))
    ]


def _tree_without_tests(root: Path) -> dict[Path, list[str]]:
    return {
        path: path.read_text(encoding="utf-8").splitlines()
        for path in root.rglob("*.py")
        if "tests" not in path.parts
    }


@pytest.mark.regression
def test_every_public_service_method_can_be_reached() -> None:
    root = _source_root()
    files = _tree_without_tests(root)
    texts = {path: "\n".join(lines) for path, lines in files.items()}

    unreachable: list[str] = []
    for module in service_modules(root):
        source = module.read_text(encoding="utf-8")
        for service in service_classes(source):
            split = parts_of(module, service)
            owned = [(module, service, public_methods(source, only=service))]
            owned += [
                (path, part, methods_of(path.read_text(encoding="utf-8"), part))
                for path, part in split
            ]
            parts = frozenset(path for path, _part in split)
            for where, owner, methods in owned:
                for name, line in methods.items():
                    key = f"{where.relative_to(root).as_posix()}:{owner}.{name}"
                    if key in EXCUSED:
                        continue
                    if not _mentioned(
                        name,
                        service=service,
                        defined_in=where,
                        on_line=line,
                        files=files,
                        parts=parts,
                        texts=texts,
                    ):
                        unreachable.append(key)

    assert not unreachable, (
        "\nThese are finished, tested and cannot be reached from anywhere in the application.\n\n"
        "Not a route, not a job, not another service: nothing refers to them at all, so no\n"
        "sequence of actions in the interface can run one. That looks exactly like a working\n"
        "feature from every angle except using it. Either wire it up, or delete it.\n\n  "
        + "\n  ".join(sorted(unreachable))
        + "\n"
    )


_NAMES_A_FUNCTION_IN_TEXT = frozenset({"Step", "attrgetter", "getattr", "methodcaller"})

_LEAVES_IT_TO_ITS_NAME = frozenset(
    {
        "abstractmethod",
        "asynccontextmanager",
        "cache",
        "cached_property",
        "classmethod",
        "contextmanager",
        "lru_cache",
        "overload",
        "override",
        "property",
        "staticmethod",
    }
)


@dataclass(frozen=True, slots=True)
class Function:
    module: str
    owner: str
    name: str
    line: int

    @property
    def key(self) -> str:
        return (
            f"{self.module}:{self.owner}.{self.name}"
            if self.owner
            else f"{self.module}:{self.name}"
        )


Inside = tuple[Function, ...]


@dataclass(slots=True)
class Product:
    functions: list[Function] = field(default_factory=list)
    by_name: dict[tuple[str, str], list[Inside]] = field(default_factory=lambda: defaultdict(list))
    by_attribute: dict[str, list[Inside]] = field(default_factory=lambda: defaultdict(list))
    known_as: dict[str, set[tuple[str, str]]] = field(default_factory=lambda: defaultdict(set))


def _last_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Attribute):
        return target.attr
    return target.id if isinstance(target, ast.Name) else ""


def _is_called_by_its_name(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    dunder = node.name.startswith("__") and node.name.endswith("__")
    return not dunder and all(
        _last_name(one) in _LEAVES_IT_TO_ITS_NAME for one in node.decorator_list
    )


def read_into(product: Product, module: str, source: str) -> None:
    todo: list[tuple[ast.AST, str, Inside]] = [(one, "", ()) for one in ast.parse(source).body]
    while todo:
        node, owner, inside = todo.pop()
        below: Iterable[ast.AST] = ast.iter_child_nodes(node)
        match node:
            case ast.Name(id=name):
                product.by_name[module, name].append(inside)
                continue
            case ast.Constant() | ast.Import():
                continue
            case ast.ImportFrom(names=names):
                for one in names:
                    product.known_as[one.name].add((module, one.asname or one.name))
                continue
            case ast.Assign(targets=[ast.Name(id="__all__")]):
                continue
            case ast.Attribute(attr=attribute):
                product.by_attribute[attribute].append(inside)
            case ast.Call(args=args) if _last_name(node) in _NAMES_A_FUNCTION_IN_TEXT:
                for given in args:
                    if isinstance(given, ast.Constant) and isinstance(given.value, str):
                        product.by_attribute[given.value].append(inside)
            case ast.ClassDef(name=name, body=body):
                todo.extend((one, name, inside) for one in body)
                below = (*node.decorator_list, *node.bases, *node.keywords)
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                made = Function(module, owner, node.name, node.lineno)
                if _is_called_by_its_name(node):
                    product.functions.append(made)
                todo.extend((one, "", inside) for one in node.decorator_list)
                inside = (*inside, made)
                below = (node.args, *([node.returns] if node.returns else []), *node.body)
        todo.extend((one, "", inside) for one in below)


def _has_a_caller(product: Product, function: Function, gone: Collection[Function]) -> bool:
    def counts(uses: Iterable[Inside]) -> bool:
        return any(
            not any(around == function or around in gone for around in inside) for inside in uses
        )

    if counts(product.by_attribute.get(function.name, ())):
        return True
    if counts(product.by_name.get((function.module, function.name), ())):
        return True
    todo, met = [] if function.owner else [function.name], {function.name}
    while todo:
        for module, name in product.known_as.get(todo.pop(), ()):
            if counts(product.by_name.get((module, name), ())):
                return True
            if name not in met:
                met.add(name)
                todo.append(name)
                if counts(product.by_attribute.get(name, ())):
                    return True
    return False


def uncalled(product: Product, excused: Collection[str] = ()) -> set[Function]:
    asked = [one for one in product.functions if one.key not in excused]
    gone: set[Function] = set()
    while more := {
        one for one in asked if one not in gone and not _has_a_caller(product, one, gone)
    }:
        gone |= more
    return gone


@functools.cache
def the_product() -> Product:
    root, product = _source_root(), Product()
    for path in sorted(root.rglob("*.py")):
        if not {"tests", "testing"} & set(path.parts):
            read_into(product, path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
    return product


@pytest.mark.regression
def test_every_function_is_called_by_something_that_is_not_a_test() -> None:
    left = uncalled(the_product(), EXCUSED)

    assert not left, (
        "\nNothing in the application calls these. An import and a name in `__all__` are no call,\n"
        "and neither is a test.\n\n"
        "Delete each with what only it used, or wire it up. One that a library or a script calls\n"
        "goes into CALLED_FROM_OUTSIDE with who calls it, and a test's own window or set-up into\n"
        "A_TESTS_OWN with what it shows.\n\n  "
        + "\n  ".join(sorted(f"{one.key} (line {one.line})" for one in left))
        + "\n"
    )


def test_an_excuse_is_for_a_function_that_still_needs_it() -> None:
    product = the_product()
    left = uncalled(product, EXCUSED)
    held = {one.key: one for one in product.functions}

    gone = sorted(set(EXCUSED) - set(held))
    called = sorted(
        key for key in EXCUSED if key in held and _has_a_caller(product, held[key], left)
    )
    assert not gone, f"no such function any more, so its excuse goes too: {gone}"
    assert not called, f"the application calls these now, so their excuse goes: {called}"
    assert not set(CALLED_FROM_OUTSIDE) & set(A_TESTS_OWN)


def _words_in(files: Iterable[Path]) -> set[str]:
    return {word for path in files for word in re.findall(r"\w+", path.read_text(encoding="utf-8"))}


def _last_part(key: str) -> str:
    return re.split(r"[:.]", key)[-1]


def test_a_script_named_as_the_caller_still_calls() -> None:
    top = _source_root().parents[1]
    scripts = {key: who for key, who in CALLED_FROM_OUTSIDE.items() if who.startswith("scripts/")}
    assert scripts
    for key, script in scripts.items():
        assert _last_part(key) in _words_in([top / script]), f"{script} does not name {key}"


def test_a_tests_own_function_is_used_by_a_test() -> None:
    root = _source_root()
    here = Path(__file__).resolve()
    used = _words_in(
        path
        for path in (*root.rglob("*.py"), *(root.parents[1] / "tests").rglob("*.py"))
        if {"tests", "testing"} & set(path.parts) and path.resolve() != here
    )
    unused = sorted(key for key in A_TESTS_OWN if _last_part(key) not in used)
    assert not unused, f"no test uses these any more, so they go: {unused}"


def _uncalled_in(**modules: str) -> set[str]:
    product = Product()
    for name, source in modules.items():
        read_into(product, f"{name}.py", textwrap.dedent(source))
    return {one.key for one in uncalled(product)}


def test_an_import_and_a_published_name_are_no_call() -> None:
    made = "def count(): ...\n\n__all__ = ['count']\n"
    assert _uncalled_in(store=made, other="from store import count\n") == {"store.py:count"}
    assert _uncalled_in(store=made, other="from store import count\ncount()\n") == set()
    assert _uncalled_in(store=made, other="import store\nstore.count()\n") == set()


def test_a_function_called_by_another_name_is_called() -> None:
    made = "def count(): ...\n"
    hub = "from store import count as how_many\n"
    assert _uncalled_in(store=made, hub=hub) == {"store.py:count"}
    assert _uncalled_in(store=made, hub=hub, other="import hub\nhub.how_many()\n") == set()
    assert (
        _uncalled_in(store=made, hub=hub, other="from hub import how_many\nhow_many()\n") == set()
    )


def test_what_only_an_uncalled_function_or_itself_calls_is_uncalled() -> None:
    made = """
        def first(): return second()
        def second(): return second()
    """
    assert _uncalled_in(store=made) == {"store.py:first", "store.py:second"}


def test_a_method_is_read_in_every_class_and_a_word_of_its_name_is_no_call() -> None:
    made = """
        class Store:
            @property
            def size(self): ...
            async def count(self): ...
    """
    told = "count = 1\nprint(count, 'size', key='count')\n"
    assert _uncalled_in(store=made, other=told) == {"store.py:Store.size", "store.py:Store.count"}
    assert _uncalled_in(store=made, other="held.size\nheld.count()\n") == set()


def test_what_a_framework_registers_or_a_step_names_is_called() -> None:
    made = """
        @router.get("/things")
        async def things(): ...
        def step(): ...
    """
    assert _uncalled_in(api=made) == {"api.py:step"}
    assert _uncalled_in(api=made, other='Step("api", "step")\n') == set()


def test_the_walk_reads_a_service_whatever_its_module_is_called() -> None:
    root = _source_root()
    walked = {path.relative_to(root).as_posix() for path in service_modules(root)}
    assert "slices/insights/path.py" in walked
    assert "slices/auth/service.py" in walked
    assert "slices/insights/router.py" not in walked


def test_the_check_reads_a_service_and_skips_what_is_not_one() -> None:
    source = textwrap.dedent("""
        class FaceService:
            async def import_folder(self, root): ...
            async def _settle(self, asset_id): ...

        class Helper:
            async def tidy(self): ...
    """)
    assert set(public_methods(source)) == {"import_folder"}


def test_the_composition_root_is_read_as_one_module() -> None:
    module = Path("service.py")
    definition = ["class AService:", "    async def release(self): ..."]
    built = Path("src/sift/wiring/built.py")
    call = ["    understanding.faces.release()"]

    reached = {module: definition, built: ["    faces: AService"]}
    reached[Path("src/sift/wiring/reactions.py")] = call
    assert _mentioned("release", service="AService", defined_in=module, on_line=2, files=reached)

    elsewhere = {module: definition, built: ["    faces: AService"]}
    elsewhere[Path("src/sift/slices/tidy/service.py")] = call
    assert not _mentioned(
        "release", service="AService", defined_in=module, on_line=2, files=elsewhere
    )


def test_the_defining_line_is_never_counted_as_a_mention() -> None:
    module = Path("service.py")
    files = {module: ["class AService:", "    async def import_folder(self): ..."]}

    assert not _mentioned(
        "import_folder", service="AService", defined_in=module, on_line=2, files=files
    )

    with_a_caller = {
        module: ["class AService:", "    async def import_folder(self): ..."],
        Path("router.py"): ["service: AService", "    await service.import_folder(root)"],
    }
    assert _mentioned(
        "import_folder", service="AService", defined_in=module, on_line=2, files=with_a_caller
    )


def test_a_module_with_an_interface_of_its_own_could_hold_it() -> None:
    asks = "class Teacher(Protocol):\n    async def teach(self) -> int: ...\n"
    assert could_hold("FaceService", asks, method="teach")
    assert not could_hold("FaceService", asks, method="forget")
    assert not could_hold("FaceService", asks.replace("(Protocol)", ""), method="teach")


def test_a_longer_name_starting_with_this_one_is_not_a_mention() -> None:
    module = Path("service.py")
    files = {
        module: ["class AService:", "    async def resolve_session(self, token): ..."],
        Path("router.py"): ["auth: AService", "    await auth.resolve_session_state(token)"],
    }
    assert not _mentioned(
        "resolve_session", service="AService", defined_in=module, on_line=2, files=files
    )


def test_a_method_of_the_same_name_in_another_slice_is_not_a_mention() -> None:
    module = Path("people/service.py")
    files = {
        module: ["class PeopleService:", "    async def list_usernames(self): ..."],
        Path("auth/router.py"): ["auth: AuthService", "    await auth.list_usernames()"],
    }

    assert not _mentioned(
        "list_usernames", service="PeopleService", defined_in=module, on_line=2, files=files
    )
