# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.secrets import open_secret, seal_secret
from sift.slices.auth import AuthService, MasterKeyStore, admin_cli
from sift.slices.auth.admin_cli import (
    ResetError,
    _confirm,
    _prompt_new_password,
    _resolve_username,
    reset_password,
)
from sift.slices.auth.crypto import (
    WrappedKey,
    unwrap_master_key,
)
from sift.slices.auth.passwords import PasswordPolicyError
from sift.slices.auth.tests.conftest import PASSWORD, PASSWORD_TWO
from sift.testing.auth import user_of_session

pytestmark = pytest.mark.integration


async def _wrapped(db: Database) -> WrappedKey:
    row = await db.fetch_one("SELECT mk_wrapped, mk_nonce, mk_kdf_salt FROM users LIMIT 1")
    assert row is not None
    return WrappedKey(row["mk_wrapped"], row["mk_nonce"], row["mk_kdf_salt"])


async def test_reset_sets_a_new_password_and_a_new_key(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    old_master_key = master_keys.get(result.user_id)
    assert old_master_key is not None
    old_wrapped = await _wrapped(auth_db)

    await reset_password(auth_db, "kate", PASSWORD_TWO)

    assert (await service.login("kate", PASSWORD_TWO)).role == "admin"
    from sift.slices.auth.errors import InvalidCredentials

    with pytest.raises(InvalidCredentials):
        await service.login("kate", PASSWORD)

    new_wrapped = await _wrapped(auth_db)
    assert new_wrapped.ciphertext != old_wrapped.ciphertext
    reopened = unwrap_master_key(new_wrapped, PASSWORD_TWO)
    assert reopened is not None and reopened != old_master_key


async def test_reset_re_enables_a_disabled_account(service: AuthService, auth_db: Database) -> None:
    from sift.slices.auth.errors import InvalidCredentials

    await service.create_first_admin("kate", PASSWORD)
    await auth_db.execute("UPDATE users SET disabled = 1 WHERE username = 'kate'")
    with pytest.raises(InvalidCredentials):
        await service.login("kate", PASSWORD)

    await reset_password(auth_db, "kate", PASSWORD_TWO)

    assert (await service.login("kate", PASSWORD_TWO)).role == "admin"


async def test_reset_discards_old_secrets_but_keeps_everything_else(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    old_master_key = master_keys.get(result.user_id)
    assert old_master_key is not None

    sealed, nonce = seal_secret(old_master_key, b"a-saved-login")
    await auth_db.execute(
        "CREATE TABLE IF NOT EXISTS secrets (id TEXT PRIMARY KEY, ciphertext BLOB NOT NULL,"
        " nonce BLOB NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)"
    )
    await auth_db.execute(
        "INSERT INTO secrets (id, ciphertext, nonce, created_at, updated_at)"
        " VALUES ('S', ?, ?, 1700000000, 1700000000)",
        (sealed, nonce),
    )
    await auth_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES ('T', 'holiday', 1700000000)"
    )

    await reset_password(auth_db, "kate", PASSWORD_TWO)

    assert await auth_db.fetch_all("SELECT id FROM secrets") == []

    new_key = unwrap_master_key(await _wrapped(auth_db), PASSWORD_TWO)
    assert new_key is not None
    assert open_secret(old_master_key, sealed, nonce) == b"a-saved-login"
    assert open_secret(new_key, sealed, nonce) is None

    tag = await auth_db.fetch_one("SELECT name FROM tags WHERE id = 'T'")
    assert tag is not None and tag["name"] == "holiday"


async def test_reset_forgets_the_sign_in_codes_sealed_under_the_lost_password(
    service: AuthService, auth_db: Database
) -> None:
    kate = (await service.create_first_admin("kate", PASSWORD)).user_id
    await auth_db.execute(
        "INSERT INTO sign_in_codes (user_id, secret, nonce, salt, confirmed_at)"
        " VALUES (?, x'01', x'02', x'03', 1700000000)",
        (kate,),
    )
    await auth_db.execute("INSERT INTO backup_codes (user_id, code_hash) VALUES (?, 'h')", (kate,))
    assert (await service.codes.state(kate)).on

    await reset_password(auth_db, "kate", PASSWORD_TWO)

    assert not (await service.codes.state(kate)).on
    assert await auth_db.fetch_all("SELECT 1 FROM backup_codes") == []


async def test_reset_revokes_existing_sessions(service: AuthService, auth_db: Database) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    assert await user_of_session(service, result.session_token) is not None
    await reset_password(auth_db, "kate", PASSWORD_TWO)
    assert await user_of_session(service, result.session_token) is None


async def test_reset_refuses_an_unknown_account(service: AuthService, auth_db: Database) -> None:
    await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(ResetError, match="no user called 'someone-else'"):
        await reset_password(auth_db, "someone-else", PASSWORD_TWO)


async def test_reset_enforces_the_password_policy(service: AuthService, auth_db: Database) -> None:
    await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(PasswordPolicyError):
        await reset_password(auth_db, "kate", "weak")


async def test_reset_works_on_an_install_that_has_never_downloaded_anything(
    service: AuthService, auth_db: Database
) -> None:
    await service.create_first_admin("kate", PASSWORD)
    await auth_db.execute("DROP TABLE IF EXISTS secrets")

    await reset_password(auth_db, "kate", PASSWORD_TWO)

    assert (await service.login("kate", PASSWORD_TWO)).role == "admin"


async def test_a_named_account_is_taken_as_given(service: AuthService, auth_db: Database) -> None:
    await service.create_first_admin("kate", PASSWORD)
    assert await _resolve_username(auth_db, "someone") == "someone"


async def test_the_only_admin_is_found_without_being_named(
    service: AuthService, auth_db: Database
) -> None:
    await service.create_first_admin("kate", PASSWORD)
    assert await _resolve_username(auth_db, None) is not None
    assert await _resolve_username(auth_db, None) == "kate"


async def test_an_install_with_no_accounts_is_told_to_open_a_browser(auth_db: Database) -> None:
    with pytest.raises(ResetError, match="no users yet"):
        await _resolve_username(auth_db, None)


async def test_several_admins_must_be_told_apart(service: AuthService, auth_db: Database) -> None:
    await service.create_first_admin("kate", PASSWORD)
    await auth_db.execute(
        """
        INSERT INTO users (id, username, role, password_hash, mk_wrapped, mk_nonce, mk_kdf_salt,
                           created_at)
        SELECT '01HX0000000000000000000ADM', 'sam', 'admin', password_hash, mk_wrapped, mk_nonce,
               mk_kdf_salt, created_at
          FROM users LIMIT 1
        """
    )

    with pytest.raises(ResetError, match="more than one admin") as raised:
        await _resolve_username(auth_db, None)

    assert "kate" in str(raised.value) and "sam" in str(raised.value)


def test_the_warning_says_what_is_lost_before_anything_happens(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda *_: "reset")

    assert _confirm("kate") is True

    said = capsys.readouterr().out
    assert "kate" in said
    assert "saved cookies, keys and tunnels will be lost" in said


def test_anything_other_than_the_word_cancels(monkeypatch: pytest.MonkeyPatch) -> None:
    for answer in ("", "y", "yes", "RESET", "reset it"):
        monkeypatch.setattr("builtins.input", lambda *_, a=answer: a)
        assert _confirm("kate") is False


def test_the_word_is_read_past_surrounding_space(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda *_: "  reset\n")
    assert _confirm("kate") is True


def test_the_new_password_is_asked_for_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter([PASSWORD_TWO, PASSWORD_TWO])
    monkeypatch.setattr("getpass.getpass", lambda *_: next(answers))
    assert _prompt_new_password() == PASSWORD_TWO


def test_two_different_passwords_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter([PASSWORD_TWO, PASSWORD_TWO + "x"])
    monkeypatch.setattr("getpass.getpass", lambda *_: next(answers))
    with pytest.raises(ResetError, match="didn't match"):
        _prompt_new_password()


class _Lent:
    def __init__(self, database: Database) -> None:
        self._database = database
        self.closed = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._database, name)

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        self.closed += 1


@pytest.fixture
def at_the_console(
    monkeypatch: pytest.MonkeyPatch, auth_db: Database, tmp_path: Path
) -> Callable[..., _Lent]:

    def _drive(*, answer: str, password: str = PASSWORD_TWO) -> _Lent:
        lent = _Lent(auth_db)
        monkeypatch.setattr(admin_cli, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
        monkeypatch.setattr(admin_cli, "check_sqlite_capabilities", lambda **_: None)
        monkeypatch.setattr(
            "sift.slices.auth.admin_cli.Database.for_data_dir",
            classmethod(lambda cls, _: lent),
        )
        monkeypatch.setattr("builtins.input", lambda *_: answer)
        monkeypatch.setattr("getpass.getpass", lambda *_: password)
        return lent

    return _drive


async def test_the_console_run_resets_the_only_admin(
    at_the_console: Callable[..., _Lent],
    service: AuthService,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await service.create_first_admin("kate", PASSWORD)
    at_the_console(answer="reset")

    await admin_cli._run(None)

    assert (await service.login("kate", PASSWORD_TWO)).role == "admin"
    said = capsys.readouterr().out
    assert "kate" in said and "signed out" in said


async def test_saying_no_changes_nothing(
    at_the_console: Callable[..., _Lent],
    service: AuthService,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await service.create_first_admin("kate", PASSWORD)
    at_the_console(answer="no")

    await admin_cli._run(None)

    assert (await service.login("kate", PASSWORD)).role == "admin"
    assert "Canceled" in capsys.readouterr().out


async def test_the_account_can_be_named_on_the_command_line(
    at_the_console: Callable[..., _Lent], service: AuthService
) -> None:
    await service.create_first_admin("kate", PASSWORD)
    at_the_console(answer="reset")

    await admin_cli._run("kate")

    assert (await service.login("kate", PASSWORD_TWO)).role == "admin"


async def test_the_database_is_closed_even_when_the_reset_fails(
    at_the_console: Callable[..., _Lent],
    service: AuthService,
) -> None:
    await service.create_first_admin("kate", PASSWORD)
    lent = at_the_console(answer="reset")

    with pytest.raises(ResetError):
        await admin_cli._run("nobody")

    assert lent.closed == 1


def test_a_problem_ends_the_command_with_a_message_rather_than_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    async def refuse(_: str | None) -> None:
        raise ResetError("there is no user called 'nobody'")

    monkeypatch.setattr(admin_cli, "_run", refuse)
    monkeypatch.setattr(sys, "argv", ["sift-admin", "reset-password", "--username", "nobody"])

    with pytest.raises(SystemExit) as raised:
        admin_cli.main()

    assert "nobody" in str(raised.value)


def test_a_weak_password_comes_back_the_same_way(monkeypatch: pytest.MonkeyPatch) -> None:

    async def refuse(_: str | None) -> None:
        raise PasswordPolicyError("that password is too short")

    monkeypatch.setattr(admin_cli, "_run", refuse)
    monkeypatch.setattr(sys, "argv", ["sift-admin", "reset-password"])

    with pytest.raises(SystemExit) as raised:
        admin_cli.main()

    assert "too short" in str(raised.value)


def test_the_username_reaches_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str | None] = []

    async def record(username: str | None) -> None:
        asked.append(username)

    monkeypatch.setattr(admin_cli, "_run", record)

    monkeypatch.setattr(sys, "argv", ["sift-admin", "reset-password", "--username", "sam"])
    admin_cli.main()
    monkeypatch.setattr(sys, "argv", ["sift-admin", "reset-password"])
    admin_cli.main()

    assert asked == ["sam", None]


def test_the_command_needs_to_be_told_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["sift-admin"])
    with pytest.raises(SystemExit):
        admin_cli.main()


async def test_resetting_a_guest_keeps_the_saved_logins_and_gives_no_key(
    service: AuthService, auth_db: Database
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    await service.create_guest(Viewer(admin.user_id, Role.ADMIN), "visitor", PASSWORD)
    await auth_db.execute(
        "CREATE TABLE IF NOT EXISTS secrets (id TEXT PRIMARY KEY, ciphertext BLOB NOT NULL,"
        " nonce BLOB NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)"
    )
    await auth_db.execute(
        "INSERT INTO secrets (id, ciphertext, nonce, created_at, updated_at)"
        " VALUES ('S', x'00', x'00', 1700000000, 1700000000)"
    )

    await reset_password(auth_db, "visitor", PASSWORD_TWO)

    assert [row["id"] for row in await auth_db.fetch_all("SELECT id FROM secrets")] == ["S"]
    guest = await auth_db.fetch_one("SELECT mk_wrapped FROM users WHERE username = 'visitor'")
    assert guest is not None and guest["mk_wrapped"] is None
    assert (await service.login("visitor", PASSWORD_TWO)).role == "guest"
