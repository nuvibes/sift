# SPDX-License-Identifier: AGPL-3.0-or-later
"""The C++ runtime (Microsoft's) a release carries beside its interpreter."""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath
from typing import Any

from release_common import MANIFEST, ROOT, ReleaseFailed, _sha256

#: Where scripts/fetch_vendor.py keeps the archives it has verified.
CACHE = ROOT / "vendor" / "_cache"

#: The Visual C++ runtime carried beside the interpreter, where Windows looks before System32.
CPP_RUNTIME = (
    "concrt140.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
)


#: Carried too where the source has them, at its version: a library may import any of them.
CPP_COMPANIONS = (
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "vcruntime140_threads.dll",
    "vccorlib140.dll",
)


def file_version(path: Path) -> str | None:
    """A Windows file's version from its fixed version block, or None where it has none."""
    data = path.read_bytes()
    at = data.find(b"\xbd\x04\xef\xfe")
    if at < 0 or len(data) < at + 16:
        return None
    high, low = struct.unpack_from("<II", data, at + 8)
    return f"{high >> 16}.{high & 0xFFFF}.{low >> 16}.{low & 0xFFFF}"


def _parts(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def whole_cpp_runtime(folder: Path) -> str | None:
    """The one version all of CPP_RUNTIME, and every companion present, carries in `folder`."""
    versions = {
        file_version(folder / name) if (folder / name).is_file() else None for name in CPP_RUNTIME
    }
    present = {file_version(folder / name) for name in CPP_COMPANIONS if (folder / name).is_file()}
    whole = len(versions) == 1 and None not in versions and present <= versions
    return versions.pop() if whole else None


def _visual_studio_redist() -> Path:
    """The newest installed C++ toolchain's redistributable folder, as its own tools name it."""
    named = os.getenv("VCTOOLSREDISTDIR")
    if named:
        return Path(named)
    installer = Path(os.getenv("PROGRAMFILES(X86)", "C:\\Program Files (x86)"))
    vswhere = installer / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        raise ReleaseFailed(f"there is no {vswhere}, so no C++ runtime to carry.")
    asked = [str(vswhere), "-latest", "-products", "*", "-property", "installationPath"]
    home = Path(subprocess.run(asked, capture_output=True, text=True, check=True).stdout.strip())
    default = home / "VC" / "Auxiliary" / "Build" / "Microsoft.VCRedistVersion.default.txt"
    if not default.is_file():
        raise ReleaseFailed(f"{home} has no C++ build tools, so no C++ runtime to carry.")
    return home / "VC" / "Redist" / "MSVC" / default.read_text(encoding="utf-8").strip()


def cpp_runtime_source(redist: Path | None = None) -> tuple[Path, str]:
    """The newer whole x64 C++ runtime of the toolchain's redistributable and Windows' own: what
    a release carries only while the pin's address and digest are not recorded."""
    candidates = [Path(os.getenv("SYSTEMROOT", "C:\\Windows")) / "System32"]
    try:
        folder = _visual_studio_redist() if redist is None else redist
        candidates += sorted(folder.glob("x64/Microsoft.VC*.CRT"))[-1:]
    except (ReleaseFailed, OSError, subprocess.CalledProcessError):
        pass
    whole = [(whole_cpp_runtime(one), at, one) for at, one in enumerate(candidates)]
    found = [(_parts(version), at, one, version) for version, at, one in whole if version]
    if not found:
        raise ReleaseFailed(
            "no whole x64 C++ runtime is on this machine. Install the C++ build tools."
        )
    _, _, folder, version = max(found)
    return folder, version


def cpp_runtime_entry(manifest: Path = MANIFEST) -> dict[str, Any]:
    """The pinned runtime's entry, its address and digest recorded or not."""
    entry = json.loads(manifest.read_text(encoding="utf-8")).get("cpp_runtime")
    if not isinstance(entry, dict):
        raise ReleaseFailed("scripts/vendor_manifest.json pins no C++ runtime (cpp_runtime).")
    return entry


def cpp_runtime_pin(manifest: Path = MANIFEST) -> dict[str, Any]:
    """The pinned runtime's entry, refused while its address or digest is not recorded."""
    entry = cpp_runtime_entry(manifest)
    if not entry.get("url") or not entry.get("sha256"):
        raise ReleaseFailed(
            f"the C++ runtime pin is not set: scripts/vendor_manifest.json records no url and "
            f"sha256 for Microsoft's runtime {entry.get('version')}. Record both, then run "
            "scripts/fetch_vendor.py."
        )
    return entry


def _members(bundle: zipfile.ZipFile, folder: str) -> dict[str, str]:
    """Each runtime file's member in the one folder of the archive that `folder` matches."""
    wanted = {name.lower(): name for name in CPP_RUNTIME + CPP_COMPANIONS}
    found: dict[str, str] = {}
    parents: set[str] = set()
    for member in bundle.namelist():
        path = PurePosixPath(member)
        if path.name.lower() in wanted and path.parent.match(folder):
            parents.add(str(path.parent))
            found[wanted[path.name.lower()]] = member
    if len(parents) != 1:
        raise ReleaseFailed(
            f"the pinned archive has {len(parents)} folders matching {folder}, not one."
        )
    return found


def _carry_this_machines(into: Path, pinned: str, machine: Callable[[], tuple[Path, str]]) -> str:
    """This machine's runtime, only at the pinned version: the source until the pin is recorded."""
    source, version = machine()
    if version != pinned:
        raise ReleaseFailed(
            f"this machine's C++ runtime is {version} and the pin names {pinned}, with no address "
            "and digest recorded to fetch it by. Record both in scripts/vendor_manifest.json, or "
            f"install {pinned}. Nothing was carried."
        )
    names = [name for name in CPP_RUNTIME + CPP_COMPANIONS if (source / name).is_file()]
    for name in names:
        shutil.copyfile(source / name, into / name)
    print(
        f"  C++ runtime  {version} from THIS MACHINE ({source}), {len(names)} files carried: "
        "the pin's address and digest are not recorded"
    )
    return version


def carry_the_cpp_runtime(
    into: Path,
    manifest: Path = MANIFEST,
    cache: Path = CACHE,
    machine: Callable[[], tuple[Path, str]] = cpp_runtime_source,
) -> str:
    """The pinned C++ runtime, from its verified archive, beside the interpreter. While the pin's
    address and digest are not recorded, this machine's own, and only at the pinned version."""
    entry = cpp_runtime_entry(manifest)
    if not entry.get("url") and not entry.get("sha256"):
        return _carry_this_machines(into, str(entry.get("version")), machine)
    pin = cpp_runtime_pin(manifest)
    archive = cache / str(pin["archive"])
    if not archive.is_file():
        raise ReleaseFailed(
            f"the pinned C++ runtime {archive.name} is not in {cache}. Run scripts/fetch_vendor.py."
        )
    if (got := _sha256(archive)) != pin["sha256"]:
        raise ReleaseFailed(
            f"{archive.name} is not the pinned C++ runtime: its SHA-256 is {got}, the pin's is "
            f"{pin['sha256']}. Nothing was carried."
        )
    staging = into.with_name(into.name + ".cpp-runtime")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        staging.mkdir(parents=True)
        with zipfile.ZipFile(archive) as bundle:
            for name, member in _members(bundle, str(pin["folder"])).items():
                (staging / name).write_bytes(bundle.read(member))
        if (version := whole_cpp_runtime(staging)) != pin["version"]:
            raise ReleaseFailed(
                f"{archive.name} holds C++ runtime {version or 'of more than one release'}, "
                f"not the pinned {pin['version']}. Nothing was carried."
            )
        names = sorted(one.name for one in staging.iterdir())
        for name in names:
            shutil.copyfile(staging / name, into / name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"  C++ runtime  {version} from {archive.name}, {len(names)} files carried")
    return str(version)


def linker_version(path: Path) -> tuple[int, int] | None:
    """The toolset a Windows binary was linked with, from its PE optional header; None if not one."""
    with path.open("rb") as handle:
        head = handle.read(0x40)
        if len(head) < 0x40 or head[:2] != b"MZ":
            return None
        handle.seek(struct.unpack_from("<I", head, 0x3C)[0])
        pe = handle.read(28)
    return (pe[26], pe[27]) if len(pe) == 28 and pe[:4] == b"PE\0\0" else None


def newest_linked(folder: Path) -> tuple[tuple[int, int], Path] | None:
    """The newest toolset any bundled binary was linked with; an older linker cannot raise it."""
    return newest_of(folder.rglob("*"))


def newest_of(paths: Iterable[Path]) -> tuple[tuple[int, int], Path] | None:
    """The newest toolset any of these binaries was linked with."""
    linked = [(linker_version(one), one) for one in paths if one.suffix.lower() in (".pyd", ".dll")]
    found = [(version, one) for version, one in linked if version is not None]
    return max(found) if found else None


def linked_newer_than(paths: Iterable[Path], runtime: str) -> tuple[tuple[int, int], Path] | None:
    """The newest toolset any of these binaries was linked with, where it is newer than `runtime`."""
    newest = newest_of(paths)
    return newest if newest is not None and _parts(runtime)[:2] < newest[0] else None
