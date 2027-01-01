# SPDX-License-Identifier: AGPL-3.0-or-later
"""The names Sift's own code read while a block ran: what a stand-in has to be one of to matter to it."""

from __future__ import annotations

import dis
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import CodeType, ModuleType

_GLOBAL = frozenset({"LOAD_GLOBAL", "LOAD_NAME"})
_OF_ANOTHER = frozenset({"LOAD_ATTR", "LOAD_SUPER_ATTR", "IMPORT_FROM"})
_SIFT = "sift."


def owner(target: object) -> str:
    """The module a module, a class or an object is of."""
    if isinstance(target, ModuleType):
        return target.__name__
    return target.__module__ if isinstance(target, type) else type(target).__module__


@dataclass
class NamesRead:
    """Every name in the code that ran, read on the way it took or not."""

    #: A module's own, by the module that read it.
    _own: set[tuple[str, str]] = field(default_factory=set)
    #: Read off a module, a class or an object, whichever it was.
    _of_another: set[str] = field(default_factory=set)
    #: The modules whose code ran, and those of everything it named.
    _reached: set[str] = field(default_factory=set)

    def read(self, target: object, name: str) -> bool:
        """Whether that code could have read `name` off `target`."""
        where = owner(target)
        if isinstance(target, ModuleType) and (where, name) in self._own:
            return True
        return name in self._of_another and (
            where in self._reached or where.rpartition(".")[2] in self._of_another
        )

    def read_from(self, held: object) -> bool:
        """Whether that code could have read this, a dictionary say, by a module's name for it."""
        names = [
            (module, name)
            for where, module in list(sys.modules.items())
            if where.startswith(_SIFT)
            for name, value in list(vars(module).items())
            if value is held
        ]
        return not names or any(self.read(module, name) for module, name in names)

    def _add(self, code: CodeType, module: str) -> None:
        self._reached.add(module)
        for one in dis.get_instructions(code):
            if one.opname in _GLOBAL:
                self._own.add((module, one.argval))
                value = getattr(sys.modules.get(module), one.argval, None)
                self._reached.add(owner(value))
            elif one.opname in _OF_ANOTHER:
                self._of_another.add(one.argval)
            elif one.opname == "IMPORT_NAME":
                self._reached.add(one.argval)


@contextmanager
def names_read() -> Iterator[NamesRead]:
    """Filled once the block ends, from every function that began in it, on any thread."""
    watching = sys.monitoring
    tool = next(number for number in (4, 3, 5, 2) if watching.get_tool(number) is None)
    ran: dict[CodeType, str] = {}

    def began(code: CodeType, _offset: int) -> None:
        module = sys._getframe(1).f_globals.get("__name__", "")
        # A module's own body reads the names it defines, and it ran because nothing had asked yet.
        if module.startswith(_SIFT) and code.co_name != "<module>":
            ran[code] = module

    watching.use_tool_id(tool, "sift.testing.names_read")
    watching.register_callback(tool, watching.events.PY_START, began)
    watching.set_events(tool, watching.events.PY_START)
    found = NamesRead()
    try:
        yield found
    finally:
        watching.set_events(tool, 0)
        watching.register_callback(tool, watching.events.PY_START, None)
        watching.free_tool_id(tool)
    for code, module in ran.items():
        found._add(code, module)
