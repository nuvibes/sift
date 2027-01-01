# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import socket
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.subprocess import SubprocessError
from sift.kernel.subprocess import run as run_tool
from sift.kernel.threads import waits_on_storage

_WINDOWS = sys.platform == "win32"

log = get_logger(__name__)

MAX_WORKERS = 8

_FFMPEG_TIMEOUT_SECONDS = 10.0

_NVIDIA = "nvidia"
_RENDER = "render"
_TRANSCODE_ENCODERS: dict[str, str] = {
    "h264_nvenc": _NVIDIA,
    "hevc_nvenc": _NVIDIA,
    "av1_nvenc": _NVIDIA,
    "h264_vaapi": _RENDER,
    "hevc_vaapi": _RENDER,
    "av1_vaapi": _RENDER,
    "h264_qsv": _RENDER,
    "hevc_qsv": _RENDER,
    "av1_qsv": _RENDER,
}


def worker_concurrency(settings: Settings) -> int:
    if settings.worker_concurrency is not None:
        return settings.worker_concurrency

    cores = os.cpu_count() or 1
    return max(1, min(MAX_WORKERS, cores - 1))


@dataclass(frozen=True)
class HardwareReport:
    cpu_count: int
    total_ram_bytes: int | None
    worker_concurrency: int
    cuda: bool
    rocm: bool
    transcode_encoders: tuple[str, ...]
    warnings: tuple[str, ...]

    cpu_model: str | None = None

    @property
    def profile(self) -> str:
        parts = (
            str(self.cpu_count),
            str(self.worker_concurrency),
            "cuda" if self.cuda else "",
            "rocm" if self.rocm else "",
            ",".join(sorted(self.transcode_encoders)),
            *(() if self.dml_device is None else (f"dml{self.dml_device}",)),
        )
        return sha256("|".join(parts).encode()).hexdigest()[:12]

    @property
    def profile_label(self) -> str:
        cores = f"{self.cpu_count} threads"
        gpu = self.gpu_cards[0].name if self.gpu_cards and self.gpu_cards[0].name else None
        return " - ".join(part for part in (self.cpu_model, cores, gpu) if part)

    gpu_cards: tuple[Card, ...] = ()
    gpu_driver: str | None = None
    installed_ram_bytes: int | None = None
    answers_kept: bool = False
    dml_device: int | None = None
    dml_card: str | None = None

    @property
    def _working_card(self) -> Card | None:
        return next((one for one in self.gpu_cards if one.can_compute), None)

    @property
    def gpu_name(self) -> str | None:
        card = self._working_card
        if card is None:
            return self.dml_card
        return card.name

    @property
    def gpu_vram_bytes(self) -> int | None:
        card = self._working_card
        return card.vram_bytes if card else None

    @property
    def gpu_transcode(self) -> bool:
        return bool(self.transcode_encoders)

    def as_dict(self) -> dict[str, Any]:
        return {
            "cpu_count": self.cpu_count,
            "total_ram_bytes": self.total_ram_bytes,
            "worker_concurrency": self.worker_concurrency,
            "gpu": {"cuda": self.cuda, "rocm": self.rocm},
            "transcode_encoders": list(self.transcode_encoders),
            "warnings": list(self.warnings),
        }


def parse_encoders(text: str) -> frozenset[str]:
    names: set[str] = set()
    in_table = False
    for line in text.splitlines():
        stripped = line.strip()
        if not in_table:
            if stripped and set(stripped) == {"-"}:
                in_table = True
            continue
        parts = line.split()
        if len(parts) >= 2 and _is_flag_column(parts[0]):
            names.add(parts[1])
    return frozenset(names)


def _is_flag_column(token: str) -> bool:
    return len(token) == 6 and token[0] in "VAS" and set(token[1:]) <= set(".FSXBDL")


def _total_ram_bytes() -> int | None:
    if _WINDOWS:
        return _windows_total_memory()
    try:
        page = os.sysconf("SC_PAGE_SIZE")  # type: ignore[attr-defined, unused-ignore]
        pages = os.sysconf("SC_PHYS_PAGES")  # type: ignore[attr-defined, unused-ignore]
        return int(page) * int(pages)
    except (AttributeError, ValueError, OSError):
        return None


def _windows_total_memory() -> int | None:
    import ctypes
    from ctypes import wintypes

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = (
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        )

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(MemoryStatusEx)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return int(status.ullTotalPhys)
    except (OSError, AttributeError, ValueError):
        return None


def _installed_ram_bytes() -> int | None:
    if not _WINDOWS:
        return None
    import ctypes

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        kilobytes = ctypes.c_ulonglong(0)
        if not kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kilobytes)):
            return None
        total = int(kilobytes.value) * 1024
        return total if total > 0 else None
    except (OSError, AttributeError, ValueError):
        return None


def _nvidia_present() -> bool:
    if _WINDOWS:
        return _windows_nvidia_present()
    return any(os.path.exists(node) for node in ("/dev/nvidia0", "/dev/nvidiactl"))


def _windows_nvidia_present() -> bool:
    import ctypes

    try:
        nvml = ctypes.CDLL("nvml.dll")
    except OSError:
        return False
    if nvml.nvmlInit_v2() != 0:
        return False
    try:
        count = ctypes.c_uint(0)
        if nvml.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0:
            return False
        return count.value > 0
    finally:
        nvml.nvmlShutdown()


_CPU_INFO = Path("/proc/cpuinfo")
_CPU_MODEL_FIELDS = ("model name", "Model", "Hardware", "cpu model")

# quirk: Python's platform.processor() gives only family and stepping on Windows
_CPU_REGISTRY_KEY = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
_CPU_REGISTRY_VALUE = "ProcessorNameString"


def _windows_cpu_model() -> str | None:  # pragma: no cover
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _CPU_REGISTRY_KEY) as key:
            value, kind = winreg.QueryValueEx(key, _CPU_REGISTRY_VALUE)
    except OSError:
        return None
    if kind != winreg.REG_SZ or not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _cpu_model() -> str | None:
    if _WINDOWS:
        return _windows_cpu_model()
    try:
        text = _CPU_INFO.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        name, separator, value = line.partition(":")
        if separator and name.strip() in _CPU_MODEL_FIELDS and value.strip():
            return value.strip()
    return None


_NVIDIA_SMI_TIMEOUT_SECONDS = 5


@dataclass(frozen=True, slots=True)
class Card:
    name: str | None = None
    driver: str | None = None
    vram_bytes: int | None = None
    can_compute: bool = False


async def _nvidia_identity() -> list[Card]:
    argv = [
        "nvidia-smi",
        "--query-gpu=name,driver_version,memory.total",
        "--format=csv,noheader,nounits",
    ]
    try:
        result = await run_tool(argv, time_limit=_NVIDIA_SMI_TIMEOUT_SECONDS)
    except SubprocessError as exc:
        log.info("hardware.gpu_unnamed", detail=str(exc))
        return []
    if result.returncode != 0:
        return []

    return [
        _card_from(line)
        for line in result.stdout.decode("utf-8", "replace").splitlines()
        if line.strip()
    ]


def _card_from(line: str) -> Card:
    fields = [part.strip() for part in line.split(",")]
    name = fields[0] if fields and fields[0] else None
    driver = fields[1] if len(fields) > 1 and fields[1] else None
    vram: int | None = None
    if len(fields) > 2:
        try:
            mebibytes = int(fields[2])
        except ValueError:
            mebibytes = 0
        if mebibytes > 0:
            vram = mebibytes * 1024 * 1024
    return Card(name=name, driver=driver, vram_bytes=vram, can_compute=True)


_NOT_REALLY_A_CARD = ("microsoft ",)

_ADAPTER_RAM_CAP = 4293918720


# quirk: Windows' registry keeps figures for drivers long gone, and only its adapter list knows what is present
_ADAPTER_QUERY = (
    "$mem = @{};"
    " Get-ItemProperty"
    " 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*'"
    " -ErrorAction SilentlyContinue | ForEach-Object {"
    " if ($_.DriverDesc -and $_.'HardwareInformation.qwMemorySize')"
    " { $mem[$_.DriverDesc] = $_.'HardwareInformation.qwMemorySize' } };"
    " Get-CimInstance Win32_VideoController | ForEach-Object {"
    " '{0}|{1}|{2}|{3}' -f $_.Name, $_.DriverVersion, $mem[$_.Name], $_.AdapterRAM }"
)


_DISPLAY_CLASS_KEY = (
    r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
)


def _recorded_memory() -> dict[str, int]:
    import winreg

    found: dict[str, int] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _DISPLAY_CLASS_KEY) as drivers:
            for index in range(winreg.QueryInfoKey(drivers)[0]):
                with (
                    contextlib.suppress(OSError),
                    winreg.OpenKey(drivers, winreg.EnumKey(drivers, index)) as one,
                ):
                    name = winreg.QueryValueEx(one, "DriverDesc")[0]
                    size = winreg.QueryValueEx(one, "HardwareInformation.qwMemorySize")[0]
                    if isinstance(size, int) and size > 0:
                        found[str(name)] = size
    except OSError as exc:
        log.info("hardware.memory_unrecorded", detail=str(exc))
    return found


@waits_on_storage
def _cards_of(adapters: Sequence[Adapter]) -> list[Card]:
    recorded = _recorded_memory()
    return [
        Card(
            name=one.name,
            driver=one.driver,
            vram_bytes=recorded.get(one.name) or one.dedicated_bytes or None,
        )
        for one in adapters
        if not one.software and not one.name.casefold().startswith(_NOT_REALLY_A_CARD)
    ]


async def windows_display_adapters(adapters: Sequence[Adapter] = ()) -> list[Card]:
    if not _WINDOWS:
        return []
    if adapters:
        return await asyncio.to_thread(_cards_of, adapters)
    argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _ADAPTER_QUERY]
    try:
        result = await run_tool(argv, time_limit=_NVIDIA_SMI_TIMEOUT_SECONDS)
    except SubprocessError as exc:
        log.info("hardware.adapters_unlisted", detail=str(exc))
        return []
    if result.returncode != 0:
        return []
    return _adapters_from(result.stdout.decode("utf-8", "replace").splitlines())


def _adapters_from(lines: Sequence[str]) -> list[Card]:
    found: list[Card] = []
    for line in lines:
        parts = [part.strip() for part in line.split("|")]
        name = parts[0] if parts and parts[0] else None
        if name is None or name.casefold().startswith(_NOT_REALLY_A_CARD):
            continue
        driver = parts[1] if len(parts) > 1 and parts[1] else None
        found.append(Card(name=name, driver=driver, vram_bytes=_memory_of(parts)))
    return found


def _memory_of(parts: Sequence[str]) -> int | None:
    # quirk: Windows' AdapterRAM stops at just under 4 GB whatever the card holds
    recorded = _as_bytes(parts[2] if len(parts) > 2 else "")
    if recorded is not None:
        return recorded
    capped = _as_bytes(parts[3] if len(parts) > 3 else "")
    return capped if capped is not None and capped < _ADAPTER_RAM_CAP else None


def _as_bytes(field: str) -> int | None:
    try:
        value = int(field.strip())
    except ValueError:
        return None
    return value if value > 0 else None


_AMD_VENDOR = 0x1002

_SOFTWARE_ADAPTER = 0x2


@dataclass(frozen=True, slots=True)
class Adapter:
    # quirk: DirectML numbers its devices in the order DXGI lists the adapters

    index: int
    name: str
    vendor: int
    dedicated_bytes: int
    software: bool
    integrated: bool | None
    driver: str | None = None


def dml_choice(adapters: Sequence[Adapter]) -> Adapter | None:
    cards = [
        one
        for one in adapters
        if one.vendor == _AMD_VENDOR and not one.software and one.integrated is False
    ]
    return max(cards, key=lambda one: (one.dedicated_bytes, -one.index), default=None)


def _with_amd_marked(cards: Sequence[Card], chosen: str | None, *, cuda: bool) -> tuple[Card, ...]:
    marked = list(cards)
    place = next((at for at, one in enumerate(cards) if one.name == chosen), None)
    if chosen and not cuda and place is not None:
        marked[place] = replace(marked[place], can_compute=True)
    return tuple(marked)


def _guid(text: str) -> Any:
    import ctypes
    import uuid

    class Guid(ctypes.Structure):
        _fields_ = (("bytes", ctypes.c_ubyte * 16),)

    made = Guid()
    ctypes.memmove(made.bytes, uuid.UUID(text).bytes_le, 16)
    return made


def _method(pointer: Any, slot: int, *argtypes: Any) -> Any:
    import ctypes

    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    kind = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    return kind(table[slot])


def _release(pointer: Any) -> None:
    import ctypes

    if pointer:
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
            ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2]
        )(pointer)


_IID_DXGI_FACTORY1 = "770aae78-f26f-4dba-a829-253c83d1b387"
_ENUM_ADAPTERS1 = 12
_GET_DESC1 = 10
# quirk: DXGI gives a driver's version only in its answer about IDXGIDevice
_CHECK_INTERFACE_SUPPORT = 9
_IID_DXGI_DEVICE = "54ec77fa-1377-44e6-8c32-88fd5f44c84c"
_DXGI_NOT_FOUND = -2005270526

_IID_DXCORE_FACTORY = "78ee5945-c36e-4b13-a669-005dd11c0f06"
_IID_DXCORE_ADAPTER = "f0db4c7f-fe5a-42a2-bd62-f2a6cf6fc83e"
_GET_ADAPTER_BY_LUID = 4
_GET_PROPERTY = 6
_IS_INTEGRATED = 12


def windows_adapters() -> list[Adapter]:  # pragma: no cover
    import ctypes
    from ctypes import wintypes

    class Luid(ctypes.Structure):
        _fields_ = (("low", wintypes.DWORD), ("high", wintypes.LONG))

    class Desc1(ctypes.Structure):
        _fields_ = (
            ("description", ctypes.c_wchar * 128),
            ("vendor", ctypes.c_uint),
            ("device", ctypes.c_uint),
            ("subsystem", ctypes.c_uint),
            ("revision", ctypes.c_uint),
            ("dedicated_video", ctypes.c_size_t),
            ("dedicated_system", ctypes.c_size_t),
            ("shared_system", ctypes.c_size_t),
            ("luid", Luid),
            ("flags", ctypes.c_uint),
        )

    try:
        dxgi = ctypes.WinDLL("dxgi")
    except OSError:
        return []
    factory = ctypes.c_void_p()
    if dxgi.CreateDXGIFactory1(ctypes.byref(_guid(_IID_DXGI_FACTORY1)), ctypes.byref(factory)):
        return []
    found: list[tuple[int, Desc1, str | None]] = []
    try:
        enum = _method(factory, _ENUM_ADAPTERS1, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
        for index in range(64):
            adapter = ctypes.c_void_p()
            if enum(factory, index, ctypes.byref(adapter)) != 0:
                break
            try:
                desc = Desc1()
                get = _method(adapter, _GET_DESC1, ctypes.POINTER(Desc1))
                if get(adapter, ctypes.byref(desc)) == 0:
                    found.append((index, desc, _driver_version(adapter)))
            finally:
                _release(adapter)
    finally:
        _release(factory)
    integrated = _dxcore_integrated([desc.luid for _, desc, _ in found])
    return [
        Adapter(
            index=index,
            name=desc.description.strip(),
            vendor=int(desc.vendor),
            dedicated_bytes=int(desc.dedicated_video),
            software=bool(desc.flags & _SOFTWARE_ADAPTER),
            integrated=integrated[place],
            driver=driver,
        )
        for place, (index, desc, driver) in enumerate(found)
    ]


def _driver_version(adapter: Any) -> str | None:
    import ctypes

    version = ctypes.c_longlong()
    ask = _method(
        adapter, _CHECK_INTERFACE_SUPPORT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_longlong)
    )
    if ask(adapter, ctypes.byref(_guid(_IID_DXGI_DEVICE)), ctypes.byref(version)) != 0:
        return None
    return ".".join(str((version.value >> shift) & 0xFFFF) for shift in (48, 32, 16, 0))


def _dxcore_integrated(luids: Sequence[Any]) -> list[bool | None]:  # pragma: no cover
    import ctypes

    answers: list[bool | None] = [None] * len(luids)
    try:
        dxcore = ctypes.WinDLL("dxcore")
    except OSError:
        return answers
    factory = ctypes.c_void_p()
    if dxcore.DXCoreCreateAdapterFactory(
        ctypes.byref(_guid(_IID_DXCORE_FACTORY)), ctypes.byref(factory)
    ):
        return answers
    try:
        by_luid = _method(
            factory, _GET_ADAPTER_BY_LUID, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
        )
        for place, luid in enumerate(luids):
            adapter = ctypes.c_void_p()
            if by_luid(
                factory,
                ctypes.byref(luid),
                ctypes.byref(_guid(_IID_DXCORE_ADAPTER)),
                ctypes.byref(adapter),
            ):
                continue
            try:
                flag = ctypes.c_ubyte(0)
                get = _method(
                    adapter, _GET_PROPERTY, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p
                )
                if get(adapter, _IS_INTEGRATED, 1, ctypes.byref(flag)) == 0:
                    answers[place] = bool(flag.value)
            finally:
                _release(adapter)
    finally:
        _release(factory)
    return answers


@waits_on_storage
def _adapters() -> list[Adapter]:
    if not _WINDOWS:
        return []
    try:
        return windows_adapters()
    except (OSError, ValueError, AttributeError) as exc:  # pragma: no cover
        log.info("hardware.adapters_unread", detail=str(exc))
        return []


def _amd_compute_present() -> bool:
    return os.path.exists("/dev/kfd")


def _render_node_present() -> bool:
    try:
        return any(entry.name.startswith("renderD") for entry in Path("/dev/dri").iterdir())
    except OSError:
        return False


async def _ffmpeg_encoders(settings: Settings) -> frozenset[str]:
    argv = [settings.ffmpeg_path, "-hide_banner", "-encoders"]
    try:
        result = await run_tool(argv, time_limit=_FFMPEG_TIMEOUT_SECONDS)
    except SubprocessError as exc:
        log.warning("hardware.ffmpeg_unavailable", detail=str(exc))
        return frozenset()

    if result.returncode != 0:
        log.warning("hardware.ffmpeg_failed", returncode=result.returncode)
        return frozenset()

    return parse_encoders(result.stdout.decode("utf-8", "replace"))


def _acceleration_warnings(preference: str, *, cuda: bool, rocm: bool) -> tuple[str, ...]:
    warnings: list[str] = []
    if preference == "cuda" and not cuda:
        warnings.append(
            "Sift can't find your NVIDIA GPU, so it's using the slower CPU instead. If the"
            " computer running Sift has an NVIDIA GPU, check its driver."
        )
    if preference == "rocm" and not rocm:
        warnings.append(
            "Sift can't find your AMD GPU, so it's using the slower CPU instead. If the"
            " computer running Sift has an AMD GPU, check its driver."
        )
    return tuple(warnings)


_KEPT_FORMAT = 1


def _kept_key(settings: Settings, *, cuda: bool) -> str | None:
    found = shutil.which(settings.ffmpeg_path)
    if found is None:
        return None
    try:
        stat = os.stat(found)
    except OSError:
        return None
    return f"{_KEPT_FORMAT}|{found}|{stat.st_size}|{stat.st_mtime_ns}|{cuda}|{settings.gpu}"


async def _ask_the_programs(
    settings: Settings, adapters: Sequence[Adapter], *, cuda: bool
) -> tuple[frozenset[str], list[Card]]:

    async def nvidia() -> list[Card]:
        return await _nvidia_identity() if cuda else []

    encoders, named, listed = await asyncio.gather(
        _ffmpeg_encoders(settings), nvidia(), windows_display_adapters(adapters)
    )
    cards = named + [one for one in listed if not (one.name or "").casefold().startswith("nvidia")]
    return encoders, cards


def _usable(encoders: frozenset[str], *, cuda: bool, render_node: bool) -> tuple[str, ...]:
    present = {_NVIDIA: cuda, _RENDER: render_node}
    return tuple(
        sorted(
            name
            for name, device in _TRANSCODE_ENCODERS.items()
            if name in encoders and present[device]
        )
    )


def _read_kept(kept: Path, key: str) -> tuple[frozenset[str], list[Card]] | None:
    try:
        held = json.loads(kept.read_text(encoding="utf-8"))
        if held["key"] != key:
            return None
        return frozenset(held["encoders"]), [Card(**one) for one in held["cards"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_kept(kept: Path, key: str, encoders: frozenset[str], cards: Sequence[Card]) -> None:
    body = {"key": key, "encoders": sorted(encoders), "cards": [asdict(one) for one in cards]}
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(body), encoding="utf-8", newline="\n")
    except OSError:
        log.info("hardware.kept_unwritten", exc_info=True)


async def probe(settings: Settings, *, kept: Path | None = None) -> HardwareReport:
    cpu_count = os.cpu_count() or 1
    cpu_model = await asyncio.to_thread(_cpu_model)
    cuda = await asyncio.to_thread(_nvidia_present)
    rocm = await asyncio.to_thread(_amd_compute_present)
    render_node = await asyncio.to_thread(_render_node_present)
    adapters = await asyncio.to_thread(_adapters)
    amd = dml_choice(adapters)

    key = None if kept is None else await asyncio.to_thread(_kept_key, settings, cuda=cuda)
    held = None if kept is None or key is None else await asyncio.to_thread(_read_kept, kept, key)
    if held is None:
        encoders, cards = await _ask_the_programs(settings, adapters, cuda=cuda)
        if kept is not None and key is not None:
            await asyncio.to_thread(_write_kept, kept, key, encoders, cards)
    else:
        encoders, cards = held

    transcode_encoders = _usable(encoders, cuda=cuda, render_node=render_node)
    warnings = _acceleration_warnings(settings.gpu, cuda=cuda, rocm=rocm)

    report = HardwareReport(
        cpu_count=cpu_count,
        cpu_model=cpu_model,
        total_ram_bytes=_total_ram_bytes(),
        installed_ram_bytes=_installed_ram_bytes(),
        worker_concurrency=worker_concurrency(settings),
        cuda=cuda,
        rocm=rocm,
        gpu_cards=_with_amd_marked(cards, None if amd is None else amd.name, cuda=cuda),
        gpu_driver=next((one.driver for one in cards if one.driver), None),
        transcode_encoders=transcode_encoders,
        warnings=warnings,
        answers_kept=held is not None,
        dml_device=None if amd is None else amd.index,
        dml_card=None if amd is None else amd.name,
    )

    for note in warnings:
        log.warning("hardware.acceleration_unavailable", detail=note)
    log.info(
        "hardware.probe",
        cpu_count=report.cpu_count,
        total_ram_bytes=report.total_ram_bytes,
        worker_concurrency=report.worker_concurrency,
        cuda=report.cuda,
        rocm=report.rocm,
        transcode_encoders=list(report.transcode_encoders),
        kept=report.answers_kept,
    )
    return report


async def reprobe(settings: Settings, report: HardwareReport, *, kept: Path) -> bool:
    key = await asyncio.to_thread(_kept_key, settings, cuda=report.cuda)
    if key is None:
        return False
    adapters = await asyncio.to_thread(_adapters)
    encoders, cards = await _ask_the_programs(settings, adapters, cuda=report.cuda)
    await asyncio.to_thread(_write_kept, kept, key, encoders, cards)
    render_node = await asyncio.to_thread(_render_node_present)
    usable = _usable(encoders, cuda=report.cuda, render_node=render_node)
    found = _with_amd_marked(cards, report.dml_card, cuda=report.cuda)
    changed = usable != report.transcode_encoders or found != report.gpu_cards
    if changed:
        log.info("hardware.changed", transcode_encoders=list(usable), cards=len(cards))
    return changed


def machine_name() -> str | None:
    try:
        name = socket.gethostname()
    except OSError:
        return None
    base = name.split(".")[0].strip()
    if not base or base.lower() == "localhost":
        return None
    if len(base) == 12 and all(c in "0123456789abcdef" for c in base.lower()):
        return None
    return base
