# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

_CHECKED_HASH = 0b11


def compile_command(runtime: Path) -> list[str]:
    return [
        str(runtime / "python.exe"),
        "-I",
        "-m",
        "compileall",
        "-q",
        # quirk: compileall keeps timestamp bytecode unless forced, and its workers lose renames on Windows
        "-f",
        "-j",
        "1",
        "--invalidation-mode",
        "checked-hash",
        str(runtime / "Lib"),
    ]


def uncompiled(runtime: Path) -> str | None:
    missing: list[str] = []
    unchecked: list[str] = []
    for source in sorted((runtime / "Lib").rglob("*.py")):
        cache = source.parent / "__pycache__"
        compiled = sorted(cache.glob(f"{source.stem}.cpython-*.pyc")) if cache.is_dir() else []
        if not compiled:
            missing.append(source.relative_to(runtime).as_posix())
            continue
        with compiled[0].open("rb") as head:
            flags = int.from_bytes(head.read(8)[4:8], "little")
        if flags != _CHECKED_HASH:
            unchecked.append(source.relative_to(runtime).as_posix())
    if not (missing or unchecked):
        return None
    named = (missing or unchecked)[:3]
    return (
        f"the packed runtime has {len(missing)} modules without bytecode and {len(unchecked)} "
        f"compiled without a checked hash, starting with {', '.join(named)}. Every start would "
        "compile them first; build_runtime compiles them with compileall."
    )
