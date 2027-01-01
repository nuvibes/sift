# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations


class AuthError(Exception):
    pass


class SetupAlreadyDone(AuthError):
    pass


class InvalidCredentials(AuthError):
    pass


class CodeNeeded(AuthError):
    pass


class WrongCode(AuthError):
    pass


class CodeAlreadyOn(AuthError):
    pass


class OnlyFromHome(AuthError):
    pass


class NoSuchInvite(AuthError):
    pass


class LockedOut(AuthError):
    pass


class SignInBusy(AuthError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(
            "Sift is already checking a sign-in for that username. Try again in a moment."
        )
        self.retry_after_seconds = retry_after_seconds


class UsernameTaken(AuthError):
    pass


class UnusableUsername(AuthError):
    pass


class TooManyRenames(AuthError):
    pass


class NoSuchUser(AuthError):
    pass


class NotAGuestUser(AuthError):
    pass


class MasterKeyCorrupted(AuthError):
    pass


class NoMasterKey(AuthError):
    pass


class MasterKeyShared(AuthError):
    pass
