# SPDX-License-Identifier: AGPL-3.0-or-later
"""A decoder is told which protocols it may open, starts with only the variables it needs, and on
Windows runs confined: low integrity, writing only the files it was asked to write."""

from __future__ import annotations

import asyncio
import re
import shutil
import socket
import subprocess as std
import sys
import threading
from collections.abc import Awaitable, Callable, Iterator, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from sift.kernel import config, heif, log
from sift.kernel import subprocess as sp
from sift.kernel import subprocess_confine as confine
from sift.kernel import subprocess_jobs as jobs
from sift.kernel import subprocess_policy as policy
from sift.kernel.config import vendored_tool
from sift.kernel.jobs.failure_words import in_one_line, in_plain_words
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until

pytestmark = pytest.mark.unit

FFMPEG = vendored_tool("ffmpeg")
FFPROBE = vendored_tool("ffprobe")
WINDOWS = sys.platform == "win32"
VENDORED = Path(FFMPEG).is_absolute() and Path(FFPROBE).is_absolute()
on_windows = pytest.mark.skipif(not WINDOWS, reason="confinement is a Windows token")
with_vendored = pytest.mark.skipif(not VENDORED, reason="needs the shipped ffmpeg and ffprobe")


PASSES, FAILS, SLOW = confine.Proof.CONFINED, confine.Proof.ORDINARY, confine.Proof.UNSETTLED

# --- the arguments -------------------------------------------------------------------------------


#: What stands before every input, for a tool not asked which decoders it has.
GUARDS = [
    *("-protocol_whitelist", "file,pipe"),
    *("-format_whitelist", policy.CONTAINERS),
    *("-codec_whitelist", policy.USUAL),
]


def test_every_ffmpeg_input_is_told_what_it_may_be_opened_with() -> None:
    argv = ["C:/x/FFmpeg.EXE", "-ss", "1", "-i", "a.mp4", "-i", "pipe:0", "out.jpg"]
    assert policy.whitelisted(argv) == [
        "C:/x/FFmpeg.EXE",
        "-ss",
        "1",
        *GUARDS,
        "-i",
        "a.mp4",
        *GUARDS,
        "-i",
        "pipe:0",
        "out.jpg",
    ]


def test_no_source_hands_ffmpeg_its_input_as_a_dash() -> None:
    """This ffmpeg opens `-` through `fd`, which the list leaves out; `pipe:0` is the same bytes."""
    root = Path(policy.__file__).parents[1]
    dashes = [
        one.relative_to(root).as_posix()
        for one in root.rglob("*.py")
        if "tests" not in one.parts and re.search(r'"-i",\s*"-"', one.read_text(encoding="utf-8"))
    ]
    assert dashes == []


def test_ffprobe_is_told_once_and_a_second_pass_changes_nothing() -> None:
    once = policy.whitelisted(["/usr/bin/ffprobe", "-v", "error", "x.mp4"])
    assert once == ["/usr/bin/ffprobe", *GUARDS, "-v", "error", "x.mp4"]
    assert policy.whitelisted(once) == once
    ffmpeg = policy.whitelisted(["ffmpeg", "-i", "a", "b"])
    assert policy.whitelisted(ffmpeg) == ffmpeg


def test_another_program_is_left_as_it_was() -> None:
    argv = ["wireproxy", "-c", "conf", "-i", "127.0.0.1:1"]
    assert policy.whitelisted(argv) == argv
    assert policy.decoder([]) is None
    assert policy.ffmpeg_outputs(argv) == []


def test_ffmpegs_outputs_are_the_arguments_no_option_takes() -> None:
    argv = [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        "in.mp4",
        "-map_metadata",
        "-1",
        "-an",
        "first.jpg",
        "-f",
        "rawvideo",
        "pipe:1",
        "-f",
        "null",
        "-",
        "frames/frame-%04d.jpg",
    ]
    assert policy.ffmpeg_outputs(argv) == ["first.jpg", "frames/frame-%04d.jpg"]


def test_a_tool_keeps_only_the_variables_it_needs() -> None:
    source = {"PATH": "p", "SystemRoot": "s", "SIFT_SHELL_TOKEN": "t", "PYTHONPATH": "x"}
    kept = policy.tool_environment({"TMP": "scratch"}, source)
    assert kept == {"PATH": "p", "SystemRoot": "s", "TMP": "scratch"}


def test_a_decoder_is_planned_confined_and_alone() -> None:
    planned = policy.plan(["ffmpeg", "-i", "a.mp4", "b.jpg"], extra_env={"X_ONE": "1"})
    assert planned.confined and planned.processes == 1
    assert planned.writes == (Path("b.jpg"),)
    assert planned.proof[0] == "ffmpeg"
    assert planned.variables["X_ONE"] == "1"
    assert not policy.plan(["yt-dlp", "--", "u"]).confined
    assert not policy.plan(["ffmpeg", "-version"], confined=False).confined


def test_sifts_own_reader_is_planned_confined_when_asked() -> None:
    child = policy.plan([sys.executable, "-I", "-c", ""], confined=True, writes=[Path("o.jpg")])
    assert child.confined and child.writes == (Path("o.jpg"),)
    assert child.processes in (1, 2) and child.proof[:2] == (sys.executable, "-I")
    other = policy.plan(["reader"], confined=True)
    assert other.processes is None and other.proof == ()


@pytest.mark.parametrize("tool", sorted(policy.LIBWEBP))
def test_a_libwebp_reader_is_planned_confined_alone_with_only_the_outputs_asked(tool: str) -> None:
    """A libwebp tool reads a file from outside: confined unasked, one process, proven by its
    version, and its arguments never read as outputs the way ffmpeg's are."""
    argv = [f"C:\\tools\\{tool}.exe", "-dump", "a.webp"]
    planned = policy.plan(argv)
    assert planned.confined and planned.processes == 1 and planned.argv == argv
    assert planned.writes == () and planned.proof == (argv[0], "-version")
    asked = policy.plan(argv, writes=[Path("frame.png")])
    assert asked.writes == (Path("frame.png"),)
    assert not policy.plan(argv, confined=False).confined


def test_the_picture_reader_runs_isolated() -> None:
    argv = heif.decode_args(Path("a.heic"), Path("b.jpg"))
    assert argv[1:4] == ["-I", "-B", "-c"]


# --- the token, on this machine ------------------------------------------------------------------


@pytest.fixture
def listener() -> Iterator[tuple[int, list[bytes]]]:
    """A loopback listener that records the first line of every connection it is sent."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(5)
    server.settimeout(0.2)
    heard: list[bytes] = []
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except OSError:
                continue
            with conn:
                heard.append(conn.recv(256).split(b"\r\n")[0])

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield server.getsockname()[1], heard
    stop.set()
    thread.join(EVENTUALLY_SECONDS)
    server.close()


@with_vendored
async def test_a_playlist_inside_a_file_cannot_reach_the_network(
    tmp_path: Path, listener: tuple[int, list[bytes]]
) -> None:
    port, heard = listener
    playlist = tmp_path / "list.m3u8"
    playlist.write_text(
        f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:{port}/a.ts\n"
        "#EXT-X-ENDLIST\n"
    )
    address = f"http://127.0.0.1:{port}/a.ts"
    named = await sp.run([FFPROBE, "-v", "error", address], time_limit=60)
    probed = await sp.run([FFPROBE, "-v", "error", str(playlist)], time_limit=60)
    with pytest.raises(sp.ToolFailed) as refused:
        await sp.capture(
            [FFMPEG, "-v", "error", "-i", str(playlist), "-f", "null", "-"], time_limit=60
        )
    streamed: list[bytes] = []
    with pytest.raises(sp.SubprocessError):
        command = [FFMPEG, "-v", "error", "-i", str(playlist), "-f", "rawvideo", "pipe:1"]
        async for piece in sp.stream(command, frame_bytes=1, time_limit=60):
            streamed.append(piece)
    assert probed.returncode != 0
    assert b"not on whitelist 'file,pipe'" in named.stderr
    assert b"Format not on whitelist" in probed.stderr
    assert "Format not on whitelist" in refused.value.said
    assert streamed == [] and heard == []


@on_windows
def test_a_confined_child_is_low_and_cannot_write_an_ordinary_folder(tmp_path: Path) -> None:
    assert confine.available()
    target = tmp_path / "written.txt"
    with confine.confining():
        wrote = std.run(
            [r"C:\Windows\System32\cmd.exe", "/c", f"echo x> {target}"],
            capture_output=True,
            timeout=60,
        )
        who = std.run(
            [r"C:\Windows\System32\whoami.exe", "/groups"], capture_output=True, timeout=60
        )
    assert wrote.returncode != 0 and not target.exists()
    assert b"Low Mandatory Level" in who.stdout


def _can_write_low(path: Path) -> bool:
    with confine.confining():
        done = std.run(
            [r"C:\Windows\System32\cmd.exe", "/c", f"echo x>> {path}"],
            capture_output=True,
            timeout=60,
        )
    return done.returncode == 0


@on_windows
@with_vendored
async def test_a_confined_ffmpeg_writes_its_output_which_then_closes_again(tmp_path: Path) -> None:
    source = tmp_path / "in.mp4"
    await sp.run(
        [
            FFMPEG,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=64x64:rate=5",
            "-t",
            "1",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ],
        time_limit=60,
        confined=False,
    )
    still = tmp_path / "still.jpg"
    # No `-y`: the output Sift opens for it beforehand is one ffmpeg is told it may write.
    done = await sp.run(
        [FFMPEG, "-v", "error", "-i", str(source), "-frames:v", "1", str(still)], time_limit=60
    )
    assert done.returncode == 0, done.stderr
    assert still.stat().st_size > 0
    assert not _can_write_low(still), "a kept output stayed open to low-integrity programs"

    folder = tmp_path / "frames"
    folder.mkdir()
    done = await sp.run(
        [FFMPEG, "-v", "error", "-i", str(source), str(folder / "f-%03d.jpg")], time_limit=60
    )
    assert done.returncode == 0, done.stderr
    assert len(list(folder.glob("f-*.jpg"))) == 5
    assert not _can_write_low(folder / "f-001.jpg")
    assert not _can_write_low(folder / "new.txt")


@on_windows
@with_vendored
async def test_a_failed_tool_leaves_no_empty_output_behind(tmp_path: Path) -> None:
    out = tmp_path / "never.jpg"
    done = await sp.run(
        [FFMPEG, "-v", "error", "-i", str(tmp_path / "gone.mp4"), str(out)], time_limit=60
    )
    assert done.returncode != 0 and not out.exists()


@on_windows
async def test_a_confined_child_cannot_start_another(tmp_path: Path) -> None:
    out = tmp_path / "o.txt"
    script = (
        "import subprocess, sys\n"
        "open(sys.argv[1], 'w').write('ran')\n"
        "subprocess.run([r'C:\\Windows\\System32\\cmd.exe', '/c', 'exit 0'], check=True)\n"
    )
    done = await sp.run(
        [sys.executable, "-I", "-c", script, str(out)], time_limit=60, confined=True, writes=[out]
    )
    assert out.read_text() == "ran"
    assert done.returncode != 0


# --- a launcher in front of the real tool --------------------------------------------------------


def _launcher(folder: Path, name: str = "ffmpeg") -> str:
    """A real launcher under a tool's name: Python's own for a virtual environment, which starts
    the interpreter as its child. That answers `-h...` with its help and a clean exit."""
    folder.mkdir(exist_ok=True)
    base = Path(sys.base_prefix)
    shutil.copy(base / "Lib" / "venv" / "scripts" / "nt" / "venvlauncher.exe", folder / "x")
    (folder / "x").rename(folder / f"{name}.exe")
    (folder / "pyvenv.cfg").write_text(f"home = {base}\n", encoding="utf-8")
    return str(folder / f"{name}.exe")


@pytest.fixture
def said(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, object]]]:
    """What the launch point logs, by event."""
    events: list[tuple[str, dict[str, object]]] = []

    class Log:
        def warning(self, event: str, **fields: object) -> None:
            events.append((event, fields))

        error = warning

    monkeypatch.setattr(log, "get_logger", lambda *_: Log())
    return events


@on_windows
@pytest.mark.parametrize("held", [True, False], ids=["the token", "no token"])
async def test_a_launcher_is_refused_in_words_and_logged_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fresh: confine._State,
    said: list[tuple[str, dict[str, object]]],
    held: bool,
) -> None:
    fresh.refused = not held
    stub = _launcher(tmp_path / "somebody")
    proven: list[object] = []
    real = confine._prove

    def counted(proof: Sequence[str], *how: Any) -> confine.Proof:
        proven.append(proof)
        return real(proof, *how)

    monkeypatch.setattr(confine, "_prove", counted)
    out = tmp_path / "out.jpg"
    command = [stub, "-i", "a.mp4", str(out)]

    for _ in range(2):
        with pytest.raises(sp.ToolIsALauncher) as refused:
            await sp.run(command, time_limit=60)
    with pytest.raises(sp.ToolIsALauncher):
        await sp.capture(command, time_limit=60)
    with pytest.raises(sp.ToolIsALauncher):
        async for _piece in sp.stream(command, frame_bytes=1, time_limit=60):
            pass
    with pytest.raises(sp.ToolIsALauncher):
        await sp.refuse_launchers(stub)

    assert "launcher that starts another program" in str(refused.value)
    assert "SIFT_FFMPEG_PATH" in str(refused.value)
    assert len(proven) == 1, "a launcher was tried again"
    assert said == [
        ("subprocess.tool_is_a_launcher", {"program": "ffmpeg.exe", "found": "setting"})
    ]
    assert "somebody" not in str(refused.value)
    assert not out.exists()
    assert confine.readings() == {"lost": 0, "by_why": {}}


@on_windows
def test_a_launcher_may_start_its_program_where_the_job_allows_two(
    tmp_path: Path, fresh: object
) -> None:
    proof = (_launcher(tmp_path / "x"), "-h")
    held = confine.token()
    assert confine._prove(proof, 1, held, 60) is confine.Proof.LAUNCHER
    assert confine._prove(proof, 2, held, 60) is confine.Proof.CONFINED
    failing = (proof[0], "--no-such-option")
    assert confine._prove(failing, 2, held, 60) is confine.Proof.ORDINARY


@on_windows
@with_vendored
async def test_the_shipped_tools_pass_their_proof(fresh: confine._State) -> None:
    await sp.refuse_launchers(FFMPEG, FFPROBE)
    assert set(fresh.proven.values()) == {confine.Proof.CONFINED}


@pytest.mark.parametrize(
    ("named", "says"),
    [
        ("ffmpeg", "Put the real ffmpeg.exe in Sift's own vendor\\bin folder"),
        (r"C:\tools\ffprobe.exe", "Put the real ffprobe.exe where SIFT_FFPROBE_PATH says"),
    ],
)
def test_a_launchers_words_say_where_the_real_one_goes(named: str, says: str) -> None:
    words = str(sp._launcher(named))
    assert says in words and "tools" not in words.split(". ", 1)[1].split("Put")[1]
    # A row's one line shows it whole.
    assert in_one_line(words) == words == in_plain_words(words)
    assert "Put" not in str(sp._launcher("python"))


def test_a_launchers_refusal_is_known_again_inside_another_error() -> None:
    refused = sp._launcher("ffmpeg")
    assert sp.says_launcher(refused)
    assert sp.says_launcher(RuntimeError(f"No preview was made: {refused}"))
    assert not sp.says_launcher(sp.SubprocessError("ffmpeg failed: moov atom not found"))


@pytest.mark.parametrize(
    ("named", "found"),
    [("ffmpeg", "path"), ("C:/pack/vendor/bin/ffmpeg.exe", "shipped"), ("C:/x/ffmpeg", "setting")],
)
def test_the_log_says_where_a_launcher_was_found_never_its_folder(
    monkeypatch: pytest.MonkeyPatch,
    said: list[tuple[str, dict[str, object]]],
    named: str,
    found: str,
) -> None:
    monkeypatch.setattr(config, "vendor_folder", lambda: Path("C:/pack/vendor/bin"))
    confine._say_launcher(named)
    assert said == [
        ("subprocess.tool_is_a_launcher", {"program": Path(named).name, "found": found})
    ]


def test_no_tool_is_a_launcher_off_windows(monkeypatch: pytest.MonkeyPatch, fresh: object) -> None:
    monkeypatch.setattr(confine, "_api", lambda: None)
    confine.refuse_launcher("ffmpeg")


def test_a_share_is_known_as_one() -> None:
    assert confine.is_remote(Path(r"\\server\share\a.mp4"))
    assert not confine.is_remote(Path("relative.mp4"))
    assert not confine._names_a_share(r"\\.\pipe\sift")


@pytest.mark.parametrize("real", [r"\\server\share\Films", "Z:\\Films"], ids=["share", "drive"])
def test_a_local_folder_that_is_a_link_to_a_share_is_known_as_one(
    monkeypatch: pytest.MonkeyPatch, real: str
) -> None:
    """Else the output is staged in a folder the share keeps for one account alone."""
    calls = SimpleNamespace(GetDriveTypeW=lambda root: 4 if root.startswith("Z:") else 3)
    monkeypatch.setattr(confine, "_api", lambda: (calls, calls))
    linked = Path("C:/Library/Films")
    monkeypatch.setattr(confine, "real_path", lambda path: Path(real) if path == linked else path)
    assert confine.is_remote(linked / "a.mp4")
    assert not confine.is_remote(Path("C:/Library/Clips/a.mp4"))


def test_a_folder_that_cannot_be_followed_is_taken_as_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = SimpleNamespace(GetDriveTypeW=lambda _root: 3)
    monkeypatch.setattr(confine, "_api", lambda: (calls, calls))

    def refuse(path: Path) -> Path:
        raise OSError("the link leads round to itself")

    monkeypatch.setattr(confine, "real_path", refuse)
    assert not confine.is_remote(Path("C:/Library/a.mp4"))


# --- the refusals, with Windows standing in -------------------------------------------------------


class _Calls:
    """A stand-in for a Windows library: every call answers `answer`, or what `answers` names."""

    def __init__(self, answer: object = 1, **answers: object) -> None:
        self._answer = answer
        self._answers = answers
        self.called: list[str] = []

    def __getattr__(self, name: str) -> object:
        def call(*_args: object) -> object:
            self.called.append(name)
            return self._answers.get(name, self._answer)

        return call


@pytest.fixture
def fresh(monkeypatch: pytest.MonkeyPatch) -> confine._State:
    state = confine._State()
    monkeypatch.setattr(confine, "_STATE", state)
    return state


def _stand_in(monkeypatch: pytest.MonkeyPatch, kernel32: _Calls, adv: _Calls) -> None:
    monkeypatch.setattr(confine, "_api", lambda: (kernel32, adv))


@pytest.mark.parametrize(
    "refused",
    ["OpenProcessToken", "CreateRestrictedToken", "ConvertStringSidToSidW", "SetTokenInformation"],
)
@on_windows
def test_a_token_any_step_refuses_is_none(monkeypatch: pytest.MonkeyPatch, refused: str) -> None:
    _stand_in(monkeypatch, _Calls(), _Calls(**{refused: 0}))
    assert confine._make_token() is None


@on_windows
def test_a_token_that_cannot_be_made_is_said_once_and_not_asked_again(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State
) -> None:
    asked: list[int] = []
    monkeypatch.setattr(confine, "_make_token", lambda: asked.append(1))
    assert confine.token() is None and confine.token() is None
    assert asked == [1] and fresh.refused
    assert "subprocess.confinement_unavailable" in fresh.logged
    assert not confine.available()


def test_nothing_is_confined_off_windows(monkeypatch: pytest.MonkeyPatch, fresh: object) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert confine._api.__wrapped__() is None
    monkeypatch.setattr(confine, "_api", lambda: None)
    assert confine.token() is None
    assert not confine._install()
    assert not confine.set_label(Path("x"), confine.LOW_LABEL)
    assert not confine.is_remote(Path("C:/x"))


class _Info:
    dwFlags = 0
    wShowWindow = 0
    hStdInput = 1
    hStdOutput = 2
    hStdError = 0
    lpAttributeList: ClassVar[dict[str, list[int]]] = {"handle_list": [1, 2]}


@pytest.mark.parametrize(
    "refused", ["InitializeProcThreadAttributeList", "UpdateProcThreadAttribute"]
)
@on_windows
def test_a_handle_list_windows_refuses_is_an_error(
    monkeypatch: pytest.MonkeyPatch, refused: str
) -> None:
    _stand_in(monkeypatch, _Calls(**{refused: 0}), _Calls())
    with pytest.raises(OSError):
        confine._start_as(1, 1, None, "x", 0, {"A": "1"}, None, _Info())


@on_windows
def test_a_start_windows_refuses_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _stand_in(monkeypatch, _Calls(), _Calls(CreateProcessAsUserW=0))
    with pytest.raises(OSError):
        confine._start_as(1, 0, None, "x", 0, None, None, None)


@on_windows
def test_outside_the_block_a_start_is_the_standard_librarys(fresh: object) -> None:
    real = _Calls(answer=(1, 2, 3, 4))
    launcher = confine._Launcher(real)
    assert launcher.CreateProcess(None, "x", None, None, 0, 0, None, None, None) == (1, 2, 3, 4)
    assert callable(launcher.CloseHandle)
    assert real.called == ["CreateProcess"]


@on_windows
def test_the_launcher_is_put_in_once(monkeypatch: pytest.MonkeyPatch, fresh: object) -> None:
    import subprocess as stdlib

    real = getattr(stdlib._winapi, "_real", stdlib._winapi)  # type: ignore[attr-defined]
    monkeypatch.setattr(stdlib, "_winapi", confine._Launcher(real))
    assert confine._install() and confine._install()
    assert not isinstance(stdlib._winapi._real, confine._Launcher)  # type: ignore[attr-defined]


class _Proofs:
    """Stands in for `_prove`: what each start answers, and what it was asked."""

    def __init__(self, *answers: confine.Proof) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[bool, float]] = []

    def __call__(
        self, proof: Sequence[str], processes: object, held: object, seconds: float
    ) -> confine.Proof:
        self.asked.append((held is not None, seconds))
        return self.answers.pop(0)


@on_windows
def test_a_program_windows_refuses_confined_starts_unconfined_and_each_is_said(
    monkeypatch: pytest.MonkeyPatch,
    fresh: confine._State,
    said: list[tuple[str, dict[str, object]]],
) -> None:
    refusal = [FAILS, PASSES, FAILS]
    proofs = _Proofs(*refusal, *refusal)
    monkeypatch.setattr(confine, "_prove", proofs)
    fresh.answered["tool"] = 0xC0000142
    assert not confine.available(("tool", "-version"))
    assert not confine.available(("TOOL", "-version"))
    assert [confined for confined, _seconds in proofs.asked] == [True, False, True]
    assert not confine.available(("other", "-version"))
    refused = "subprocess.confinement_refused"
    assert said == [
        (refused, {"program": "tool", "answered": "0xC0000142"}),
        (refused, {"program": "other", "answered": None}),
    ]


@on_windows
@pytest.mark.parametrize(
    "answers",
    [
        [SLOW],
        [FAILS, SLOW],
        [FAILS, FAILS],
        [FAILS, PASSES, SLOW],
    ],
    ids=["slow", "own rights slow", "fails either way", "slow the second time"],
)
def test_a_proof_that_settles_nothing_keeps_the_run_confined(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State, answers: list[confine.Proof]
) -> None:
    monkeypatch.setattr(confine, "_prove", _Proofs(*answers))
    assert confine.available(("tool", "-version"))
    assert fresh.proven == {}
    assert "subprocess.confinement_unsettled" in fresh.logged


@on_windows
def test_a_program_that_failed_once_and_then_starts_confined_is_kept_so(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State
) -> None:
    monkeypatch.setattr(confine, "_prove", _Proofs(FAILS, PASSES, PASSES))
    assert confine.available(("tool", "-version"))
    assert fresh.proven == {"tool": PASSES}


@on_windows
def test_an_unsettled_program_is_asked_again_later_with_longer_to_answer(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State
) -> None:
    now = [100.0]
    monkeypatch.setattr(confine, "time", SimpleNamespace(monotonic=lambda: now[0]))
    proofs = _Proofs(*[SLOW] * 4, PASSES)
    monkeypatch.setattr(confine, "_prove", proofs)
    for _ in range(5):
        assert confine.available(("tool", "-version"))
        asked = len(proofs.asked)
        assert confine.available(("tool", "-version"))
        assert len(proofs.asked) == asked, "asked again before its time"
        now[0] += confine.ASKED_AGAIN_SECONDS
    assert [seconds for _confined, seconds in proofs.asked] == [10, 20, 40, 60, 60]
    assert fresh.proven == {"tool": PASSES}


@on_windows
def test_a_proof_that_cannot_run_fails_and_one_that_hangs_settles_nothing(
    monkeypatch: pytest.MonkeyPatch, fresh: object
) -> None:
    def refuse(*_args: object) -> object:
        raise OSError("refused")

    monkeypatch.setattr(confine, "_start_as", refuse)
    assert confine._prove(("tool",), 1, 1, 10) is confine.Proof.ORDINARY
    answered = dict(confine._STATE.answered)
    assert confine._prove(("no-such-tool-here",), 1, None, 10) is confine.Proof.ORDINARY
    assert confine._STATE.answered == answered, "Windows' answer is kept for a held token alone"
    monkeypatch.setattr(confine, "_start_as", lambda *_args: (1, 2, 3, 4))
    monkeypatch.setattr(confine, "_process_api", _Calls)
    monkeypatch.setattr(jobs, "_job_api", lambda: _Calls(CreateJobObjectW=0))
    hangs = _Calls(WaitForSingleObject=confine._WAIT_TIMEOUT)
    _stand_in(monkeypatch, hangs, _Calls())
    assert confine._prove(("tool",), 1, 1, 10) is confine.Proof.UNSETTLED
    assert "TerminateProcess" in hangs.called


@on_windows
def test_with_no_token_a_proof_out_of_time_starts_nothing_confined(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State
) -> None:
    fresh.refused = True
    monkeypatch.setattr(confine, "_prove", _Proofs(SLOW))
    assert not confine.available(("tool", "-version"))
    assert fresh.proven == {}


@on_windows
@with_vendored
async def test_a_real_tool_too_slow_to_prove_itself_still_runs_confined(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State, tmp_path: Path
) -> None:
    monkeypatch.setattr(confine, "PROOF_SECONDS", 0.0)
    out = tmp_path / "a.jpg"
    source = ["-f", "lavfi", "-i", "testsrc=size=64x64:rate=5"]
    done = await sp.run([FFMPEG, "-v", "error", *source, "-frames:v", "1", str(out)], time_limit=60)
    assert done.returncode == 0, done.stderr
    assert out.stat().st_size > 0
    assert confine.readings() == {"lost": 0, "by_why": {}}


@pytest.mark.parametrize(
    "refused", ["ConvertStringSecurityDescriptorToSecurityDescriptorW", "GetSecurityDescriptorSacl"]
)
@on_windows
def test_a_label_windows_refuses_is_false(monkeypatch: pytest.MonkeyPatch, refused: str) -> None:
    _stand_in(monkeypatch, _Calls(), _Calls(**{refused: 0}))
    assert not confine.set_label(Path("x"), confine.LOW_LABEL)


@on_windows
def test_outputs_open_only_where_they_can(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    there = tmp_path / "there.jpg"
    there.write_bytes(b"x")
    folder = tmp_path / "seq"
    folder.mkdir()
    opened = confine.open_outputs(
        [
            tmp_path / "missing" / "a.jpg",
            folder,
            folder / "a-%02d.jpg",
            folder / "b-%02d.jpg",
            there,
            tmp_path / "bad?name.jpg",
        ]
    )
    assert opened.found and opened.folders == [folder] and opened.made == []
    assert opened.labelled == [there]
    confine.close_outputs(opened)
    monkeypatch.setattr(confine, "set_label", lambda *_args: False)
    refused = confine.open_outputs([tmp_path / "new.jpg", folder / "c-%02d.jpg"])
    assert refused.labelled == [] and refused.folders == []
    assert refused.made == [tmp_path / "new.jpg"]


def test_the_runner_keeps_the_ordinary_token_for_an_output_on_a_share(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(confine, "available", lambda *_: True)
    monkeypatch.setattr(confine, "is_remote", lambda path: True)
    chosen, confining, opened = confine.prepare(["ffmpeg", "-i", "a", r"\\nas\share\b.jpg"])
    assert not confining and opened is None and chosen.confined


def test_a_run_that_lost_its_confinement_is_counted_for_the_health_answer(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State
) -> None:
    monkeypatch.setattr(confine, "_api", lambda: (_Calls(), _Calls()))
    assert confine.readings() == {"lost": 0, "by_why": {}}

    monkeypatch.setattr(confine, "available", lambda *_: True)
    monkeypatch.setattr(confine, "is_remote", lambda path: True)
    confine.prepare(["ffmpeg", "-i", "a", r"\\nas\share\b.jpg"])
    monkeypatch.setattr(confine, "available", lambda *_: False)
    confine.prepare([r"C:\Sift\bin\ffprobe.exe", "a"])
    fresh.refused = True
    confine.prepare(["ffmpeg", "-i", "a", "b.jpg"])
    confine.prepare(["yt-dlp", "--", "a"])

    assert confine.readings() == {
        "lost": 3,
        "by_why": {confine.SHARE: 1, "ffprobe.exe": 1, confine.UNAVAILABLE: 1},
    }


def test_no_confinement_is_reported_lost_where_there_is_none(
    monkeypatch: pytest.MonkeyPatch, fresh: confine._State
) -> None:
    monkeypatch.setattr(confine, "_api", lambda: None)
    confine.prepare(["ffmpeg", "-i", "a", "b.jpg"])
    assert confine.readings() is None
    assert fresh.lost == {}


def test_outputs_are_given_back_when_the_tool_never_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[object] = []
    monkeypatch.setattr(confine, "close_outputs", closed.append)
    opened = confine.Opened()
    with pytest.raises(OSError), confine.launching(opened):
        raise OSError("no such program")
    with pytest.raises(OSError), confine.launching(None):
        raise OSError("no such program")
    assert closed == [opened]


async def _by_run(argv: list[str]) -> None:
    await sp.run(argv, time_limit=60)


async def _by_capture(argv: list[str]) -> None:
    await sp.capture(argv, time_limit=60)


async def _by_keep(argv: list[str]) -> None:
    kept = await sp.keep(argv)
    await sp.end(kept)
    for pipe in (kept.stdin, kept.stdout, kept.stderr):
        if pipe is not None:
            pipe.close()


async def _by_stream(argv: list[str]) -> None:
    async for _ in sp.stream(argv, frame_bytes=8, time_limit=60):
        pass


@pytest.fixture
def output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """An output every tool started here is remembered as having been opened."""
    path = tmp_path / "written.jpg"
    real = confine.launched

    def launched(process: std.Popen[bytes], chosen: policy.Plan, _: object) -> None:
        real(process, chosen, confine.Opened(labelled=[path]))

    monkeypatch.setattr(confine, "launched", launched)
    return path


@pytest.mark.integration
@pytest.mark.parametrize("way", [_by_run, _by_capture, _by_keep, _by_stream])
async def test_an_output_is_closed_again_off_the_loop(
    monkeypatch: pytest.MonkeyPatch,
    output: Path,
    way: Callable[[list[str]], Awaitable[None]],
) -> None:
    """Setting a file's label waits on its disk, and every request waits on the loop."""
    closed: list[tuple[Path, int]] = []

    def labelled(path: Path, _sddl: str, _information: int) -> bool:
        closed.append((path, threading.get_ident()))
        return True

    monkeypatch.setattr(confine, "_set_security", labelled)
    await way([sys.executable, "-c", "print('1234567')"])
    assert [path for path, _ in closed] == [output], "closed before the caller goes on, once"
    assert threading.get_ident() not in [thread for _, thread in closed]


@pytest.mark.integration
@pytest.mark.parametrize("way", [_by_run, _by_capture])
async def test_a_cancelled_run_still_closes_its_output(
    monkeypatch: pytest.MonkeyPatch,
    output: Path,
    way: Callable[[list[str]], Awaitable[None]],
) -> None:
    """Cancelled while the label is being set: the caller hears of it once the output is closed."""
    closing, go_on = threading.Event(), threading.Event()
    closed: list[Path] = []

    def labelled(path: Path, _sddl: str, _information: int) -> bool:
        closing.set()
        go_on.wait(HELD_SECONDS)
        closed.append(path)
        return True

    monkeypatch.setattr(confine, "_set_security", labelled)
    running = asyncio.ensure_future(way([sys.executable, "-c", "print('done')"]))
    try:
        await until(closing.is_set, "the output to be closed")
        running.cancel()
        await asyncio.sleep(0)
        assert not running.done(), "the caller went on while its output was still open"
    finally:
        go_on.set()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert closed == [output]


def test_said_once_is_said_once(fresh: confine._State) -> None:
    confine.log_once("subprocess.test_event")
    confine.log_once("subprocess.test_event")
    assert fresh.logged == {"subprocess.test_event"}


# --- a folder whose files may be changed but whose rights may not --------------------------------------


def _rights(path: Path) -> list[str]:
    """Who may do what with `path`, as `icacls` lists it, without its name or its integrity label
    (an output kept is labelled medium, which is what an unlabelled file reads as)."""
    listed = std.run(
        [r"C:\Windows\System32\icacls.exe", str(path)], capture_output=True, text=True, timeout=60
    )
    assert listed.returncode == 0, listed.stdout
    lines = [line.strip() for line in listed.stdout.splitlines()[:-1] if line.strip()]
    listed_rights = [lines[0].removeprefix(str(path)).strip(), *lines[1:]]
    return [line for line in listed_rights if not line.startswith("Mandatory")]


async def _clip(tmp_path: Path) -> Path:
    source = tmp_path / "in.mp4"
    await sp.run(
        [
            *(FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5"),
            *("-t", "1", "-pix_fmt", "yuv420p", str(source)),
        ],
        time_limit=60,
        confined=False,
    )
    return source


@on_windows
@with_vendored
async def test_a_folder_sift_may_change_but_not_label_still_gets_its_outputs(
    tmp_path: Path, modify_only: Path, fresh: confine._State
) -> None:
    source = await _clip(tmp_path)
    still = modify_only / "still.jpg"
    assert not confine.set_label(modify_only / "x", confine.LOW_LABEL)

    done = await sp.run(
        [FFMPEG, "-v", "error", "-i", str(source), "-frames:v", "1", str(still)], time_limit=60
    )
    assert done.returncode == 0, done.stderr
    assert still.stat().st_size > 0
    frames = modify_only / "frames"
    frames.mkdir()
    done = await sp.run(
        [FFMPEG, "-v", "error", "-i", str(source), str(frames / "f-%03d.jpg")], time_limit=60
    )
    assert done.returncode == 0, done.stderr
    assert len(list(frames.glob("f-*.jpg"))) == 5
    # Confined throughout, and nothing of the staging left behind or open to a low writer.
    assert fresh.lost == {}
    assert not list(modify_only.glob(f"{confine.STAGE_PREFIX}*"))
    assert not list(frames.glob(f"{confine.STAGE_PREFIX}*"))
    assert not _can_write_low(still)
    assert not _can_write_low(frames / "f-001.jpg")
    # Each takes its folder's rights, as a file made there does: open to every user who may read.
    with (modify_only / "made.jpg").open("w"), (frames / "made.jpg").open("w"):
        pass
    assert _rights(still) == _rights(modify_only / "made.jpg")
    assert _rights(frames / "f-001.jpg") == _rights(frames / "made.jpg")
    assert any("S-1-5-32-545" in line or "BUILTIN" in line for line in _rights(still))


@on_windows
@with_vendored
async def test_a_failed_tool_in_such_a_folder_leaves_nothing(
    tmp_path: Path, modify_only: Path
) -> None:
    out = modify_only / "never.jpg"
    done = await sp.run(
        [FFMPEG, "-v", "error", "-i", str(tmp_path / "gone.mp4"), str(out)], time_limit=60
    )
    assert done.returncode != 0
    assert list(modify_only.iterdir()) == []


@on_windows
def test_where_no_folder_can_be_staged_the_run_is_as_before_and_counted(
    monkeypatch: pytest.MonkeyPatch, modify_only: Path, fresh: confine._State
) -> None:
    import tempfile

    def refused(**_kwargs: object) -> str:
        raise PermissionError("no")

    monkeypatch.setattr(confine, "available", lambda *_: True)
    monkeypatch.setattr(tempfile, "mkdtemp", refused)
    out = modify_only / "a.jpg"
    chosen, confining, opened = confine.prepare(["ffmpeg", "-i", "a", str(out)])
    assert confining and opened is not None and str(out) in chosen.argv
    assert opened.staged == [] and fresh.lost == {confine.UNLABELLED: 1}
    confine.close_outputs(opened)


@on_windows
def test_an_output_the_arguments_do_not_name_is_not_staged(
    monkeypatch: pytest.MonkeyPatch, modify_only: Path, fresh: confine._State
) -> None:
    monkeypatch.setattr(confine, "available", lambda *_: True)
    out = modify_only / "b.jpg"
    frames = modify_only / "f-%02d.png"
    _, confining, opened = confine.prepare(
        [sys.executable, "-c", "pass"], confined=True, writes=[out, frames]
    )
    assert confining and opened is not None and opened.instead == {}
    assert not list(modify_only.glob(f"{confine.STAGE_PREFIX}*"))
    assert fresh.lost == {confine.UNLABELLED: 2}
    confine.close_outputs(opened)


@on_windows
def test_a_staged_output_is_moved_into_place_whole(modify_only: Path) -> None:
    out = modify_only / "c.jpg"
    out.write_bytes(b"old")
    opened = confine.open_outputs([out, modify_only / "s-%02d.jpg"])
    assert opened.found and [real for _, real in opened.staged] == [out, modify_only]
    staged = opened.instead[out]
    staged.write_bytes(b"new")
    (opened.instead[modify_only / "s-%02d.jpg"].parent / "s-01.jpg").write_bytes(b"one")
    confine.close_outputs(opened)
    assert out.read_bytes() == b"new" and (modify_only / "s-01.jpg").read_bytes() == b"one"
    assert sorted(one.name for one in modify_only.iterdir()) == ["c.jpg", "s-01.jpg"]


@with_vendored
async def test_a_kept_tool_is_fed_and_read_until_it_is_ended() -> None:
    process = await sp.keep(
        [
            *(FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "data", "-i", "pipe:0"),
            *("-map", "0", "-c", "copy", "-f", "data", "pipe:1"),
        ]
    )
    assert process.stdin is not None and process.stdout is not None
    await sp.end(process)
    assert process.poll() is not None


@on_windows
@with_vendored
async def test_an_output_that_cannot_take_its_folders_rights_is_kept_and_counted(
    tmp_path: Path, modify_only: Path, fresh: confine._State, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(confine, "inherit_rights", lambda _path: False)
    source = await _clip(tmp_path)
    still = modify_only / "still.jpg"
    done = await sp.run(
        [FFMPEG, "-v", "error", "-i", str(source), "-frames:v", "1", str(still)], time_limit=60
    )
    assert done.returncode == 0, done.stderr
    assert still.stat().st_size > 0
    assert fresh.lost == {confine.UNINHERITED: 1}


def test_rights_are_not_handed_down_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(confine, "_api", lambda: None)
    assert not confine.inherit_rights(Path("x"))


# --- a file for the account Sift runs as, and nobody else ----------------------------------------


@on_windows
def test_a_file_is_closed_to_every_account_but_the_one_sift_runs_as(tmp_path: Path) -> None:
    kept = tmp_path / "kept.txt"
    kept.write_text("for one account", encoding="utf-8")

    assert confine.only_this_account(kept)

    listed = std.run(
        [r"C:\Windows\System32\icacls.exe", str(kept)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout.replace(str(kept), "", 1)
    granted = [line.strip() for line in listed.splitlines() if ":(" in line]
    # One entry, the whole of it, and none handed down by the folder.
    assert len(granted) == 1 and granted[0].endswith(":(F)")
    assert kept.read_text(encoding="utf-8") == "for one account"


def test_no_file_is_closed_to_other_accounts_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(confine, "_api", lambda: None)
    assert not confine.only_this_account(Path("x"))


class _NoToken:
    """The two libraries, where the process's own token will not open or will not say whose it is."""

    def __init__(self, opens: int) -> None:
        self._opens = opens
        self.closed = 0

    def GetCurrentProcess(self) -> int:
        return 1

    def OpenProcessToken(self, *_args: object) -> int:
        return self._opens

    def GetTokenInformation(self, *_args: object) -> int:
        return 0

    def CloseHandle(self, _handle: object) -> int:
        self.closed += 1
        return 1


@on_windows
@pytest.mark.parametrize("opens", [0, 1])
def test_an_account_that_cannot_be_named_closes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opens: int
) -> None:
    system = _NoToken(opens)
    confine._own_account.cache_clear()
    monkeypatch.setattr(confine, "_api", lambda: (system, system))
    try:
        assert not confine.only_this_account(tmp_path / "kept.txt")
    finally:
        confine._own_account.cache_clear()
    assert system.closed == opens
