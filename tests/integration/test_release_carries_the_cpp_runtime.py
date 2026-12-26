# SPDX-License-Identifier: AGPL-3.0-or-later
"""The C++ runtime the release carries beside its interpreter, and the check that refuses less."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import struct
import sys
import zipfile
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.integration

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release.py"

OLD = (14, 44, 35211, 0)
NEW = (14, 51, 36247, 0)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sift_release_cpp_runtime", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release = _load()


def _dll(
    path: Path,
    version: tuple[int, int, int, int] | None,
    linked: tuple[int, int] | None = None,
) -> Path:
    """A file shaped like a DLL as far as its PE header and version block go."""
    body = b"MZ" + bytes(58) + struct.pack("<I", 0x40 if linked else 0)
    if linked is not None:
        body += b"PE\0\0" + bytes(20) + b"\x0b\x02" + bytes(linked)
    if version is not None:
        a, b, c, d = version
        body += b"\xbd\x04\xef\xfe" + struct.pack("<III", 0x10000, (a << 16) | b, (c << 16) | d)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def _runtime(folder: Path, version: tuple[int, int, int, int] = OLD) -> Path:
    for name in release.CPP_RUNTIME:
        _dll(folder / name, version)
    return folder


def test_a_file_version_is_read_from_its_version_block(tmp_path: Path) -> None:
    assert release.file_version(_dll(tmp_path / "a.dll", (14, 44, 35211, 7))) == "14.44.35211.7"
    assert release.file_version(_dll(tmp_path / "b.dll", None)) is None
    (tmp_path / "c.dll").write_bytes(b"MZ\xbd\x04\xef\xfe")
    assert release.file_version(tmp_path / "c.dll") is None


def test_a_linker_version_is_read_from_the_pe_header(tmp_path: Path) -> None:
    assert release.linker_version(_dll(tmp_path / "a.pyd", None, (14, 51))) == (14, 51)
    assert release.linker_version(_dll(tmp_path / "b.dll", None)) is None
    (tmp_path / "c.dll").write_bytes(b"not a binary")
    assert release.linker_version(tmp_path / "c.dll") is None
    (tmp_path / "d.dll").write_bytes(b"MZ" + bytes(58) + struct.pack("<I", 0x400))
    assert release.linker_version(tmp_path / "d.dll") is None


def test_the_newest_toolset_is_read_from_every_bundled_binary(tmp_path: Path) -> None:
    assert release.newest_linked(tmp_path) is None
    _dll(tmp_path / "python313.dll", None, (14, 44))
    _dll(tmp_path / "Lib" / "site-packages" / "sp" / "_sp.PYD", None, (14, 51))
    _dll(tmp_path / "Lib" / "site-packages" / "openblas.dll", None, (2, 36))
    _dll(tmp_path / "Lib" / "site-packages" / "notes.txt", None, (15, 0))

    assert release.newest_linked(tmp_path) == (
        (14, 51),
        tmp_path / "Lib" / "site-packages" / "sp" / "_sp.PYD",
    )


def test_a_whole_runtime_of_one_release_passes_and_says_its_version(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert release.prove_the_runtime_carries_the_cpp_runtime(_runtime(tmp_path)) == "14.44.35211.0"
    assert "C++ runtime  14.44.35211.0" in capsys.readouterr().out


def test_the_runtime_folder_is_the_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(release, "RUNTIME", _runtime(tmp_path))
    assert release.prove_the_runtime_carries_the_cpp_runtime() == "14.44.35211.0"


def test_a_runtime_missing_msvcp140_is_refused_by_name(tmp_path: Path) -> None:
    (_runtime(tmp_path) / "msvcp140.dll").unlink()
    with pytest.raises(release.ReleaseFailed, match=r"no msvcp140\.dll beside"):
        release.prove_the_runtime_carries_the_cpp_runtime(tmp_path)


def test_a_mix_of_releases_is_refused(tmp_path: Path) -> None:
    _dll(_runtime(tmp_path) / "vcruntime140.dll", (14, 24, 28127, 4))
    with pytest.raises(release.ReleaseFailed, match=re.escape("vcruntime140.dll 14.24.28127.4")):
        release.prove_the_runtime_carries_the_cpp_runtime(tmp_path)


def test_a_runtime_with_no_versions_is_refused(tmp_path: Path) -> None:
    for name in release.CPP_RUNTIME:
        _dll(tmp_path / name, None)
    with pytest.raises(release.ReleaseFailed, match="not one release"):
        release.prove_the_runtime_carries_the_cpp_runtime(tmp_path)


def test_a_runtime_older_than_a_bundled_toolset_is_refused_and_a_new_enough_one_passes(
    tmp_path: Path,
) -> None:
    library = tmp_path / "Lib" / "site-packages" / "sentencepiece" / "_sentencepiece.pyd"
    _dll(library, None, (14, 51))
    _runtime(tmp_path, OLD)
    refusal = "carries C++ runtime 14.44.35211.0, older than Lib"
    with pytest.raises(release.ReleaseFailed, match=re.escape(refusal)) as refused:
        release.prove_the_runtime_carries_the_cpp_runtime(tmp_path)
    assert "_sentencepiece.pyd was linked with (14.51)" in str(refused.value)

    _runtime(tmp_path, NEW)
    assert release.prove_the_runtime_carries_the_cpp_runtime(tmp_path) == "14.51.36247.0"


def test_absent_companions_do_not_make_a_runtime_less_than_whole(tmp_path: Path) -> None:
    assert release.whole_cpp_runtime(_runtime(tmp_path, NEW)) == "14.51.36247.0"


def test_a_carried_companion_of_another_release_is_refused(tmp_path: Path) -> None:
    _dll(_runtime(tmp_path, NEW) / "msvcp140_codecvt_ids.dll", OLD)
    with pytest.raises(
        release.ReleaseFailed, match=re.escape("msvcp140_codecvt_ids.dll 14.44.35211.0")
    ):
        release.prove_the_runtime_carries_the_cpp_runtime(tmp_path)


#: Where the runtime sits in Microsoft's package, and a second x64 folder of it that is not carried.
CRT = "Contents/VC/Redist/MSVC/14.51.36231/x64/Microsoft.VC145.CRT"
ONECORE = "Contents/VC/Redist/MSVC/14.51.36231/onecore/x64/Microsoft.VC145.CRT"


def _pinned(
    tmp_path: Path,
    built: tuple[int, int, int, int] = NEW,
    pin: str = "14.51.36247.0",
    digest: str | None = None,
    url: str | None = "https://example.invalid/vc-crt.zip",
) -> tuple[Path, Path]:
    """A manifest pinning a runtime package, and a cache holding that package."""
    files = tmp_path / "files"
    for name in (*release.CPP_RUNTIME, "vccorlib140.dll"):
        _dll(files / name, built)
    cache = tmp_path / "cache"
    cache.mkdir()
    archive = cache / "vc-crt.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for one in files.iterdir():
            bundle.write(one, f"{CRT}/{one.name}")
            bundle.writestr(f"{ONECORE}/{one.name}", b"not this one")
    entry = {
        "name": "Visual C++ runtime",
        "version": pin,
        "url": url,
        "sha256": digest or hashlib.sha256(archive.read_bytes()).hexdigest(),
        "archive": archive.name,
        "folder": "MSVC/*/x64/Microsoft.VC*.CRT",
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"tools": [], "cpp_runtime": entry}), encoding="utf-8")
    return manifest, cache


def test_the_pinned_runtime_is_carried_over_the_interpreters_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest, cache = _pinned(tmp_path)
    runtime = tmp_path / "runtime"
    _dll(runtime / "vcruntime140.dll", (14, 40, 33810, 0))

    assert release.carry_the_cpp_runtime(runtime, manifest, cache) == "14.51.36247.0"

    carried = [*release.CPP_RUNTIME, "vccorlib140.dll"]
    assert sorted(one.name for one in runtime.iterdir()) == sorted(carried)
    assert "14.51.36247.0 from vc-crt.zip, 7 files carried" in capsys.readouterr().out
    assert release.prove_the_runtime_carries_the_cpp_runtime(runtime) == "14.51.36247.0"


def test_the_pinned_runtime_is_carried_whatever_this_machine_has_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _runtime(tmp_path / "Windows" / "System32", NEW)
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path / "Windows"))
    manifest, cache = _pinned(tmp_path, built=OLD, pin="14.44.35211.0")
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    assert release.carry_the_cpp_runtime(runtime, manifest, cache) == "14.44.35211.0"
    assert release.whole_cpp_runtime(runtime) == "14.44.35211.0"


def test_an_archive_that_is_not_the_pinned_one_is_refused_and_nothing_is_carried(
    tmp_path: Path,
) -> None:
    manifest, cache = _pinned(tmp_path, digest="0" * 64)
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    with pytest.raises(release.ReleaseFailed, match="is not the pinned C\\+\\+ runtime"):
        release.carry_the_cpp_runtime(runtime, manifest, cache)
    assert list(runtime.iterdir()) == []
    assert sorted(one.name for one in tmp_path.iterdir()) == [
        "cache",
        "files",
        "manifest.json",
        "runtime",
    ]


@pytest.mark.parametrize(
    ("url", "digest"),
    [(None, "a" * 64), ("https://example.invalid/x", None), (None, None)],
    ids=["no address", "no digest", "neither"],
)
def test_a_pin_that_is_not_whole_is_refused_in_so_many_words(
    tmp_path: Path, url: str | None, digest: str | None
) -> None:
    manifest, cache = _pinned(tmp_path, url=url)
    entry = json.loads(manifest.read_text(encoding="utf-8"))
    entry["cpp_runtime"]["sha256"] = digest
    manifest.write_text(json.dumps(entry), encoding="utf-8")

    with pytest.raises(release.ReleaseFailed, match="the C\\+\\+ runtime pin is not set"):
        release.carry_the_cpp_runtime(tmp_path / "runtime", manifest, cache)


def test_the_shipped_pin_names_microsofts_own_package_and_its_digest() -> None:
    entry = json.loads(release.MANIFEST.read_text(encoding="utf-8"))["cpp_runtime"]
    assert entry["version"] == "14.52.37029.0"
    assert re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
    assert entry["url"].startswith("https://download.visualstudio.microsoft.com/")
    assert f"/{entry['sha256']}/" in entry["url"]
    assert entry["version"] in entry["archive"]


def test_a_missing_archive_or_pin_is_refused(tmp_path: Path) -> None:
    manifest, cache = _pinned(tmp_path)
    (cache / "vc-crt.zip").unlink()
    with pytest.raises(release.ReleaseFailed, match=re.escape("Run scripts/fetch_vendor.py")):
        release.carry_the_cpp_runtime(tmp_path / "runtime", manifest, cache)

    manifest.write_text(json.dumps({"tools": []}), encoding="utf-8")
    with pytest.raises(release.ReleaseFailed, match="pins no C\\+\\+ runtime"):
        release.carry_the_cpp_runtime(tmp_path / "runtime", manifest, cache)


def test_an_archive_of_another_version_than_its_pin_is_refused(tmp_path: Path) -> None:
    manifest, cache = _pinned(tmp_path, built=OLD)
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    with pytest.raises(
        release.ReleaseFailed, match=re.escape("holds C++ runtime 14.44.35211.0, not")
    ):
        release.carry_the_cpp_runtime(runtime, manifest, cache)
    assert list(runtime.iterdir()) == []


def _repacked(manifest: Path, cache: Path, keep: Callable[[str], bool], *extra: str) -> None:
    """The package again with only the members `keep` wants, and `extra` ones, pinned as it now is."""
    archive = cache / "vc-crt.zip"
    with zipfile.ZipFile(archive) as bundle:
        held = {name: bundle.read(name) for name in bundle.namelist() if keep(name)}
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, body in held.items():
            bundle.writestr(name, body)
        for name in extra:
            bundle.writestr(name, b"elsewhere")
    entry = json.loads(manifest.read_text(encoding="utf-8"))
    entry["cpp_runtime"]["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(entry), encoding="utf-8")


@pytest.mark.parametrize("odd", ["msvcp140.dll", "vccorlib140.dll"], ids=["one of it", "beside it"])
def test_a_pinned_package_holding_a_file_of_another_release_is_refused(
    tmp_path: Path, odd: str
) -> None:
    """Each file is where it belongs and the digest is the pin's, so the mix is what refuses it:
    carried, a release would load two runtimes that were never built to run together."""
    manifest, cache = _pinned(tmp_path)
    _repacked(manifest, cache, lambda name: name != f"{CRT}/{odd}")
    with zipfile.ZipFile(cache / "vc-crt.zip", "a") as bundle:
        bundle.write(_dll(tmp_path / "older" / odd, OLD), f"{CRT}/{odd}")
    _repacked(manifest, cache, lambda _name: True)
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    with pytest.raises(release.ReleaseFailed, match="holds C\\+\\+ runtime of more than one"):
        release.carry_the_cpp_runtime(runtime, manifest, cache)
    assert list(runtime.iterdir()) == []


def test_an_archive_missing_a_runtime_file_is_refused_by_name(tmp_path: Path) -> None:
    manifest, cache = _pinned(tmp_path)
    _repacked(manifest, cache, lambda name: name != f"{CRT}/msvcp140_1.dll")
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    with pytest.raises(release.ReleaseFailed, match=rf"has no msvcp140_1\.dll in {CRT}"):
        release.carry_the_cpp_runtime(runtime, manifest, cache)
    assert list(runtime.iterdir()) == []


@pytest.mark.parametrize(
    "member",
    [f"../../{CRT}/evil.dll", f"/{CRT}/evil.dll", "C:/evil.dll"],
    ids=["climbs out", "absolute", "a drive"],
)
def test_an_archive_with_a_path_that_leaves_it_is_refused(tmp_path: Path, member: str) -> None:
    manifest, cache = _pinned(tmp_path)
    _repacked(manifest, cache, lambda _name: True, member)
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    with pytest.raises(release.ReleaseFailed, match="is not a plain path"):
        release.carry_the_cpp_runtime(runtime, manifest, cache)
    assert list(runtime.iterdir()) == []


def test_an_archive_with_the_runtime_in_two_folders_is_refused(tmp_path: Path) -> None:
    manifest, cache = _pinned(tmp_path)
    entry = json.loads(manifest.read_text(encoding="utf-8"))
    entry["cpp_runtime"]["folder"] = "x64/Microsoft.VC*.CRT"
    manifest.write_text(json.dumps(entry), encoding="utf-8")

    with pytest.raises(release.ReleaseFailed, match="2 folders matching"):
        release.carry_the_cpp_runtime(tmp_path / "runtime", manifest, cache)


def _toolset_check() -> ModuleType:
    path = _SCRIPT.with_name("check_wheel_toolset.py")
    spec = importlib.util.spec_from_file_location("sift_check_wheel_toolset", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _installed(tmp_path: Path, name: str, linked: tuple[int, int]) -> object:
    """One installed distribution carrying one binary linked with `linked`."""
    site = tmp_path / "site"
    info = site / f"{name}-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Name: {name}\nVersion: 1.0\n", encoding="utf-8")
    _dll(site / name / "_native.pyd", None, linked)
    (info / "RECORD").write_text(f"{name}/_native.pyd,,\n", encoding="utf-8")
    return metadata.PathDistribution(info)


@pytest.mark.parametrize(
    ("linked", "code"), [((14, 52), 1), ((14, 51), 0)], ids=["newer", "the same"]
)
def test_a_run_time_package_newer_than_the_pinned_runtime_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], linked: tuple[int, int], code: int
) -> None:
    check = _toolset_check()
    shipped = _installed(tmp_path / "a", "blake3", linked)
    tool = _installed(tmp_path / "b", "hypothesis", (14, 60))
    manifest, _cache = _pinned(tmp_path)

    assert check.main(lambda: "blake3==1.0 \\\n", [shipped, tool], manifest) == code
    said = capsys.readouterr().out
    assert ("_native.pyd was linked with toolset 14.52, newer than" in said) == (code == 1)
    assert "hypothesis" not in said


def test_an_unreadable_run_time_set_is_never_a_pass(capsys: pytest.CaptureFixture[str]) -> None:
    check = _toolset_check()

    def broken() -> str:
        raise OSError("uv is not installed")

    assert check.main(broken, []) == 2
    assert check.main(lambda: "", []) == 2
