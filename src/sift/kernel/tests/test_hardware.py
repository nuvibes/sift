# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
import ctypes
import dataclasses
import os
import re
import socket
import sys
from collections.abc import Awaitable, Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, Literal

import pytest
from fastapi.testclient import TestClient

from sift.kernel import hardware
from sift.kernel.config import Settings, get_settings
from sift.kernel.hardware import (
    MAX_WORKERS,
    Card,
    HardwareReport,
    parse_encoders,
    probe,
    worker_concurrency,
)
from sift.kernel.http import SESSION_COOKIE_NAME
from sift.kernel.log import configure_logging
from sift.kernel.ml.runtime import card_name, settle
from sift.kernel.subprocess import SubprocessError, SubprocessResult
from sift.main import create_app
from sift.testing.auth import establish_session
from sift.testing.tools import stand_in_tool

pytestmark = pytest.mark.starts_empty

FIXTURES = Path(__file__).parent / "fixtures" / "hardware"


def _sign_in_admin(client: TestClient) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    _, token, _ = establish_session(
        db_path, role="admin", username="hw-admin", password="Hardware-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)


REAL_ENCODERS = parse_encoders((FIXTURES / "ffmpeg_encoders.txt").read_text())


@pytest.mark.unit
def test_the_parser_reads_encoder_names_from_a_real_listing() -> None:
    assert "h264_nvenc" in REAL_ENCODERS
    assert "h264_vaapi" in REAL_ENCODERS
    assert "h264_qsv" in REAL_ENCODERS
    assert "libx264" in REAL_ENCODERS

    assert "=" not in REAL_ENCODERS
    assert "Video" not in REAL_ENCODERS


@pytest.mark.unit
def test_the_parser_finds_nothing_before_the_table_begins() -> None:
    legend_only = " Encoders:\n V..... = Video\n A..... = Audio\n"
    assert parse_encoders(legend_only) == frozenset()


@pytest.mark.unit
def test_the_parser_skips_lines_in_the_table_that_are_not_encoders() -> None:
    listing = " Encoders:\n ------\n V....D h264 A description\n\n a stray note, not an encoder\n"
    assert parse_encoders(listing) == frozenset({"h264"})


async def _probe_with(
    monkeypatch: pytest.MonkeyPatch,
    *,
    encoders: frozenset[str] = REAL_ENCODERS,
    nvidia: bool = False,
    render: bool = False,
    amd_compute: bool = False,
    gpu: Literal["auto", "cuda", "rocm"] = "auto",
) -> HardwareReport:
    async def _fake_encoders(_: Settings) -> frozenset[str]:
        return encoders

    monkeypatch.setattr(hardware, "_ffmpeg_encoders", _fake_encoders)
    monkeypatch.setattr(hardware, "_nvidia_present", lambda: nvidia)
    monkeypatch.setattr(hardware, "_render_node_present", lambda: render)
    monkeypatch.setattr(hardware, "_amd_compute_present", lambda: amd_compute)
    return await probe(Settings(gpu=gpu))


@pytest.mark.unit
async def test_a_cpu_only_machine_reports_no_acceleration(monkeypatch: pytest.MonkeyPatch) -> None:
    report = await _probe_with(monkeypatch, nvidia=False, render=False, amd_compute=False)

    assert report.transcode_encoders == ()
    assert report.gpu_transcode is False
    assert report.cuda is False
    assert report.rocm is False


@pytest.mark.unit
async def test_an_nvidia_machine_reports_nvenc(monkeypatch: pytest.MonkeyPatch) -> None:
    report = await _probe_with(monkeypatch, nvidia=True, render=False)

    assert report.cuda is True
    assert "h264_nvenc" in report.transcode_encoders
    assert "h264_vaapi" not in report.transcode_encoders
    assert "h264_qsv" not in report.transcode_encoders


@pytest.mark.unit
async def test_a_render_node_enables_vaapi_and_qsv(monkeypatch: pytest.MonkeyPatch) -> None:
    report = await _probe_with(monkeypatch, nvidia=False, render=True)

    assert "h264_vaapi" in report.transcode_encoders
    assert "h264_qsv" in report.transcode_encoders
    assert "h264_nvenc" not in report.transcode_encoders
    assert report.cuda is False


@pytest.mark.unit
async def test_an_amd_machine_reports_rocm(monkeypatch: pytest.MonkeyPatch) -> None:
    report = await _probe_with(monkeypatch, amd_compute=True, render=True)

    assert report.rocm is True
    assert report.cuda is False


@pytest.mark.unit
async def test_requesting_cuda_without_a_gpu_warns_but_continues(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", redact_personal=True)
    report = await _probe_with(monkeypatch, gpu="cuda", nvidia=False)

    assert any("NVIDIA" in note for note in report.warnings)
    assert "hardware.acceleration_unavailable" in capsys.readouterr().out

    assert isinstance(report, HardwareReport)
    assert report.cuda is False
    assert report.gpu_transcode is False
    assert report.worker_concurrency >= 1


@pytest.mark.unit
async def test_requesting_rocm_without_a_gpu_warns(monkeypatch: pytest.MonkeyPatch) -> None:
    report = await _probe_with(monkeypatch, gpu="rocm", amd_compute=False)

    assert any("AMD" in note for note in report.warnings)
    assert report.rocm is False


@pytest.mark.unit
async def test_auto_on_a_cpu_box_is_not_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    report = await _probe_with(monkeypatch, gpu="auto", nvidia=False, amd_compute=False)

    assert report.warnings == ()


@pytest.mark.unit
async def test_requesting_a_gpu_that_is_present_does_not_warn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = await _probe_with(monkeypatch, gpu="cuda", nvidia=True)

    assert report.warnings == ()
    assert report.cuda is True


@pytest.mark.integration
async def test_a_missing_ffmpeg_leaves_no_encoders_rather_than_crashing() -> None:
    settings = Settings(ffmpeg_path="/nonexistent/ffmpeg")

    encoders = await hardware._ffmpeg_encoders(settings)

    assert encoders == frozenset()


@pytest.mark.integration
async def test_a_hanging_ffmpeg_times_out_and_reports_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hardware, "_FFMPEG_TIMEOUT_SECONDS", 0.2)
    hangs = stand_in_tool(tmp_path / "tools", "ffmpeg-that-hangs", "import time; time.sleep(5)")

    encoders = await hardware._ffmpeg_encoders(Settings(ffmpeg_path=hangs))

    assert encoders == frozenset()


@pytest.mark.integration
async def test_an_ffmpeg_that_exits_nonzero_reports_nothing(tmp_path: Path) -> None:
    fails = stand_in_tool(tmp_path / "tools", "ffmpeg-that-fails", "raise SystemExit(3)")

    encoders = await hardware._ffmpeg_encoders(Settings(ffmpeg_path=fails))

    assert encoders == frozenset()


@pytest.mark.unit
def test_the_processor_is_named_from_the_field_this_machine_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = tmp_path / "cpuinfo"
    listing.write_text("processor\t: 0\nmodel name\t: Some Processor 9000\nstepping\t: 2\n")
    monkeypatch.setattr(hardware, "_WINDOWS", False)
    monkeypatch.setattr(hardware, "_CPU_INFO", listing)

    assert hardware._cpu_model() == "Some Processor 9000"


@pytest.mark.unit
def test_a_board_that_writes_a_different_field_is_still_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = tmp_path / "cpuinfo"
    listing.write_text("Hardware\t: Some Board\n")
    monkeypatch.setattr(hardware, "_WINDOWS", False)
    monkeypatch.setattr(hardware, "_CPU_INFO", listing)

    assert hardware._cpu_model() == "Some Board"


@pytest.mark.unit
def test_a_processor_listing_that_cannot_be_read_names_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", False)
    monkeypatch.setattr(hardware, "_CPU_INFO", tmp_path / "not-here")

    assert hardware._cpu_model() is None


@pytest.mark.unit
def test_a_processor_listing_with_no_name_in_it_names_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = tmp_path / "cpuinfo"
    listing.write_text("processor\t: 0\nmodel name\t:\nflags\t: fpu vme\n")
    monkeypatch.setattr(hardware, "_WINDOWS", False)
    monkeypatch.setattr(hardware, "_CPU_INFO", listing)

    assert hardware._cpu_model() is None


@pytest.mark.unit
def test_on_windows_the_processor_is_named_by_the_registry_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    monkeypatch.setattr(hardware, "_windows_cpu_model", lambda: "Some Registry Processor")

    assert hardware._cpu_model() == "Some Registry Processor"


@pytest.mark.unit
def test_on_windows_a_registry_that_says_nothing_names_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = tmp_path / "cpuinfo"
    listing.write_text("model name\t: Some Processor 9000\n")
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    monkeypatch.setattr(hardware, "_CPU_INFO", listing)
    monkeypatch.setattr(hardware, "_windows_cpu_model", lambda: None)

    assert hardware._cpu_model() is None


def _answers(result: SubprocessResult) -> Callable[..., Awaitable[SubprocessResult]]:
    async def _run(*_args: object, **_kwargs: object) -> SubprocessResult:
        return result

    return _run


@pytest.mark.unit
async def test_the_card_is_named_from_what_the_driver_tool_prints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    printed = b"Some Card 9000, 590.12.34, 12282\n"
    monkeypatch.setattr(
        hardware, "run_tool", _answers(SubprocessResult(returncode=0, stdout=printed, stderr=b""))
    )

    assert await hardware._nvidia_identity() == [
        hardware.Card(
            name="Some Card 9000",
            driver="590.12.34",
            vram_bytes=12282 * 1024 * 1024,
            can_compute=True,
        )
    ]


@pytest.mark.unit
async def test_a_driver_tool_that_cannot_be_run_leaves_the_card_unnamed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    async def _refuse(*_args: object, **_kwargs: object) -> SubprocessResult:
        raise SubprocessError("nvidia-smi is not on PATH")

    monkeypatch.setattr(hardware, "run_tool", _refuse)

    assert await hardware._nvidia_identity() == []


@pytest.mark.unit
async def test_a_driver_tool_that_fails_leaves_the_card_unnamed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        hardware,
        "run_tool",
        _answers(
            SubprocessResult(
                returncode=9,
                stdout=b"Failed to initialize NVML: Driver/library version mismatch\n",
                stderr=b"",
            )
        ),
    )

    assert await hardware._nvidia_identity() == []


@pytest.mark.unit
async def test_a_driver_tool_that_prints_nothing_leaves_the_card_unnamed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        hardware, "run_tool", _answers(SubprocessResult(returncode=0, stdout=b"", stderr=b""))
    )

    assert await hardware._nvidia_identity() == []


@pytest.mark.unit
def test_total_ram_is_a_positive_number_on_this_machine() -> None:
    total = hardware._total_ram_bytes()
    assert total is not None
    assert total > 0


@pytest.mark.unit
def test_total_ram_is_none_where_the_site_will_not_say(monkeypatch: pytest.MonkeyPatch) -> None:
    # quirk: Python on Windows has no os.sysconf

    def _refuse(_: str) -> int:
        raise ValueError("unknown configuration name")

    monkeypatch.setattr(hardware, "_WINDOWS", False)
    monkeypatch.setattr(os, "sysconf", _refuse, raising=False)
    assert hardware._total_ram_bytes() is None


@pytest.mark.unit
def test_total_ram_is_none_where_windows_will_not_say(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    monkeypatch.setattr(hardware, "_windows_total_memory", lambda: None)
    assert hardware._total_ram_bytes() is None


@pytest.mark.unit
def test_the_worker_count_is_taken_from_the_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 4)

    assert worker_concurrency(Settings(worker_concurrency=None)) == 3


@pytest.mark.unit
def test_a_small_machine_still_gets_a_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 1)

    assert worker_concurrency(Settings(worker_concurrency=None)) == 1


@pytest.mark.unit
def test_a_machine_that_will_not_say_how_many_cores_it_has_still_gets_a_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: None)

    assert worker_concurrency(Settings(worker_concurrency=None)) == 1


@pytest.mark.unit
def test_a_big_machine_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 64)

    assert worker_concurrency(Settings(worker_concurrency=None)) == MAX_WORKERS


@pytest.mark.unit
def test_an_operator_who_says_how_many_workers_they_want_gets_them() -> None:
    assert worker_concurrency(Settings(worker_concurrency=16)) == 16


@pytest.mark.unit
async def test_the_report_takes_its_worker_count_from_the_same_derivation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    report = await _probe_with(monkeypatch)

    assert report.worker_concurrency == worker_concurrency(Settings(worker_concurrency=None)) == 3


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


@pytest.mark.integration
def test_health_reports_the_real_hardware(client: TestClient) -> None:
    _sign_in_admin(client)
    body = client.get("/health").json()

    assert body["status"] == "ok"
    report = body["hardware"]
    assert report["cpu_count"] >= 1
    assert "gpu" in report
    assert "transcode_encoders" in report


@pytest.mark.integration
def test_health_leaks_no_path_and_no_hostname(client: TestClient) -> None:
    _sign_in_admin(client)
    report = client.get("/health").json()["hardware"]

    as_text = str(report)
    assert "/" not in as_text
    assert socket.gethostname() not in as_text


@pytest.mark.unit
def test_the_nvidia_probe_does_not_look_for_a_device_node_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    monkeypatch.setattr(hardware, "_windows_nvidia_present", lambda: True)
    monkeypatch.setattr(os.path, "exists", lambda node: asked.append(node) or False)  # type: ignore[func-returns-value]

    assert hardware._nvidia_present() is True
    assert asked == [], f"the Windows branch fell through to a device node: {asked}"


@pytest.mark.unit
def test_the_nvidia_probe_still_reads_a_device_node_off_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", False)
    monkeypatch.setattr(
        hardware, "_windows_nvidia_present", lambda: pytest.fail("asked Windows off Windows")
    )
    monkeypatch.setattr(os.path, "exists", lambda node: node == "/dev/nvidiactl")

    assert hardware._nvidia_present() is True


@pytest.mark.unit
def test_a_machine_with_no_management_library_reports_no_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    def _refuse(name: str) -> None:
        raise OSError(f"cannot open {name}")

    monkeypatch.setattr(ctypes, "CDLL", _refuse)

    assert hardware._windows_nvidia_present() is False


@pytest.mark.unit
def test_total_ram_on_the_posix_branch_is_pages_times_page_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", False)
    monkeypatch.setattr(
        os, "sysconf", lambda name: 4096 if name == "SC_PAGE_SIZE" else 1_000, raising=False
    )

    assert hardware._total_ram_bytes() == 4096 * 1_000


@pytest.mark.unit
def test_windows_memory_that_the_call_refuses_to_fill_in_is_no_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    class Kernel32:
        def GlobalMemoryStatusEx(self, *_args: object) -> int:
            return 0

    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: Kernel32(), raising=False)

    assert hardware._windows_total_memory() is None


@pytest.mark.unit
def test_a_card_library_that_will_not_start_is_no_card(monkeypatch: pytest.MonkeyPatch) -> None:

    class Nvml:
        def nvmlInit_v2(self) -> int:
            return 999

    monkeypatch.setattr(ctypes, "CDLL", lambda *_a, **_kw: Nvml(), raising=False)

    assert hardware._windows_nvidia_present() is False


@pytest.mark.unit
def test_a_memory_question_that_raises_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ctypes,
        "WinDLL",
        lambda *_a, **_kw: (_ for _ in ()).throw(OSError("no kernel32 here")),
        raising=False,
    )

    assert hardware._windows_total_memory() is None


@pytest.mark.unit
def test_a_card_library_that_will_not_count_its_devices_is_no_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    class Nvml:
        def nvmlInit_v2(self) -> int:
            return 0

        def nvmlDeviceGetCount_v2(self, *_args: object) -> int:
            return 999

        def nvmlShutdown(self) -> int:
            return 0

    monkeypatch.setattr(ctypes, "CDLL", lambda *_a, **_kw: Nvml(), raising=False)

    assert hardware._windows_nvidia_present() is False


@pytest.mark.unit
def test_a_card_library_that_counts_a_device_is_a_card(monkeypatch: pytest.MonkeyPatch) -> None:
    let_go: list[bool] = []

    class Nvml:
        def nvmlInit_v2(self) -> int:
            return 0

        def nvmlDeviceGetCount_v2(self, count: Any) -> int:
            count._obj.value = 1
            return 0

        def nvmlShutdown(self) -> int:
            let_go.append(True)
            return 0

    monkeypatch.setattr(ctypes, "CDLL", lambda *_a, **_kw: Nvml(), raising=False)

    assert hardware._windows_nvidia_present() is True
    assert let_go == [True]


def test_a_site_with_no_firmware_table_to_read_says_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", False)

    assert hardware._installed_ram_bytes() is None


def test_a_firmware_table_that_will_not_be_read_says_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)

    class _Refuses:
        def GetPhysicallyInstalledSystemMemory(self, _buffer: object) -> int:
            return 0

    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: _Refuses(), raising=False)

    assert hardware._installed_ram_bytes() is None


def test_a_site_that_has_no_such_call_says_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)

    def _explode(*_a: object, **_k: object) -> object:
        raise OSError("no such library")

    monkeypatch.setattr(ctypes, "WinDLL", _explode, raising=False)

    assert hardware._installed_ram_bytes() is None


@pytest.mark.skipif(os.name != "nt", reason="reads a Windows firmware table")
def test_the_installed_total_is_never_less_than_what_can_be_addressed() -> None:
    installed = hardware._installed_ram_bytes()
    usable = hardware._total_ram_bytes()

    assert installed is not None
    assert usable is not None
    assert installed >= usable
    assert installed % (1024**3) == 0


def test_the_card_line_is_read_into_all_three_fields() -> None:
    card = hardware._card_from("NVIDIA Some Card, 500.10, 12282")

    assert card.name == "NVIDIA Some Card"
    assert card.driver == "500.10"
    assert card.vram_bytes == 12282 * 1024 * 1024


def test_a_driver_that_will_not_report_the_memory_still_names_the_card() -> None:
    card = hardware._card_from("NVIDIA GeForce GTX 1060, 470.05, [N/A]")

    assert card.name == "NVIDIA GeForce GTX 1060"
    assert card.driver == "470.05"
    assert card.vram_bytes is None


def test_a_line_with_fewer_fields_than_expected_answers_what_it_has() -> None:
    card = hardware._card_from("NVIDIA Some Card")

    assert card.name == "NVIDIA Some Card"
    assert card.driver is None
    assert card.vram_bytes is None


def test_a_card_reporting_no_memory_at_all_is_not_reported_as_having_none() -> None:
    assert hardware._card_from("A card, 1.0, 0").vram_bytes is None


def test_every_card_in_the_machine_is_reported() -> None:
    printed = b"Card A, 590.1, 12282\nCard B, 590.1, 8192\n"

    report = HardwareReport(
        cpu_count=1,
        total_ram_bytes=None,
        worker_concurrency=1,
        cuda=True,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
        gpu_cards=(
            hardware._card_from(printed.decode().splitlines()[0]),
            hardware._card_from(printed.decode().splitlines()[1]),
        ),
    )

    assert len(report.gpu_cards) == 2
    assert report.gpu_name == "Card A"
    assert report.gpu_vram_bytes == 12282 * 1024 * 1024


def test_a_machine_with_no_card_names_none() -> None:
    report = HardwareReport(
        cpu_count=1,
        total_ram_bytes=None,
        worker_concurrency=1,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )

    assert report.gpu_name is None
    assert report.gpu_vram_bytes is None


@pytest.mark.unit
async def test_a_site_with_no_such_listing_reports_no_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", False)

    assert await hardware.windows_display_adapters() == []


@pytest.mark.unit
async def test_a_listing_that_cannot_be_run_reports_no_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)

    async def _refuse(*_args: object, **_kwargs: object) -> SubprocessResult:
        raise SubprocessError("powershell.exe is not on PATH")

    monkeypatch.setattr(hardware, "run_tool", _refuse)

    assert await hardware.windows_display_adapters() == []


@pytest.mark.unit
async def test_a_listing_that_fails_reports_no_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    monkeypatch.setattr(
        hardware,
        "run_tool",
        _answers(
            SubprocessResult(
                returncode=1,
                stdout=b"Get-CimInstance : Access is denied.|||\n",
                stderr=b"",
            )
        ),
    )

    assert await hardware.windows_display_adapters() == []


@pytest.mark.unit
async def test_what_the_listing_prints_is_read_into_cards(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    monkeypatch.setattr(
        hardware,
        "run_tool",
        _answers(
            SubprocessResult(
                returncode=0,
                stdout=b"AMD Some Card XT|32.0.1|17179869184|4293918720\n",
                stderr=b"",
            )
        ),
    )

    assert await hardware.windows_display_adapters() == [
        hardware.Card(
            name="AMD Some Card XT",
            driver="32.0.1",
            vram_bytes=17179869184,
            can_compute=False,
        )
    ]


class _Registry:
    HKEY_LOCAL_MACHINE = 0

    def __init__(self, *keys: dict[str, object] | None) -> None:
        self.keys = keys

    @contextlib.contextmanager
    def OpenKey(self, under: object, name: str) -> Iterator[object]:
        if under == self.HKEY_LOCAL_MACHINE:
            yield self
            return
        if self.keys[int(name)] is None:
            raise PermissionError(name)
        yield self.keys[int(name)]

    def QueryInfoKey(self, _: object) -> tuple[int, int, int]:
        return len(self.keys), 0, 0

    def EnumKey(self, _: object, index: int) -> str:
        return f"{index:04}"

    def QueryValueEx(self, key: dict[str, object], name: str) -> tuple[object, int]:
        if name not in key:
            raise FileNotFoundError(name)
        return key[name], 1


_SIZE = "HardwareInformation.qwMemorySize"


@pytest.mark.unit
async def test_the_cards_are_read_in_this_process_where_windows_lists_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    registry = _Registry(
        {"DriverDesc": "AMD Some Card XT", _SIZE: 16 << 30},
        {"DriverDesc": "A card with no size"},
        {"DriverDesc": "A chip", _SIZE: b"\x00"},
        {_SIZE: 8 << 30},
        None,
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)

    async def started(*_args: object, **_kwargs: object) -> SubprocessResult:
        raise AssertionError("a program was started")

    monkeypatch.setattr(hardware, "run_tool", started)
    driven = dataclasses.replace(
        _adapter(0, "AMD Some Card XT", 0x1002, 15, integrated=False), driver="32.0.1"
    )

    assert await hardware.windows_display_adapters(
        [
            driven,
            _adapter(1, "A card with no size", 0x8086, 4, integrated=False),
            _adapter(2, "A chip", 0x8086, 0, integrated=True),
            _adapter(3, "Microsoft Basic Render Driver", 0x1414, 0, integrated=False),
            _adapter(4, "Drawn without a card", 0x1414, 0, integrated=False, software=True),
        ]
    ) == [
        Card(name="AMD Some Card XT", driver="32.0.1", vram_bytes=16 << 30),
        Card(name="A card with no size", vram_bytes=4 << 30),
        Card(name="A chip"),
    ]


@pytest.mark.unit
@pytest.mark.parametrize(("answer", "said"), [(0, "32.0.32031.5009"), (1, None)])
def test_a_drivers_version_is_said_in_its_four_parts(
    monkeypatch: pytest.MonkeyPatch, answer: int, said: str | None
) -> None:

    def ask(_adapter: object, _iid: object, version: Any) -> int:
        version._obj.value = (32 << 48) | (32031 << 16) | 5009
        return answer

    monkeypatch.setattr(hardware, "_method", lambda *_: ask)
    assert hardware._driver_version(object()) == said


@pytest.mark.unit
async def test_a_registry_that_does_not_open_leaves_the_size_dxgi_gives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Shut(_Registry):
        def OpenKey(self, under: object, name: str) -> Any:
            raise FileNotFoundError(name)

    monkeypatch.setattr(hardware, "_WINDOWS", True)
    monkeypatch.setitem(sys.modules, "winreg", Shut())
    found = await hardware.windows_display_adapters(
        [_adapter(0, "AMD Some Card XT", 0x1002, 15, integrated=False)]
    )
    assert found == [Card(name="AMD Some Card XT", vram_bytes=15 << 30)]


@pytest.mark.unit
async def test_a_start_hands_the_listed_adapters_to_the_cards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _machine_with(monkeypatch, _AMD_CARD)
    handed: list[list[str]] = []

    async def cards(adapters: Sequence[hardware.Adapter]) -> list[Card]:
        handed.append([one.name for one in adapters])
        return [_AMD_CARD]

    monkeypatch.setattr(hardware, "windows_display_adapters", cards)
    tool = tmp_path / "ffmpeg.exe"
    tool.write_bytes(b"a build")
    settings, kept = Settings(ffmpeg_path=str(tool)), tmp_path / "hardware-probe.json"
    report = await probe(settings, kept=kept)
    await hardware.reprobe(settings, report, kept=kept)
    assert handed == [["AMD Radeon RX Large"], ["AMD Radeon RX Large"]]


def test_an_amd_adapter_is_read_out_of_what_windows_lists() -> None:
    found = hardware._adapters_from(
        ["AMD Radeon(TM) Graphics|32.0.10000.1000|2147483648|2147483648"]
    )

    assert found == [
        hardware.Card(
            name="AMD Radeon(TM) Graphics",
            driver="32.0.10000.1000",
            vram_bytes=2147483648,
            can_compute=False,
        )
    ]


def test_what_the_driver_recorded_beats_the_field_that_stops_counting() -> None:
    found = hardware._adapters_from(["AMD Some Card XT|32.0.1|17179869184|4293918720"])

    assert found[0].vram_bytes == 17179869184


def test_the_capped_field_is_the_fallback_and_only_below_the_cap() -> None:
    fallback = hardware._adapters_from(["An old card|1.0||2147483648"])
    assert fallback[0].vram_bytes == 2147483648

    capped = hardware._adapters_from(["A big card|1.0||4293918720"])
    assert capped[0].vram_bytes is None


def test_an_adapter_that_is_not_hardware_is_left_out() -> None:
    found = hardware._adapters_from(
        [
            "Microsoft Remote Display Adapter|10.0.20000.1000||",
            "Microsoft Basic Display Adapter|10.0.20000.1||",
            "AMD Radeon(TM) Graphics|1.0|2147483648|2147483648",
        ]
    )

    assert [one.name for one in found] == ["AMD Radeon(TM) Graphics"]


def test_the_card_that_does_the_work_is_not_whichever_comes_first() -> None:
    report = HardwareReport(
        cpu_count=1,
        total_ram_bytes=None,
        worker_concurrency=1,
        cuda=True,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
        gpu_cards=(
            hardware.Card(name="AMD Radeon(TM) Graphics", vram_bytes=2147483648),
            hardware.Card(name="Some Card", vram_bytes=12884901888, can_compute=True),
        ),
    )

    assert report.gpu_name == "Some Card"
    assert report.gpu_vram_bytes == 12884901888


def test_a_machine_whose_only_adapter_cannot_run_a_model_names_none() -> None:
    report = HardwareReport(
        cpu_count=1,
        total_ram_bytes=None,
        worker_concurrency=1,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
        gpu_cards=(hardware.Card(name="AMD Radeon(TM) Graphics"),),
    )

    assert report.gpu_cards
    assert report.gpu_name is None


def test_the_machine_name_is_the_first_label_and_not_the_whole_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "attic.lan.example")

    assert hardware.machine_name() == "attic"


@pytest.mark.parametrize("answer", ["", "   ", "localhost", "LOCALHOST", "localhost.localdomain"])
def test_a_name_that_says_nothing_is_no_name_at_all(
    monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: answer)

    assert hardware.machine_name() is None


def test_a_container_id_is_not_a_name_anybody_can_use(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "3F2A9C1B4D7E")

    assert hardware.machine_name() is None


def test_twelve_characters_that_are_not_hex_are_a_real_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "frontdeskpcs")

    assert hardware.machine_name() == "frontdeskpcs"


def test_a_machine_that_cannot_say_its_own_name_answers_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    def refuse() -> str:
        raise OSError("no name")

    monkeypatch.setattr(socket, "gethostname", refuse)

    assert hardware.machine_name() is None


def _report(**over: object) -> HardwareReport:
    base = {
        "cpu_count": 16,
        "total_ram_bytes": None,
        "worker_concurrency": 8,
        "cuda": True,
        "rocm": False,
        "transcode_encoders": ("h264_nvenc",),
        "warnings": (),
    }
    return HardwareReport(**{**base, **over})  # type: ignore[arg-type]


@pytest.mark.unit
def test_the_profile_changes_only_with_what_decides_how_fast_this_machine_is() -> None:
    plain = _report()

    dressed = _report(
        warnings=("a new note",),
        cpu_model="Some Registry Processor",
        gpu_cards=(Card(name="Card A", driver="9.9.9", vram_bytes=1),),
    )
    assert dressed.profile == plain.profile

    assert _report(cpu_count=8).profile != plain.profile
    assert _report(worker_concurrency=2).profile != plain.profile
    assert _report(cuda=False).profile != plain.profile
    assert _report(transcode_encoders=()).profile != plain.profile


@pytest.mark.unit
def test_the_label_is_for_a_person_and_says_only_what_it_knows() -> None:
    named = _report(cpu_model="Some Registry Processor", gpu_cards=(Card(name="Card A"),))
    assert named.profile_label == "Some Registry Processor - 16 threads - Card A"

    assert _report().profile_label == "16 threads"
    assert _report(gpu_cards=(Card(name=None),)).profile_label == "16 threads"


def _counted_programs(monkeypatch: pytest.MonkeyPatch, encoders: list[frozenset[str]]) -> list[int]:
    asked: list[int] = []

    async def _fake_encoders(_: Settings) -> frozenset[str]:
        asked.append(1)
        return encoders[0]

    async def _named() -> list[Card]:
        return [Card(name="A Card", driver="1.0", vram_bytes=8 * 2**30, can_compute=True)]

    monkeypatch.setattr(hardware, "_ffmpeg_encoders", _fake_encoders)
    monkeypatch.setattr(hardware, "_nvidia_identity", _named)
    monkeypatch.setattr(hardware, "_nvidia_present", lambda: True)
    monkeypatch.setattr(hardware, "_render_node_present", lambda: False)
    monkeypatch.setattr(hardware, "_amd_compute_present", lambda: False)
    return asked


@pytest.mark.unit
async def test_a_start_uses_the_programs_answers_the_last_start_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _counted_programs(monkeypatch, [REAL_ENCODERS])
    tool = tmp_path / "ffmpeg.exe"
    tool.write_bytes(b"a build")
    settings = Settings(ffmpeg_path=str(tool))
    kept = tmp_path / "hardware-probe.json"

    first = await probe(settings, kept=kept)
    second = await probe(settings, kept=kept)

    assert asked == [1]
    assert (first.answers_kept, second.answers_kept) == (False, True)
    assert second.transcode_encoders == first.transcode_encoders
    assert second.gpu_cards == first.gpu_cards
    assert second.profile == first.profile


@pytest.mark.unit
async def test_a_changed_ffmpeg_is_asked_again_immediately(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _counted_programs(monkeypatch, [REAL_ENCODERS])
    tool = tmp_path / "ffmpeg.exe"
    tool.write_bytes(b"a build")
    settings = Settings(ffmpeg_path=str(tool))
    kept = tmp_path / "hardware-probe.json"

    await probe(settings, kept=kept)
    tool.write_bytes(b"a newer build")
    again = await probe(settings, kept=kept)

    assert asked == [1, 1]
    assert again.answers_kept is False


@pytest.mark.unit
async def test_without_a_kept_file_nothing_is_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _counted_programs(monkeypatch, [REAL_ENCODERS])
    tool = tmp_path / "ffmpeg.exe"
    tool.write_bytes(b"a build")

    await probe(Settings(ffmpeg_path=str(tool)))
    await probe(Settings(ffmpeg_path=str(tool)))

    assert asked == [1, 1]


@pytest.mark.unit
async def test_asked_again_after_the_start_the_next_one_takes_the_new_answers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answers = [REAL_ENCODERS]
    _counted_programs(monkeypatch, answers)
    tool = tmp_path / "ffmpeg.exe"
    tool.write_bytes(b"a build")
    settings = Settings(ffmpeg_path=str(tool))
    kept = tmp_path / "hardware-probe.json"
    await probe(settings, kept=kept)
    running = await probe(settings, kept=kept)

    answers[0] = frozenset()
    assert await hardware.reprobe(settings, running, kept=kept) is True
    after = await probe(settings, kept=kept)

    assert after.answers_kept is True
    assert after.transcode_encoders == ()
    assert await hardware.reprobe(settings, after, kept=kept) is False


@pytest.mark.unit
async def test_a_kept_answer_is_never_used_for_an_ffmpeg_that_cannot_be_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _counted_programs(monkeypatch, [REAL_ENCODERS])
    settings = Settings(ffmpeg_path=str(tmp_path / "not-here.exe"))
    kept = tmp_path / "hardware-probe.json"

    report = await probe(settings, kept=kept)
    await probe(settings, kept=kept)

    assert asked == [1, 1]
    assert not kept.exists()
    assert await hardware.reprobe(settings, report, kept=kept) is False


@pytest.mark.unit
async def test_a_kept_file_that_cannot_be_read_or_written_is_asked_past(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked = _counted_programs(monkeypatch, [REAL_ENCODERS])
    tool = tmp_path / "ffmpeg.exe"
    tool.write_bytes(b"a build")
    settings = Settings(ffmpeg_path=str(tool))
    garbled = tmp_path / "garbled.json"
    garbled.write_text("{not json", encoding="utf-8")
    unwritable = tmp_path / "a-file" / "hardware-probe.json"
    (tmp_path / "a-file").write_text("", encoding="utf-8")

    await probe(settings, kept=garbled)
    await probe(settings, kept=unwritable)
    await probe(settings, kept=unwritable)

    assert asked == [1, 1, 1]


@pytest.mark.unit
def test_a_kept_key_needs_ffmpeg_to_be_readable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gone = str(tmp_path / "ffmpeg.exe")
    monkeypatch.setattr("shutil.which", lambda _: gone)
    assert hardware._kept_key(Settings(ffmpeg_path=gone), cuda=False) is None


def _adapter(index: int, name: str, vendor: int, gigabytes: int, *, integrated: bool | None,
             software: bool = False) -> hardware.Adapter:  # fmt: skip
    return hardware.Adapter(
        index=index,
        name=name,
        vendor=vendor,
        dedicated_bytes=gigabytes << 30,
        software=software,
        integrated=integrated,
    )


def test_a_chip_built_into_the_processor_is_never_the_amd_card() -> None:
    found = [
        _adapter(0, "NVIDIA Test Card", 0x10DE, 16, integrated=False),
        _adapter(1, "AMD Radeon(TM) Graphics", 0x1002, 2, integrated=True),
        _adapter(2, "Software adapter", 0x1414, 0, integrated=False, software=True),
    ]
    assert hardware.dml_choice(found) is None


def test_an_adapter_dxcore_could_not_place_is_not_taken_on_its_memory() -> None:
    assert hardware.dml_choice([_adapter(0, "AMD", 0x1002, 16, integrated=None)]) is None


def test_the_amd_card_of_its_own_is_picked_by_its_place_and_most_memory() -> None:
    found = [
        _adapter(0, "AMD Radeon(TM) Graphics", 0x1002, 2, integrated=True),
        _adapter(1, "AMD Radeon RX Small", 0x1002, 8, integrated=False),
        _adapter(2, "AMD Radeon RX Large", 0x1002, 16, integrated=False),
    ]
    chosen = hardware.dml_choice(found)
    assert chosen is not None and (chosen.index, chosen.name) == (2, "AMD Radeon RX Large")


@pytest.mark.skipif(sys.platform != "win32", reason="DXGI is Windows' own")
def test_this_machines_adapters_are_listed_in_dxgis_order() -> None:
    found = hardware.windows_adapters()
    assert [one.index for one in found] == sorted(one.index for one in found)
    assert all(re.fullmatch(r"\d+(\.\d+){3}", one.driver or "") for one in found)
    chosen = hardware.dml_choice(found)
    assert chosen is None or chosen.integrated is False


def test_the_profile_of_a_machine_without_an_amd_card_does_not_move() -> None:
    plain = HardwareReport(
        cpu_count=4, total_ram_bytes=None, worker_concurrency=3, cuda=False, rocm=False,
        transcode_encoders=(), warnings=(),
    )  # fmt: skip
    with_card = dataclasses.replace(plain, dml_device=1, dml_card="AMD Radeon RX Large")
    assert plain.profile != with_card.profile
    assert with_card.gpu_name == "AMD Radeon RX Large"


def test_adapters_are_asked_of_windows_only(monkeypatch: pytest.MonkeyPatch) -> None:
    listed = [hardware.Adapter(0, "A card", 0x1002, 1 << 33, software=False, integrated=False)]

    def windows() -> list[hardware.Adapter]:
        return listed

    monkeypatch.setattr(hardware, "windows_adapters", windows)
    monkeypatch.setattr(hardware, "_WINDOWS", False)
    assert hardware._adapters() == []
    monkeypatch.setattr(hardware, "_WINDOWS", True)
    assert hardware._adapters() == listed


@pytest.mark.skipif(sys.platform != "win32", reason="a COM object's table is Windows' own")
def test_a_com_object_is_released_through_its_table_and_a_null_one_is_left_alone() -> None:
    released: list[int | None] = []
    kind = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)  # type: ignore[attr-defined, unused-ignore]

    def release(this: int | None) -> int:
        released.append(this)
        return 0

    method = kind(release)
    table = (ctypes.c_void_p * 3)(None, None, ctypes.cast(method, ctypes.c_void_p))
    thing = ctypes.c_void_p(ctypes.addressof(table))

    hardware._release(ctypes.c_void_p())
    assert released == []
    hardware._release(ctypes.c_void_p(ctypes.addressof(thing)))
    assert released == [ctypes.addressof(thing)]


_NVIDIA_CARD = Card(name="NVIDIA Test Card", driver="1.0", vram_bytes=16 << 30, can_compute=True)
_AMD_CARD = Card(name="AMD Radeon RX Large", driver="2.0", vram_bytes=16 << 30)
_AMD_CHIP = Card(name="AMD Radeon(TM) Graphics", driver="2.0", vram_bytes=2 << 30)
_INTEL_CARD = Card(name="An Intel card", driver="3.0", vram_bytes=8 << 30)
_AS_DXGI_LISTS = {
    "NVIDIA Test Card": (0x10DE, False),
    "AMD Radeon RX Large": (0x1002, False),
    "AMD Radeon(TM) Graphics": (0x1002, True),
    "An Intel card": (0x8086, False),
}


def _machine_with(monkeypatch: pytest.MonkeyPatch, *cards: Card) -> None:
    cuda = _NVIDIA_CARD in cards

    async def encoders(_: Settings) -> frozenset[str]:
        return REAL_ENCODERS

    async def nvidia() -> list[Card]:
        return [one for one in cards if one == _NVIDIA_CARD]

    async def windows(_: object) -> list[Card]:
        return [dataclasses.replace(one, can_compute=False) for one in cards]

    adapters = [
        _adapter(
            place,
            str(one.name),
            _AS_DXGI_LISTS[str(one.name)][0],
            (one.vram_bytes or 0) >> 30,
            integrated=_AS_DXGI_LISTS[str(one.name)][1],
        )
        for place, one in enumerate(cards)
    ]
    monkeypatch.setattr(hardware, "_ffmpeg_encoders", encoders)
    monkeypatch.setattr(hardware, "_nvidia_identity", nvidia)
    monkeypatch.setattr(hardware, "windows_display_adapters", windows)
    monkeypatch.setattr(hardware, "_adapters", lambda: adapters)
    monkeypatch.setattr(hardware, "_nvidia_present", lambda: cuda)
    monkeypatch.setattr(hardware, "_render_node_present", lambda: False)
    monkeypatch.setattr(hardware, "_amd_compute_present", lambda: False)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("cards", "usable", "device"),
    [
        pytest.param((_NVIDIA_CARD,), "NVIDIA Test Card", "nvidia", id="NVIDIA only"),
        pytest.param((_AMD_CHIP, _AMD_CARD), "AMD Radeon RX Large", "amd", id="AMD card"),
        pytest.param((_AMD_CHIP, _NVIDIA_CARD), "NVIDIA Test Card", "nvidia", id="chip and NVIDIA"),
        pytest.param((_AMD_CARD, _NVIDIA_CARD), "NVIDIA Test Card", "nvidia", id="AMD and NVIDIA"),
        pytest.param((_AMD_CHIP,), None, "cpu", id="built-in AMD only"),
        pytest.param((_INTEL_CARD,), None, "cpu", id="Intel only"),
        pytest.param((), None, "cpu", id="no card"),
    ],
)
async def test_the_one_card_marked_usable_is_the_one_automatic_picks(
    monkeypatch: pytest.MonkeyPatch, cards: tuple[Card, ...], usable: str | None, device: str
) -> None:
    _machine_with(monkeypatch, *cards)

    report = await probe(Settings())

    assert {one.name for one in report.gpu_cards} == {one.name for one in cards}
    marked = [one.name for one in report.gpu_cards if one.can_compute]
    assert marked == ([] if usable is None else [usable])
    assert report.gpu_name == usable
    both = ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider")
    assert settle("auto", report, both) == device


@pytest.mark.unit
@pytest.mark.parametrize(
    ("card", "on_nvidia", "on_amd"),
    [(_NVIDIA_CARD, "NVIDIA Test Card", None), (_AMD_CARD, None, "AMD Radeon RX Large")],
    ids=["NVIDIA only", "AMD only"],
)
async def test_a_device_setting_never_names_the_other_makers_card(
    monkeypatch: pytest.MonkeyPatch, card: Card, on_nvidia: str | None, on_amd: str | None
) -> None:
    _machine_with(monkeypatch, card)

    report = await probe(Settings())

    assert card_name("nvidia", report) == on_nvidia
    assert card_name("amd", report) == on_amd


@pytest.mark.unit
async def test_only_one_of_two_amd_cards_with_one_name_is_marked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _machine_with(monkeypatch, _AMD_CARD, _AMD_CARD)

    report = await probe(Settings())

    assert [one.can_compute for one in report.gpu_cards] == [True, False]


@pytest.mark.unit
async def test_the_amd_card_is_marked_from_kept_answers_and_is_no_change_when_asked_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _machine_with(monkeypatch, _AMD_CARD)
    tool = tmp_path / "ffmpeg.exe"
    tool.write_bytes(b"a build")
    settings = Settings(ffmpeg_path=str(tool))
    kept = tmp_path / "hardware-probe.json"

    await probe(settings, kept=kept)
    running = await probe(settings, kept=kept)

    assert running.answers_kept is True
    assert running.gpu_cards == (dataclasses.replace(_AMD_CARD, can_compute=True),)
    assert running.gpu_vram_bytes == _AMD_CARD.vram_bytes
    assert await hardware.reprobe(settings, running, kept=kept) is False
