# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shapes that cross the wire; password policy lives once, in the service."""

from __future__ import annotations

from pydantic import Field

from sift.kernel.when import zone_name
from sift.kernel.wire import Wire

# The NOCASE column folds case, so "Kate" and "kate" are one user.
_Username = Field(min_length=1, max_length=64)
_Password = Field(min_length=1, max_length=1024)
_Pin = Field(min_length=1, max_length=32)


class SetupRequest(Wire):
    username: str = _Username
    password: str = _Password


class LoginRequest(Wire):
    username: str = _Username
    password: str = _Password
    #: Six digits from an authenticator app, or a backup code, where one is asked for.
    code: str | None = Field(default=None, max_length=32)


class AgainRequest(Wire):
    """The caller's own password, given again on a live session."""

    password: str = _Password


class AgainState(Wire):
    """When the password was last given on the caller's session, by this server's own clock, so the
    desktop app can tell a change asked just after it from one asked long after."""

    admin: bool
    proved_at: int
    seconds_ago: int


class MasterKeyChanged(Wire):
    """What changing the master key did."""

    #: Saved secrets sealed again under the new key.
    sealed: int
    #: Saved secrets the old key did not open, left as they were.
    unreadable: int


class CodesResponse(Wire):
    on: bool
    backup_codes_left: int


class CodeOfferResponse(Wire):
    """What an authenticator app scans, and the same to type by hand."""

    address: str
    typed: str


class CodesTurnOnRequest(Wire):
    password: str = _Password
    code: str = Field(min_length=1, max_length=32)


class BackupCodesResponse(Wire):
    """The only clear copy of the backup codes."""

    codes: list[str]


class SignedInResponse(Wire):
    """One place the caller is signed in."""

    id: str
    kind: str
    since: int
    last_seen: int
    current: bool
    #: Begun from outside the local network.
    outside: bool = False
    #: What the browser said it is, "Chrome on Windows"; null where it did not say.
    name: str | None = None


class FailedHour(Wire):
    """An hour with sign-ins refused from outside the local network."""

    #: When the hour began.
    at: int
    tries: int


class FailedSignInsResponse(Wire):
    """Sign-ins refused in the last week, whoever they were for."""

    tries: int
    outside: int
    #: Refused at the code, the password being right.
    password_right: int
    last_at: int | None
    #: What `outside` counts, newest first.
    outside_hours: list[FailedHour]


class InviteResponse(Wire):
    """The only clear copy of a link's token."""

    token: str
    expires_at: int


class InviteLookRequest(Wire):
    token: str = Field(min_length=1, max_length=128)


class InviteLookResponse(Wire):
    username: str


class InviteAcceptRequest(Wire):
    token: str = Field(min_length=1, max_length=128)
    password: str = _Password


class UnlockSecretsRequest(Wire):
    """A password offered to put the master key back in memory, not to start a session."""

    password: str = _Password


class PasswordChangeRequest(Wire):
    old_password: str = _Password
    new_password: str = _Password


class PinSetRequest(Wire):
    pin: str = _Pin
    # Re-proved, so an unattended unlocked screen cannot plant a PIN.
    current_password: str = _Password


class PinVerifyRequest(Wire):
    pin: str = _Pin


class GuestCreateRequest(Wire):
    """A new guest, named and given a first password by an admin; users are local, so no email."""

    username: str = _Username
    password: str = _Password


class UserDisabledRequest(Wire):
    """Whether the user may sign in, as a state, so pressing twice is one request."""

    disabled: bool


class LockResponse(Wire):
    """Which way locking shut the session: `locked`, `signed_out` or `no_session`."""

    outcome: str


class PasswordUnlockRequest(Wire):
    """The user's password, to reopen a session that is locked rather than ended."""

    password: str


class PasswordResetRequest(Wire):
    """A password set for somebody else by an admin, who does not have the old one."""

    new_password: str = _Password


class UsernameChangeRequest(Wire):
    """A new name for a user; no password, since the key is never wrapped by the name."""

    username: str = _Username


class UserResponse(Wire):
    """One user on the management screen; nothing derived from the password or PIN."""

    id: str
    username: str
    role: str
    disabled: bool
    created_at: int
    #: How many devices are signed in as them now.
    signed_in: int = 0
    #: When their unused invite link stops working; null with none waiting.
    invite_ends_at: int | None = None


class GeneratedUserResponse(Wire):
    """A guest Sift invented, with the only clear copy of its password."""

    user: UserResponse
    password: str


class ViewerResponse(Wire):
    """Who the caller is and the CSRF token; the role is a layout courtesy, never trusted back."""

    id: str
    username: str
    role: str
    csrf_token: str
    can_save_to_device: bool
    secrets_locked: bool = False
    pin_unlock_offered: bool = False
    #: Reached from off the local network, where some things ask more or are refused.
    outside: bool = False
    may_change_sign_in: bool = True
    locked: bool = False
    zone: str | None = Field(default_factory=zone_name)
    boot: str | None = None


class PasswordCheckRequest(Wire):
    """A password being typed, judged by the policy without being used."""

    password: str = Field(max_length=1024)


class PasswordCheckResponse(Wire):
    """What the policy makes of it. `reason` is the sentence the refusal would carry."""

    acceptable: bool
    breached: bool
    reason: str | None = None


class SetupStatusResponse(Wire):
    """Whether this instance still needs its one admin created; public by necessity."""

    needs_setup: bool
