#!/usr/bin/env python3

from __future__ import annotations

import argparse
import asyncio
import contextlib
import fnmatch
import hashlib
import http.client
import json
import os
import shutil
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from sift.kernel import when
from sift.kernel.file_holders import started_at, who_holds
from sift.slices.download.sources.tuning import JS_RUNTIME

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "scripts" / "vendor_manifest.json"
VENDOR = ROOT / "vendor"
CACHE = VENDOR / "_cache"

MIRROR = "https://github.com/nuvibes/sift/releases/download/vendor-archives/"

RECIPE_TIMEOUT_S = 3600

RETRY_WAITS_S = (5, 15, 30, 60)
RETRY_WITHIN_S = 180
RETRY_AFTER_MAX_S = 60

STAGED = ".fetching"
ASIDE = ".replaced"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, dest: Path, expected: str) -> None:
    seed = os.environ.get("VENDOR_SEED")
    if not dest.exists() and seed and (Path(seed) / dest.name).is_file():
        print(f"    seeded  {dest.name}")
        copy_whole(Path(seed) / dest.name, dest)
    if dest.exists():
        got = digest(dest)
        if got == expected:
            print(f"    cached and verified  {dest.name}")
            return
        print(f"    cached copy has the WRONG hash, re-downloading  {dest.name}")
        dest.unlink()

    if not url.startswith("https://"):
        raise SystemExit(f"\n  {url}\n  is not an https address. Refusing to fetch it.\n")

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        try:
            _download(url, tmp)
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            _download(MIRROR + dest.name, tmp)
    except urllib.error.HTTPError as exc:
        tmp.unlink(missing_ok=True)
        if exc.code == 404:
            raise SystemExit(
                f"\n{url}\n  is gone (404), the mirror holds no {dest.name},\n"
                f"  and there is no verified copy in {CACHE}.\n\n"
                "  This is the expected end of a pinned autobuild: upstream prunes them.\n"
                "  Do NOT point this script at a rolling 'latest' tag: it ships to users.\n"
                "  Find the current build of the SAME release line, check its configuration,\n"
                "  and update url + sha256 in scripts/vendor_manifest.json in one commit.\n"
            ) from None
        raise

    got = digest(tmp)
    if got != expected:
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            f"\n  SHA-256 MISMATCH for {dest.name}\n"
            f"    expected  {expected}\n    got       {got}\n\n"
            "  Nothing was unpacked. Either the manifest is stale or the file is not what it claims.\n"
        )
    tmp.replace(dest)
    print(f"    verified  {dest.name}  ({dest.stat().st_size // 1048576} MB)")


def _download(url: str, tmp: Path) -> None:
    print(f"    downloading  {url}")
    began = time.monotonic()
    for planned in (*RETRY_WAITS_S, None):
        try:
            _download_once(url, tmp)
            return
        except (OSError, http.client.IncompleteRead) as exc:
            if planned is None or not _temporary(exc):
                raise
            wait = max(planned, _retry_after(exc))
            if time.monotonic() - began + wait > RETRY_WITHIN_S:
                raise
            print(f"    refused for now ({exc}), asking again in {wait} s")
            time.sleep(wait)


def _download_once(url: str, tmp: Path) -> None:
    with urllib.request.urlopen(url, timeout=120) as r, tmp.open("wb") as fh:  # noqa: S310
        shutil.copyfileobj(r, fh, length=1 << 20)
        # quirk: A read by size in Python's http client ends without an error when the connection drops
        owed = getattr(r, "length", None)
        if owed:
            raise http.client.IncompleteRead(b"", owed)


def _temporary(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500 or exc.code == 429
    cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    dropped = (TimeoutError, ConnectionError, ssl.SSLEOFError, http.client.IncompleteRead)
    return isinstance(cause, dropped)


def _retry_after(exc: Exception) -> int:
    said = exc.headers.get("Retry-After", "") if isinstance(exc, urllib.error.HTTPError) else ""
    asked = int(said) if said.isascii() and said.isdigit() else 0
    return asked if asked <= RETRY_AFTER_MAX_S else 0


def _members(archive: Path):
    if archive.suffix.lower() == ".exe":
        return contextlib.nullcontext(), [archive.name], lambda _name: archive.open("rb")
    if archive.name.endswith((".tar.gz", ".tgz")):
        bundle = tarfile.open(archive, "r:gz")  # noqa: SIM115

        def open_tar(name: str):
            member = bundle.getmember(name)
            if not member.isfile():
                raise SystemExit(f"\n  {archive.name} member {name!r} is not a regular file\n")
            handle = bundle.extractfile(member)
            if handle is None:  # pragma: no cover
                raise SystemExit(f"\n  {archive.name} member {name!r} could not be read\n")
            return handle

        return bundle, [m.name for m in bundle.getmembers() if m.isfile()], open_tar

    zipped = zipfile.ZipFile(archive)
    return zipped, zipped.namelist(), zipped.open


def copy_whole(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    staged = dest.with_name(dest.name + STAGED)
    try:
        shutil.copyfile(src, staged)
        swap_in([(staged, dest)])
    finally:
        staged.unlink(missing_ok=True)


def swap_in(staged: list[tuple[Path, Path]]) -> None:
    for done, (written, dest) in enumerate(staged):
        try:
            written.replace(dest)
        except OSError as exc:
            before = ", ".join(_shown(one) for _, one in staged[:done])
            raise SystemExit(
                f"\n  in use, so {_shown(dest)} was not replaced ({exc.strerror})"
                + (f"; already replaced: {before}" if before else "")
                + "\n  Stop every Sift running from this folder, then fetch again.\n"
            ) from None


def _shown(path: Path) -> str:
    return path.relative_to(VENDOR).as_posix() if path.is_relative_to(VENDOR) else path.name


def clear_leftovers() -> None:
    for path in sorted(VENDOR.rglob(f"*{STAGED}")) + sorted(VENDOR.rglob(f"*{ASIDE}")):
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()


def refuse_while_in_use(*, checking_only: bool) -> None:
    # quirk: Windows refuses to open a running program's file for writing
    held: list[Path] = []
    programs = [] if checking_only else sorted(VENDOR.rglob("*"))
    for path in programs:
        if path.suffix.lower() not in (".exe", ".dll", ".pyd") or not path.is_file():
            continue
        try:
            with path.open("r+b"):
                pass
        except OSError:
            held.append(path)
    if held:
        raise SystemExit(
            "\n  in use, so nothing was changed:\n"
            + "".join(f"    {_shown(path)}: {_held_by(path)}\n" for path in held[:5])
            + "  Stop every program running from this folder, then fetch again.\n"
        )


def _held_by(path: Path) -> str:
    found = []
    for one in asyncio.run(who_holds(path)) or ():
        started = started_at(one.pid)
        since = f", started {when.stamp(started, '%Y-%m-%d %H:%M')}" if started else ""
        found.append(f"{one.program} (process {one.pid}{since})")
    return "; ".join(found) or "Windows does not say by what"


def unpack(archive: Path, mapping: dict[str, str]) -> None:
    bundle, names, open_member = _members(archive)
    staged: list[tuple[Path, Path]] = []
    try:
        with bundle:
            for dest_rel, pattern in mapping.items():
                hits = [n for n in names if fnmatch.fnmatch(n, pattern)]
                if not hits:
                    raise SystemExit(f"\n  {archive.name} contains nothing matching {pattern!r}\n")
                many = dest_rel.endswith("/")
                if len(hits) > 1 and not many:
                    raise SystemExit(
                        f"\n  {pattern!r} is ambiguous in {archive.name}: {hits[:5]}\n"
                    )
                for hit in sorted(hits):
                    dest = (
                        VENDOR / dest_rel / PurePosixPath(hit).name if many else VENDOR / dest_rel
                    )
                    staged.append((_write_beside(open_member, hit, dest), dest))
        swap_in(staged)
    finally:
        for written, _ in staged:
            written.unlink(missing_ok=True)
    for _, dest in staged:
        print(f"    -> {_shown(dest)}")


def _write_beside(open_member: Any, member: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    staged = dest.with_name(dest.name + STAGED)
    with open_member(member) as src, staged.open("wb") as fh:
        shutil.copyfileobj(src, fh)
    return staged


def unpack_tree(archive: Path, mapping: dict[str, str]) -> None:
    bundle, names, open_member = _members(archive)
    with bundle:
        for dest_rel, prefix in mapping.items():
            if not dest_rel.endswith("/") or not prefix.endswith("/"):
                raise SystemExit(
                    f"\n  extract_tree entries are folders: {dest_rel!r} <- {prefix!r}\n"
                )
            hits = [n for n in names if n.startswith(prefix) and not n.endswith("/")]
            if not hits:
                raise SystemExit(f"\n  {archive.name} contains no folder {prefix!r}\n")
            laid_out: list[tuple[str, tuple[str, ...]]] = []
            for hit in sorted(hits):
                parts = PurePosixPath(hit[len(prefix) :]).parts
                if not parts or any(p in ("", ".", "..") or ":" in p or "\\" in p for p in parts):
                    raise SystemExit(f"\n  {archive.name} member {hit!r} is not a plain path\n")
                laid_out.append((hit, parts))
            root = VENDOR / dest_rel
            staging = root.with_name(root.name + STAGED)
            try:
                for hit, parts in laid_out:
                    dest = staging.joinpath(*parts)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with open_member(hit) as src, dest.open("wb") as fh:
                        shutil.copyfileobj(src, fh)
                _swap_folder(staging, root)
            finally:
                if staging.exists():
                    shutil.rmtree(staging)
            print(f"    -> {_shown(root)}/  ({len(hits)} files)")


def _swap_folder(staging: Path, root: Path) -> None:
    aside = root.with_name(root.name + ASIDE)
    try:
        if root.exists():
            root.rename(aside)
        staging.rename(root)
    except OSError as exc:
        if aside.exists() and not root.exists():
            aside.rename(root)
        raise SystemExit(
            f"\n  in use, so {_shown(root)} was not replaced ({exc.strerror})\n"
            "  Stop every Sift running from this folder, then fetch again.\n"
        ) from None
    if aside.exists():
        shutil.rmtree(aside)


def check_ytdlp_finds_its_partners(ffmpeg_version: str | None) -> None:
    # quirk: yt-dlp goes on quietly, exit code and all, when it finds no JavaScript engine or ffmpeg beside it
    exe = VENDOR / "bin" / "yt-dlp.exe"
    if sys.platform != "win32" or not exe.exists():
        return
    said = subprocess.run(
        [str(exe), "-v", "--js-runtimes", JS_RUNTIME],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    header = said.stdout + said.stderr
    engine = next(
        (
            line.split("JS runtimes:", 1)[1].strip()
            for line in header.splitlines()
            if "JS runtimes:" in line
        ),
        "",
    )
    if not engine or engine == "none":
        raise SystemExit(
            f"\n  The vendored yt-dlp cannot see the vendored JavaScript engine (it said {engine or 'nothing'!r}).\n"
            "  qjs.exe has to sit beside yt-dlp.exe under exactly that name. Do not ship it like this.\n"
        )
    tools = next((line.strip() for line in header.splitlines() if "exe versions:" in line), "")
    if ffmpeg_version and f"ffmpeg {ffmpeg_version}" not in tools:
        raise SystemExit(
            f"\n  The vendored yt-dlp is not using the vendored ffmpeg {ffmpeg_version}"
            f" (it said {tools or 'nothing'!r}).\n"
            "  It joins picture and sound with whatever it finds, and with none it quietly picks a\n"
            "  lower quality. ffmpeg.exe has to sit beside yt-dlp.exe. Do not ship it like this.\n"
        )
    print(f"    yt-dlp sees  {engine}" + (f"  ({tools.split('] ', 1)[-1]})" if tools else ""))


def check_ffmpeg_configuration(required: list[str]) -> None:
    exe = VENDOR / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if not exe.exists():
        raise SystemExit(f"\n  {exe} is missing.\n")
    out = subprocess.run(
        [str(exe), "-hide_banner", "-version"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    ).stdout
    missing = [flag for flag in required if flag not in out]
    if missing:
        raise SystemExit(
            f"\n  The vendored ffmpeg was NOT built with: {', '.join(missing)}\n"
            "  This build cannot do what Sift needs. Replace it; do not work around it.\n"
        )
    first = out.splitlines()[0] if out else "?"
    print(f"    configuration OK  ({first})")


def library_dlls(names: list[str]) -> list[str]:
    return sorted(PurePosixPath(name).name for name in names if name.lower().endswith(".dll"))


def _listed(entry: dict[str, object], key: str) -> list[str]:
    listed = entry.get(key)
    return [str(one).lower() for one in listed] if isinstance(listed, list) else []


def refused_in(dlls: list[str], wheel: dict[str, object]) -> list[str]:
    # quirk: The packer that puts a DLL into a wheel adds a hash to its name, which changes with every build
    refuses = _listed(wheel, "refuses")
    carries = _listed(wheel, "carries")
    wrong = [dll for dll in dlls if any(dll.lower().startswith(one) for one in refuses)]
    wrong += [
        f"no {one} library"
        for one in carries
        if not any(dll.lower().startswith(f"{one}-") or dll.lower() == f"{one}.dll" for dll in dlls)
    ]
    return wrong


def run_recipe(recipe: Path, env: dict[str, str]) -> None:
    shown = recipe.relative_to(ROOT).as_posix()
    if recipe.suffix.lower() == ".bat":
        if sys.platform != "win32":
            raise SystemExit(f"\n  {shown} builds on Windows only.\n")
        argv = ["cmd.exe", "/d", "/c", str(recipe)]
    else:
        argv = [sys.executable, str(recipe)]
    print(f"    building with {shown}")
    done = subprocess.run(
        argv, cwd=ROOT, env={**os.environ, **env}, timeout=RECIPE_TIMEOUT_S, check=False
    )
    if done.returncode != 0:
        raise SystemExit(f"\n  {shown} failed with exit {done.returncode}, so nothing was built.\n")


def check_wheel(
    wheel: dict[str, object],
    *,
    verify_only: bool,
    build_missing: bool = False,
    by_contents: bool = False,
) -> None:
    path = VENDOR / str(wheel["file"])
    recipe = ROOT / str(wheel["recipe"])
    seed = os.environ.get("VENDOR_SEED")
    seeded = Path(seed) / path.name if seed else None
    if not path.is_file() and seeded and seeded.is_file() and not verify_only:
        if digest(seeded) == wheel["sha256"]:
            print(f"    seeded  {path.name}")
            copy_whole(seeded, path)
        else:
            print(f"    seeded copy has the WRONG hash, not used  {path.name}")
    if not path.is_file() and build_missing and not verify_only:
        run_recipe(recipe, {"OUT": str(path.parent), "SOURCES": str(VENDOR / "bin" / "sources")})
    if not path.is_file():
        raise SystemExit(
            f"\n  {path} is missing.\n"
            f"  Build it with {recipe.relative_to(ROOT)} (it writes vendor/wheels), and if the\n"
            "  digest it prints differs from the manifest's, pin the new one in the same commit.\n"
        )
    got = digest(path)
    if got != wheel["sha256"] and by_contents:
        print(f"    built by this machine's compiler (sha256 {got}): held to what it carries")
    elif got != wheel["sha256"]:
        raise SystemExit(
            f"\n  SHA-256 MISMATCH for {path.name}\n"
            f"    expected  {wheel['sha256']}\n    got       {got}\n\n"
            "  A rebuild on another machine makes a different file. Check what it carries and pin\n"
            "  its digest in scripts/vendor_manifest.json, or restore the pinned file from backup.\n"
        )
    with zipfile.ZipFile(path) as bundle:
        wrong = refused_in(library_dlls(bundle.namelist()), wheel)
    if wrong:
        raise SystemExit(
            f"\n  {path.name} is not the wheel its entry describes: {', '.join(wrong)}\n"
        )
    print(f"    verified  {path.name}")
    if not verify_only:
        dest = VENDOR / "bin" / "sources" / recipe.name
        copy_whole(recipe, dest)
        inputs = wheel.get("recipe_inputs")
        for one in inputs if isinstance(inputs, list) else []:
            copy_whole(ROOT / str(one), dest.parent / Path(str(one)).name)
        print(f"    -> {dest.relative_to(VENDOR).as_posix()}")


def fetch_extras(extras: list[dict[str, str]], *, verify_only: bool) -> None:
    for extra in extras:
        dest = VENDOR / extra["dest"]
        if not verify_only:
            fetch(extra["url"], dest, extra["sha256"])
        elif not dest.exists():
            print(f"    MISSING: {extra['dest']}")
        else:
            good = digest(dest) == extra["sha256"]
            print("    " + ("hash OK" if good else f"HASH MISMATCH ({dest.name})"))


def check_built(
    program: dict[str, object], *, verify_only: bool, build_missing: bool = False
) -> None:
    path = VENDOR / str(program["file"])
    build = f"python {program['recipe']}"
    if not path.is_file() and build_missing and not verify_only:
        run_recipe(ROOT / str(program["recipe"]), {})
    if not path.is_file():
        raise SystemExit(
            f"\n  {path} is missing.\n"
            f"  Build it with: {build}\n"
            f"  It needs git and Go {str(program['go']).removeprefix('go')}, and installs the file only "
            "when its digest is the one scripts/vendor_manifest.json pins.\n"
        )
    got = digest(path)
    if got != program["sha256"]:
        raise SystemExit(
            f"\n  SHA-256 MISMATCH for {path.name}\n"
            f"    expected  {program['sha256']}\n    got       {got}\n\n"
            "  It is not the program this repository builds. Do not ship it: build it again with\n"
            f"  {build}\n"
        )
    print(f"    verified  {path.name}")
    extras = program.get("extra_files", [])
    fetch_extras(extras if isinstance(extras, list) else [], verify_only=verify_only)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--verify-only",
        action="store_true",
        help="check what is already in vendor/ without downloading anything",
    )
    ap.add_argument(
        "--build-missing",
        action="store_true",
        help="build what this repository builds, by its recipe, when vendor/ does not hold it",
    )
    ap.add_argument(
        "--wheel-by-contents",
        action="store_true",
        help=(
            "hold a wheel to the libraries it carries and refuses, not to its digest: for a "
            "machine whose compiler is not the release machine's, such as CI"
        ),
    )
    args = ap.parse_args()
    if args.verify_only and args.build_missing:
        ap.error("--verify-only checks what is here and builds nothing")

    refuse_while_in_use(checking_only=args.verify_only)
    if not args.verify_only:
        clear_leftovers()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for tool in manifest["tools"]:
        _one_tool(tool, verify_only=args.verify_only)

    for program in manifest.get("built", []):
        print(f"\n{program['name']} {program['version']} (built here)")
        check_built(program, verify_only=args.verify_only, build_missing=args.build_missing)

    for library in manifest.get("libraries", []):
        print(f"\n{library['name']} {library['version']} (source)")
        fetch_extras(library.get("extra_files", []), verify_only=args.verify_only)
    for wheel in manifest.get("wheels", []):
        print(f"\n{wheel['package']} {wheel['version']} (wheel)")
        check_wheel(
            wheel,
            verify_only=args.verify_only,
            build_missing=args.build_missing,
            by_contents=args.wheel_by_contents,
        )

    fetch_cpp_runtime(manifest.get("cpp_runtime"), verify_only=args.verify_only)

    if not args.verify_only:
        pinned = {tool["name"]: tool["version"] for tool in manifest["tools"]}
        check_ytdlp_finds_its_partners(pinned.get("ffmpeg"))

    print(f"\nvendor/bin is ready at {VENDOR / 'bin'}")
    return 0


def _one_tool(tool: dict[str, Any], *, verify_only: bool) -> None:
    print(f"\n{tool['name']} {tool['version']}")
    archive = CACHE / tool["archive"]
    if verify_only:
        if not _cached(archive, tool["sha256"]):
            return
    else:
        fetch(tool["url"], archive, tool["sha256"])
        unpack(archive, tool["extract"])
        if "extract_tree" in tool:
            unpack_tree(archive, tool["extract_tree"])
        for extra in tool.get("extra_files", []):
            dest = VENDOR / extra["dest"]
            fetch(extra["url"], dest, extra["sha256"])
    if tool["name"] == "ffmpeg" and not verify_only:
        check_ffmpeg_configuration(tool["must_have_config"])


def _cached(archive: Path, expected: str) -> bool:
    if not archive.exists():
        print(f"    MISSING from the cache: {archive.name}")
        return False
    got = digest(archive)
    print("    " + ("hash OK" if got == expected else f"HASH MISMATCH ({got})"))
    return True


def fetch_cpp_runtime(entry: dict[str, Any] | None, *, verify_only: bool) -> None:
    if entry is None:
        return
    print(f"\n{entry['name']} {entry['version']}")
    if not entry.get("url") or not entry.get("sha256"):
        print("    NOT SET: record its url and sha256 in scripts/vendor_manifest.json")
        return
    archive = CACHE / str(entry["archive"])
    if verify_only:
        _cached(archive, str(entry["sha256"]))
    else:
        fetch(str(entry["url"]), archive, str(entry["sha256"]))


if __name__ == "__main__":
    raise SystemExit(main())
