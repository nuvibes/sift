# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import subprocess
import sys
import zipfile
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.kernel.config import Settings
from sift.kernel.fetch import FetchFailed, Untrusted
from sift.kernel.ml import accel
from sift.kernel.ml import child as ml_child
from sift.kernel.ml.accel import AccelError, Wheel
from sift.kernel.ml.child import DeviceQuestion
from sift.kernel.ml.runtime import DeviceUnavailable
from sift.kernel.subprocess import SubprocessError


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


def a_wheel(name: str, members: dict[str, bytes]) -> tuple[Wheel, bytes]:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for member, body in members.items():
            bundle.writestr(member, body)
    payload = buffer.getvalue()
    wheel = Wheel(
        name, "1.0", f"https://example.invalid/{name}.whl", _sha256(payload), len(payload)
    )
    return wheel, payload


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body
        self.headers = {"Content-Length": str(len(body))}
        self.content = self

    async def iter_chunked(self, size: int) -> Iterator[bytes]:  # type: ignore[misc]
        for start in range(0, len(self._body), size):
            yield self._body[start : start + size]

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class FakeIndex:
    def __init__(self, bodies: dict[str, bytes]) -> None:
        self.bodies = bodies
        self.asked: list[str] = []

    def get(self, url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        self.asked.append(url)
        return FakeResponse(200, self.bodies[url])

    async def __aenter__(self) -> FakeIndex:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


def test_the_pin_names_the_runtime_version_that_is_actually_shipped() -> None:
    runtime = next(wheel for wheel in accel.WHEELS if wheel.name == "onnxruntime-gpu")
    assert accel.PIN.startswith(f"{runtime.version}-")


def test_every_pinned_package_carries_a_digest_and_a_size() -> None:
    for wheel in accel.WHEELS:
        assert len(wheel.digest) == 64, wheel.name
        assert wheel.size_bytes > 0, wheel.name
        assert wheel.url.startswith("https://"), wheel.name
    assert sum(wheel.size_bytes for wheel in accel.WHEELS) == accel.TOTAL_BYTES


def test_nothing_pinned_here_is_already_inside_sift() -> None:
    for wheel in accel.WHEELS:
        assert wheel.name == "onnxruntime-gpu" or wheel.name.startswith("nvidia-"), wheel.name


def _recording(seen: list[tuple[int, int]]) -> Callable[[int, int], bool]:

    def watch(received: int, total: int) -> bool:
        seen.append((received, total))
        return True

    return watch


async def test_nothing_reads_as_installed_until_all_of_it_is_there(settings: Settings) -> None:
    assert not accel.installed(settings)
    accel.directory(settings).mkdir(parents=True)
    (accel.directory(settings) / "onnxruntime").mkdir()
    assert not accel.installed(settings)


async def test_a_package_that_did_not_arrive_intact_installs_nothing(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    good, good_body = a_wheel("nvidia-cublas", {"nvidia/cublas/bin/x.dll": b"real"})
    bad, bad_body = a_wheel("nvidia-curand", {"nvidia/curand/bin/y.dll": b"real"})
    damaged = Wheel(bad.name, bad.version, bad.url, _sha256(b"something else"), len(bad_body))
    monkeypatch.setattr(accel, "WHEELS", (good, damaged))
    monkeypatch.setattr(accel, "TOTAL_BYTES", good.size_bytes + damaged.size_bytes)
    index = FakeIndex({good.url: good_body, damaged.url: bad_body})

    with pytest.raises(
        AccelError, match=r"download was damaged, so Sift didn't install it. Try again."
    ):
        await accel.install(settings, session_factory=lambda: index)

    assert not accel.installed(settings)
    assert not (accel.directory(settings) / "nvidia" / "cublas").exists()


async def test_a_whole_set_is_fetched_unpacked_and_marked(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, one_body = a_wheel("onnxruntime-gpu", {"onnxruntime/capi/ort.dll": b"runtime"})
    two, two_body = a_wheel("nvidia-cublas", {"nvidia/cublas/bin/cublas.dll": b"library"})
    monkeypatch.setattr(accel, "WHEELS", (one, two))
    monkeypatch.setattr(accel, "TOTAL_BYTES", one.size_bytes + two.size_bytes)
    seen: list[tuple[int, int]] = []

    finished = await accel.install(
        settings,
        progress=_recording(seen),
        session_factory=lambda: FakeIndex({one.url: one_body, two.url: two_body}),
    )

    assert finished
    assert accel.installed(settings)
    root = accel.directory(settings)
    assert (root / "onnxruntime" / "capi" / "ort.dll").read_bytes() == b"runtime"
    assert (root / "nvidia" / "cublas" / "bin" / "cublas.dll").read_bytes() == b"library"
    assert not (root / ".parts").exists()
    assert seen and seen[-1] == (one.size_bytes + two.size_bytes, one.size_bytes + two.size_bytes)


async def test_stopping_keeps_what_arrived_and_installs_nothing(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, one_body = a_wheel("onnxruntime-gpu", {"onnxruntime/capi/ort.dll": b"runtime"})
    monkeypatch.setattr(accel, "WHEELS", (one,))
    monkeypatch.setattr(accel, "TOTAL_BYTES", one.size_bytes)

    finished = await accel.install(
        settings,
        progress=lambda *_: False,
        session_factory=lambda: FakeIndex({one.url: one_body}),
    )

    assert not finished
    assert not accel.installed(settings)
    assert (accel.directory(settings) / ".parts").is_dir()


async def test_a_second_attempt_does_not_download_what_is_already_verified(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, one_body = a_wheel("onnxruntime-gpu", {"onnxruntime/capi/ort.dll": b"runtime"})
    monkeypatch.setattr(accel, "WHEELS", (one,))
    monkeypatch.setattr(accel, "TOTAL_BYTES", one.size_bytes)
    parts = accel.directory(settings) / ".parts"
    parts.mkdir(parents=True)
    (parts / f"{one.name}-{one.version}.whl").write_bytes(one_body)
    index = FakeIndex({})

    assert await accel.install(settings, session_factory=lambda: index)
    assert index.asked == [], "a package already on disk and verified was downloaded again"


def test_a_package_that_needs_a_real_installer_is_refused(tmp_path: Path) -> None:
    wheel, body = a_wheel("nvidia-cublas", {"nvidia_cublas-1.0.data/scripts/thing.exe": b"x"})
    archive = tmp_path / "w.whl"
    archive.write_bytes(body)

    with pytest.raises(AccelError, match="package installer"):
        accel._unpack(tmp_path / "root", wheel, archive)


@pytest.mark.parametrize(
    "name",
    [
        "../../escaped.dll",
        "C:/escaped.dll",
        "C:escaped.dll",
        "a\\..\\..\\escaped.dll",
        "a/../renamed.dll",
        "shown.dll:hidden",
    ],
)
def test_a_package_naming_a_file_outside_the_folder_is_refused(tmp_path: Path, name: str) -> None:
    wheel, body = a_wheel("nvidia-cublas", {name: b"x"})
    archive = tmp_path / "w.whl"
    archive.write_bytes(body)

    with pytest.raises(AccelError, match="outside the folder"):
        accel._unpack(tmp_path / "root", wheel, archive)
    assert not (tmp_path / "root").exists() or not any((tmp_path / "root").rglob("*"))


def test_a_package_reaching_out_through_a_link_already_in_the_folder_is_refused(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "nvidia"
    if sys.platform == "win32":
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        assert made.returncode == 0, made.stderr
    else:
        os.symlink(outside, link)
    wheel, body = a_wheel("nvidia-cublas", {"nvidia/escaped.dll": b"x"})
    archive = tmp_path / "w.whl"
    archive.write_bytes(body)

    with pytest.raises(AccelError, match="outside the folder"):
        accel._unpack(root, wheel, archive)
    assert list(outside.iterdir()) == []


def test_nothing_is_put_on_the_path_when_there_is_no_installation(settings: Settings) -> None:
    before = list(sys.path)
    assert accel.enable(settings) is False
    assert sys.path == before


def test_the_installed_runtime_goes_in_FRONT_of_the_one_that_ships(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))
    root = accel.directory(settings)
    (root / "nvidia" / "cublas" / "bin").mkdir(parents=True)
    (root / accel._MARKER).write_text("{}", encoding="utf-8")

    assert accel.enable(settings) is True
    assert sys.path[0] == str(root)

    accel.enable(settings)
    assert sys.path.count(str(root)) == 1


def test_a_library_folder_is_handed_to_windows_once_however_often_this_runs(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(accel, "_dll_directories", [])
    monkeypatch.setattr(accel, "_dll_added", set())
    monkeypatch.setattr(accel, "_CAN_ADD_DLL_DIRECTORY", True)
    handed: list[str] = []

    def remember(where: str) -> object:
        handed.append(where)
        return object()

    monkeypatch.setattr(os, "add_dll_directory", remember, raising=False)

    root = accel.directory(settings)
    folder = root / "nvidia" / "cu13" / "bin" / "x86_64"
    folder.mkdir(parents=True)
    (folder / "cublas64_13.dll").write_bytes(b"not really a library")
    (root / accel._MARKER).write_text("{}", encoding="utf-8")

    accel.enable(settings)
    accel.enable(settings)
    accel.enable(settings)

    assert handed == [str(folder)]


async def test_the_card_is_not_claimed_to_work_when_nothing_is_installed(
    settings: Settings,
) -> None:
    assert await accel.works(settings) == "You haven't downloaded GPU support yet."


def test_a_machine_whose_runtime_already_drives_a_card_is_offered_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ml_child, "DEVICES", DeviceQuestion(lambda _: ("CUDAExecutionProvider",)))

    assert accel.already_capable() is True


def test_a_machine_whose_runtime_drives_nothing_is_offered_the_download(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ml_child, "DEVICES", DeviceQuestion(lambda _: ("CPUExecutionProvider",)))

    assert accel.already_capable() is False


def test_a_runtime_that_cannot_start_drives_no_card(monkeypatch: pytest.MonkeyPatch) -> None:
    def crashed(_settings: Settings) -> tuple[str, ...]:
        raise DeviceUnavailable("it stopped with code 0xC0000005")

    monkeypatch.setattr(ml_child, "DEVICES", DeviceQuestion(crashed))

    assert accel.already_capable() is False


def test_a_screen_is_told_what_is_known_of_the_card_and_never_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers: list[tuple[str, ...] | DeviceUnavailable | None] = [
        None,
        ("CUDAExecutionProvider",),
        ("CPUExecutionProvider",),
        DeviceUnavailable("it stopped with code 0xC0000005"),
    ]

    class Asked:
        def look(self, _settings: Settings, _feature: str) -> tuple[str, ...] | None:
            answer = answers.pop(0)
            if isinstance(answer, DeviceUnavailable):
                raise answer
            return answer

    monkeypatch.setattr(ml_child, "DEVICES", Asked())
    assert [accel.capable_known() for _ in range(4)] == [None, True, False, False]


async def test_a_package_that_cannot_be_downloaded_is_reported_as_one(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, _body = a_wheel("nvidia-cublas", {"nvidia/cublas/bin/cublas.dll": b"library"})
    monkeypatch.setattr(accel, "WHEELS", (one,))

    async def refuse(*_args: object, **_kwargs: object) -> bool:
        raise FetchFailed("the server said 503")

    monkeypatch.setattr(accel, "fetch_resumable", refuse)

    with pytest.raises(accel.AccelError, match="503"):
        await accel.install(settings)


def test_an_installation_with_no_library_folders_still_switches_on(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "path", list(sys.path))
    root = accel.directory(settings)
    root.mkdir(parents=True, exist_ok=True)
    (root / accel._MARKER).write_text("{}", encoding="utf-8")

    assert accel.enable(settings) is True
    assert sys.path[0] == str(root)


async def test_saying_stop_between_packages_installs_nothing(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, _one_body = a_wheel("nvidia-cublas", {"nvidia/cublas/bin/cublas.dll": b"library"})
    two, _two_body = a_wheel("nvidia-cudnn", {"nvidia/cudnn/bin/cudnn.dll": b"library"})
    monkeypatch.setattr(accel, "WHEELS", (one, two))

    async def arrives(*_args: object, **_kwargs: object) -> bool:
        return True

    monkeypatch.setattr(accel, "fetch_resumable", arrives)

    asked: set[str] = set()

    def matches(path: Path, _digest: str) -> bool:
        seen = str(path) in asked
        asked.add(str(path))
        return seen

    monkeypatch.setattr(accel, "_matches", matches)

    finished = await accel.install(
        settings,
        progress=lambda received, _total: received != one.size_bytes,
    )

    assert finished is False
    assert not accel.installed(settings)


def test_removing_it_takes_the_whole_folder(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    offered = iter([("CUDAExecutionProvider",), ("CPUExecutionProvider",)])
    monkeypatch.setattr(ml_child, "DEVICES", DeviceQuestion(lambda _: next(offered)))
    assert accel.already_capable() is True
    root = accel.directory(settings)
    (root / "nvidia" / "cublas" / "bin").mkdir(parents=True)
    (root / accel._MARKER).write_text("{}", encoding="utf-8")
    assert accel.installed(settings)

    accel.remove(settings)

    assert not root.exists()
    assert not accel.installed(settings)
    assert accel.already_capable() is False
    accel.remove(settings)


async def test_a_check_that_will_not_run_is_reported_rather_than_raised(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(settings)

    async def refuse(*_args: object, **_kwargs: object) -> object:
        raise SubprocessError("it never answered")

    monkeypatch.setattr(accel, "run_once", refuse)

    said = await accel.works(settings)

    assert said is not None
    assert "restart the computer" in said
    assert "it never answered" in said


async def test_a_proof_that_cannot_even_start_is_stopped_by_the_same_limit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(settings)

    async def stuck(*_args: object, **_kwargs: object) -> object:
        await asyncio.sleep(5)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(accel, "run_once", stuck)
    monkeypatch.setattr(accel, "_PROOF_TIMEOUT", 0.05)

    said = await accel.works(settings)

    assert said is not None
    assert said.endswith("(it didn't respond in time)")


async def test_a_card_that_runs_the_model_is_proved_rather_than_assumed(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(settings)
    monkeypatch.setattr(accel, "run_once", _answers(0, b"", b""))

    assert await accel.works(settings) is None


async def test_a_card_that_refuses_the_model_hands_back_what_it_said(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(settings)
    monkeypatch.setattr(
        accel, "run_once", _answers(1, b"", b"pages of noise\nthe card was refused\n")
    )

    said = await accel.works(settings)

    assert said is not None
    assert said.endswith("the card was refused")


async def test_a_check_that_fails_saying_nothing_at_all_still_says_something(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(settings)
    monkeypatch.setattr(accel, "run_once", _answers(1, b"", b""))

    said = await accel.works(settings)

    assert said is not None
    assert said.endswith("nothing at all")


def _installed(settings: Settings) -> None:
    root = accel.directory(settings)
    root.mkdir(parents=True, exist_ok=True)
    (root / accel._MARKER).write_text("{}", encoding="utf-8")


def _answers(code: int, out: bytes, err: bytes) -> Callable[..., Awaitable[object]]:

    async def run(*_args: object, **_kwargs: object) -> object:
        return SimpleNamespace(returncode=code, stdout=out, stderr=err)

    return run


def test_a_site_with_no_library_search_path_to_widen_still_switches_on(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(accel, "_CAN_ADD_DLL_DIRECTORY", False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    root = accel.directory(settings)
    (root / "nvidia" / "cublas" / "bin").mkdir(parents=True)
    (root / accel._MARKER).write_text("{}", encoding="utf-8")

    assert accel.enable(settings) is True
    assert sys.path[0] == str(root)


def test_the_sentence_is_the_last_line_with_anything_in_it() -> None:
    assert accel._last_sentence(["first", "the reason", "", "   "]) == "the reason"


def test_a_byte_that_did_not_decode_never_reaches_the_screen() -> None:
    assert (
        accel._last_sentence(["\ufffdthe card was refused and the processor was used instead"])
        == "the card was refused and the processor was used instead"
    )


def test_control_characters_go_the_same_way() -> None:
    assert accel._last_sentence(["a\x00b\x1bc"]) == "a b c"


def test_output_with_nothing_in_it_still_answers_a_sentence() -> None:
    assert accel._last_sentence([]) == "nothing at all"
    assert accel._last_sentence(["", "\ufffd"]) == "nothing at all"


def test_the_wide_half_of_the_output_is_read_too() -> None:
    wide = "Error loading cuda.dll".encode("utf-16-le")
    narrow = b"\nthe card was refused and the processor was used instead\n"

    assert accel._readable(wide + narrow) == [
        "Error loading cuda.dll",
        "the card was refused and the processor was used instead",
    ]


def test_the_reason_beats_the_summary() -> None:
    said = [
        "Error loading onnxruntime_providers_cuda.dll which depends on cublasLt64_13.dll",
        "the card was refused and the processor was used instead",
    ]

    assert "cublasLt64_13.dll" in accel._last_sentence(said)


def test_the_summary_is_still_the_answer_when_nothing_says_why() -> None:
    assert (
        accel._last_sentence(["something happened", "the card was refused"])
        == "the card was refused"
    )


def test_a_colour_code_is_not_part_of_the_sentence() -> None:
    assert accel._last_sentence(["\x1b[1;31mError loading cuda.dll\x1b[m"]) == (
        "Error loading cuda.dll"
    )


def test_the_folders_that_hold_libraries_are_found_by_looking(tmp_path: Path) -> None:
    deep = tmp_path / "nvidia" / "cu13" / "bin" / "x86_64"
    deep.mkdir(parents=True)
    (deep / "cublasLt64_13.dll").write_bytes(b"")
    beside = tmp_path / "nvidia" / "cudnn" / "bin"
    beside.mkdir(parents=True)
    (beside / "cudnn64_9.dll").write_bytes(b"")
    (tmp_path / "nvidia" / "cu13" / "bin").joinpath("notes.txt").write_text("", encoding="utf-8")

    found = accel.library_directories(tmp_path)

    assert found == sorted([deep, beside])


def test_a_folder_with_no_libraries_in_it_is_not_offered(tmp_path: Path) -> None:
    (tmp_path / "nvidia" / "cu13" / "bin" / "x86_64").mkdir(parents=True)

    assert accel.library_directories(tmp_path) == []


def test_a_refused_certificate_fails_the_download_for_good() -> None:
    from sift.kernel.jobs.queue_rows import JobFailedPermanently

    refused = accel.refused_for_good(Untrusted("refused"))
    assert issubclass(refused, AccelError) and issubclass(refused, JobFailedPermanently)
    assert accel.refused_for_good(FetchFailed("dropped")) is AccelError


def test_a_package_with_no_checked_digest_is_never_fetched(settings: Settings) -> None:
    from sift.kernel.ml import dml

    unchecked = Wheel("unchecked", "1.0", "https://example.invalid/unchecked.whl", "", 0)
    with pytest.raises(AccelError, match="no checked digest"):
        asyncio.run(accel.install_set(settings.models_dir / "x", (unchecked,), pin="x"))
    assert not (settings.models_dir / "x").exists()
    assert dml.pinned() is all(accel._pinned(one) for one in dml.WHEELS)


async def test_the_amd_build_installs_beside_the_nvidia_one_and_goes_first_alone(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.ml import dml

    wheel, payload = a_wheel("onnxruntime-directml", {"onnxruntime/capi/DirectML.dll": b"x"})
    monkeypatch.setattr(dml, "WHEELS", (wheel,))
    monkeypatch.setattr(sys, "path", list(sys.path))
    added: list[str] = []
    monkeypatch.setattr(accel, "_dll_added", set())
    monkeypatch.setattr(accel, "_CAN_ADD_DLL_DIRECTORY", True)
    monkeypatch.setattr(os, "add_dll_directory", added.append, raising=False)

    assert dml.enable(settings) is False
    assert dml.pinned() is True
    assert await dml.install(settings, session_factory=lambda: FakeIndex({wheel.url: payload}))
    assert dml.installed(settings)
    assert dml.directory(settings).parent == accel.directory(settings).parent
    assert dml.enable(settings) is True
    assert dml.enable(settings) is True
    assert sys.path[0] == str(dml.directory(settings))
    assert len(added) == 1

    dml.remove(settings)
    assert not dml.installed(settings)


async def test_the_amd_card_is_proved_on_its_own_adapter(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.ml import dml

    asked: list[list[str]] = []

    async def run(argv: list[str], **_kwargs: object) -> object:
        asked.append(argv)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(accel, "run_once", run)
    assert await dml.works(settings, 1) == "You haven't downloaded GPU support yet."
    root = dml.directory(settings)
    root.mkdir(parents=True)
    (root / "ready.json").write_text("{}", encoding="utf-8")
    assert "Sift can't find a dedicated AMD GPU on the computer running Sift." in str(
        await dml.works(settings, None)
    )
    assert await dml.works(settings, 2) is None
    assert asked[0][-1] == "2"
