# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests.gates import vocabulary

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]

_ENTRIES = {entry["name"]: entry for entry in vocabulary.banned_everywhere()}

RETIRED_USERNAME_NAMES: str = _ENTRIES["retired username names"]["pattern"]

RETIRED_STORAGE_NAMES: str = _ENTRIES["retired storage names"]["pattern"]

BANNED: dict[str, str] = {entry["pattern"]: entry["instead"] for entry in _ENTRIES.values()}

EXEMPT: tuple[tuple[str, str], ...] = (
    (r"""assert '"platform"' not in""", "a gate reading that the retired word is gone"),
    (r"platforms=", "the query language's older key, read for links that still carry it"),
    (
        r"sys\.platform|platform\.(system|machine|node|processor|architecture|release|uname|version"
        r"|python_\w+|freedesktop\w*)|platformdirs|process\.platform|navigator\.platform"
        r"|^\s*import platform\b|--python-platform|PLATFORM = \"x86_64"
        r"|setattr\((?:\w+\.)?sys, \"platform\"",
        "the operating system",
    ),
    (
        r"\bplatform(s)?\b(?=[^\n]*\b(Windows|POSIX|win32|Linux|macOS|Electron|operating system"
        r"|ships on|junction|symlink|chmod|ffmpeg)\b)|(?<=\bthe )platform(?=[^\n]*\bSift ships\b)",
        "a sentence about the operating system",
    ),
    (
        r"Platform Connection(?=[^\n]*\b(then try|cookies now)\b)|`platform` is read as `site`"
        r'|said == "platform"|"subject": "platform"|^_THE_OLD_WORD = "platform"$',
        "the retired word, read once to be rewritten to Site",
    ),
    (
        r"""\bvis_\w*(platforms?|accounts?)\w*\b|/platforms\b|['\"`]platforms['\"`]|\bplatforms:"""
        r"|\bmovedAddress\b",
        "a name something written under the old word still has to be found by",
    ),
    (
        r"""==\s*["']platform["']|\.get\(\s*["']platform["']\s*\)|["']platform["']\s*:\s*["']""",
        "a stored payload read back, which can say either word",
    ),
    (
        r"""docker\.sock|/var/run/docker|DOCKER_HOST|["']docker["' ]|["']docker-compose["']""",
        "a guard that refuses a container runtime by name",
    ),
)

SCOPED_TO: dict[str, tuple[str, ...]] = {
    entry["pattern"]: tuple(entry["scope"]) for entry in _ENTRIES.values() if entry["scope"]
}

ALLOWED_PHRASES: tuple[str, ...] = (
    "Platforms became Sites",
    "was a Platform",
    "maps `platform` to Site",
    "`platforms` was that name",
    "rather than to `platforms`",
    "the old spelling",
    "/api/platformsomething",
    "/platformsish",
    "the old word",
    "until 0.1.153",
    "before 0.1.153",
    "says `platform`",
    "said `platform`",
    "spelled `platform`",
    "held `platform`",
    "holds `platform`",
)

ABOUT_THE_MACHINE: dict[str, str] = {
    "src/sift/kernel/config.py": "where the settings file goes on each machine",
    "src/sift/kernel/content/mounts.py": "reading the machine's mount table",
    "src/sift/kernel/hardware.py": "what the processor and the memory call themselves",
    "src/sift/kernel/paths.py": "how each machine spells an absolute path",
    "src/sift/kernel/ports.py": "how each machine reports a port already in use",
    "src/sift/kernel/subprocess.py": "which priority tools the machine has",
    "src/sift/kernel/tests/test_config.py": "the same, tested on both",
    "src/sift/kernel/tests/test_ingress.py": "a FIFO, which one machine does not have",
    "src/sift/kernel/tests/test_library.py": "junctions and permission bits",
    "src/sift/kernel/tests/test_log.py": "how each machine spells a home directory",
    "src/sift/kernel/tests/test_paths.py": "the same rule proved on both",
    "src/sift/kernel/tests/test_ports.py": "the arm the shipping machine never runs",
    "src/sift/kernel/tests/test_content.py": "a skip that names the machine",
    "src/sift/kernel/tests/test_content_derivatives.py": "a skip that names the machine",
    "src/sift/slices/library_roots/browse.py": "drive letters",
    "src/sift/slices/library_roots/watcher.py": "whose change notifications can be used",
    "src/sift/slices/library_roots/tests/test_browse.py": "the same, with the machine faked",
    "src/sift/slices/library_roots/tests/test_jobs.py": "junctions and unreadable folders",
    "src/sift/slices/library_roots/tests/test_native_watch.py": "one machine's own watch",
    "src/sift/slices/library_roots/tests/test_quarantine.py": "permission bits",
    "src/sift/slices/library_roots/tests/test_watcher.py": "polling against native watching",
    "src/sift/slices/organize/tests/test_edges.py": "permission bits",
    "src/sift/slices/organize/tests/test_organize.py": "path separators",
    "src/sift/slices/player/tests/test_stream.py": "the process listing, which differs",
    "src/sift/slices/update_notify/service.py": "which kind of update this machine takes",
    "src/sift/slices/update_notify/tests/test_service.py": "the same",
    "src/sift/testing/tools.py": "planting a stand-in binary on either machine",
    "src/sift/slices/backup/tests/test_restore.py": "one guarantee proved on POSIX only",
    "tests/gates/__init__.py": "which gates a machine can run",
    "tests/gates/test_gates.py": "the same",
    "tests/gates/test_no_browser_stepper_arrows.py": "the number-box arrows the BROWSER draws",
}

EXEMPT_FILES: tuple[str, ...] = (
    "src/sift/kernel/access/schema.py",
    "src/sift/kernel/migrations.py",
    "src/sift/kernel/content/schema.py",
    "src/sift/slices/download/schema.py",
    "src/sift/slices/faces/schema.py",
    "src/sift/slices/search/schema.py",
    "src/sift/slices/stash_boxes/schema.py",
    "src/sift/slices/suggestions/schema.py",
    "src/sift/slices/download/tests/test_schema.py",
    "src/sift/slices/stash_boxes/tests/test_schema.py",
    "src/sift/slices/player/schema.py",
    "src/sift/slices/settings_hub/schema.py",
    "src/sift/slices/watermarks/schema.py",
    "src/sift/slices/workbench/schema.py",
    "src/sift/kernel/tests/test_content_stamps.py",
)

ALLOWED = (
    Path(__file__).name,
    "test_one_word_per_thing.py",
    "vocabulary.test.ts",
    "vocabulary.json",
    "ScreenWords.yml",
)

SUFFIXES = (".py", ".ts", ".svelte", ".css", ".md", ".sh", ".json", ".yml", ".yaml", ".toml")

GENERATED = ("frontend/src/lib/api/schema.d.ts", "frontend/openapi.json", "src/sift/web/")


def _tracked() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, encoding="utf-8", check=True
    )
    return [REPO / name for name in listed.stdout.split("\0") if name]


_EXEMPT = tuple((re.compile(pattern), reason) for pattern, reason in EXEMPT)


def deliberate(line: str) -> bool:
    return any(phrase in line for phrase in ALLOWED_PHRASES)


def excused(line: str) -> str | None:
    for pattern, reason in _EXEMPT:
        if pattern.search(line):
            return reason
    return None


@pytest.mark.parametrize("word", sorted(BANNED))
def test_a_banned_word_appears_nowhere(word: str) -> None:
    pattern = re.compile(word, re.IGNORECASE)
    offences: list[str] = []
    for path in _tracked():
        if path.suffix not in SUFFIXES or path.name in ALLOWED:
            continue
        where = path.relative_to(REPO).as_posix()
        if where.startswith(GENERATED) or where in EXEMPT_FILES:
            continue
        if where in ABOUT_THE_MACHINE:
            continue
        scope = SCOPED_TO.get(word)
        if scope is not None and not where.startswith(scope):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(text.split("\n"), 1):
            if pattern.search(line) and not excused(line) and not deliberate(line):
                offences.append(f"{where}:{number}  {line.strip()[:90]}")

    assert not offences, (
        f'"{word}" is not a word this repository uses. Write {BANNED[word]} instead.\n\n'
        + "\n".join(f"  {one}" for one in offences[:40])
        + (f"\n  ... and {len(offences) - 40} more" if len(offences) > 40 else "")
    )


def test_the_gate_can_actually_find_the_word() -> None:
    pattern = re.compile("catalogue", re.IGNORECASE)
    assert pattern.search("asking the catalogues about it")
    assert pattern.search("One Catalogue's answer")
    assert not pattern.search("Sift's own catalog of media")


def test_the_old_word_for_a_site_is_caught_in_prose_and_in_a_name() -> None:
    pattern = re.compile("platform", re.IGNORECASE)
    for line in (
        "    #: The Platform a file came from, drawn as a chip.",
        "    async def list_platforms(self) -> list[Platform]:",
        "\t<h1>Platforms</h1>",
    ):
        assert pattern.search(line) and not excused(line), line


def test_the_retired_delivery_is_caught_and_its_guards_are_not() -> None:
    pattern = re.compile(_ENTRIES["docker"]["pattern"], re.IGNORECASE)
    for line in (
        '"If you are running in Docker, check that this path is mounted and that the "',
        "'This is usually an older copy of Sift still running in Docker. Stop that, then ' +",
        "# Sift now ships two ways: a Docker image, where every path is a mount somebody chose,",
    ):
        assert pattern.search(line) and not excused(line), line
    for line in (
        '        assert "docker.sock" not in text, path',
        '    runtimes = ("docker ", "docker-compose", "podman", "nerdctl", "systemctl", "kubectl")',
    ):
        assert excused(line), line


def test_the_two_places_the_word_survives_are_each_proved() -> None:
    for line in (
        '    _WINDOWS = sys.platform == "win32"',
        "    if (process.platform === 'darwin') return;",
        '# `sys.platform == "win32"` and then calls the other platform\'s branch unreachable',
        '    "vis_acl_grants_insert_platform",',
        '    (API_PREFIX + "/platforms", API_PREFIX + "/sites"),',
        "    platforms: 'sites',",
        "    const now = movedAddress('platforms');",
    ):
        assert excused(line), line
    for line in (
        '    "SELECT id FROM platforms WHERE name = ?"',
        "  LEFT JOIN platforms pl ON pl.id = ac.platform_id",
        '        _own_tags("platform_tags", "platform_id", "pl"),',
    ):
        assert not excused(line), line


def test_the_retired_username_names_are_caught_and_their_heirs_are_not() -> None:
    pattern = re.compile(RETIRED_USERNAME_NAMES, re.IGNORECASE)
    for line in (
        "from sift.slices.people.models import AccountWrite, PersonWrite",
        "    board.register(people.HandleQueue(part, access))",
        "\ttype Row = components['schemas']['AccountView'];",
        "    href=handle_opens(account.id, account.person_id)",
    ):
        assert pattern.search(line) and not excused(line), line
    for line in (
        "from sift.slices.people.models import UsernameWrite, PersonWrite",
        "    found: UsernameSuggestion | None",
        "\ttype Row = components['schemas']['UsernameView'];",
        "    href=username_opens(one.id, one.person_id)",
    ):
        assert not pattern.search(line), line


def test_bringing_files_in_is_importing_them() -> None:
    pattern = re.compile(_ENTRIES["bring in"]["pattern"], re.IGNORECASE)
    for line in (
        'raise StashRefused("A Stash library is already being brought in.")',
        '    f"Brought in {tally.scenes_matched:,} of {tally.scenes:,} files and "',
        '"""What a Stash run could not bring in yet, kept until the file it belongs to arrives.',
        '// running scan does not read as "bringing in files".',
        "#: brings in thousands and only the surfaces that draw files care",
    ):
        assert pattern.search(line) and not excused(line), line
    for line in (
        'raise StashRefused("A Stash library is already being imported.")',
        "Imported 2 of 3 files.",
        "bringing into view the row that failed",
        "async function bringIn() {",
    ):
        assert not pattern.search(line), line


def test_the_retired_storage_names_are_caught_and_english_is_not() -> None:
    pattern = re.compile(RETIRED_STORAGE_NAMES, re.IGNORECASE)
    for line in (
        '    "SELECT id FROM accounts WHERE site_id = ? AND handle = ?"',
        '            "INSERT INTO asset_accounts (asset_id, account_id) VALUES (?, ?)",',
        "        seed_guest_account(db_path, A_GUEST_ACCOUNT)",
        "class ShareableAccountResponse(Wire):",
        '    ("GET", "/api/auth/users"): Case(Policy.ADMIN, response=AccountResponse),',
        "            site_user_id=where.number,",
        "        actor=Actor.user(one.id), made=Made(for_account=one.id)",
    ):
        assert pattern.search(line) and not excused(line), line
    for line in (
        "    # A face group somebody has already named accounts for this folder.",
        "    _A_HANDLE: Any = 1",
        "    emitter._whandle = _A_HANDLE",
        "    '\"The same escape by the redirection an ordinary Windows account can make.'",
        '    "SELECT id FROM usernames WHERE site_id = ? AND name = ?"',
        "class ShareableUserResponse(Wire):",
    ):
        assert not pattern.search(line), line
    assert excused('    "vis_asset_accounts_insert_before",')
