# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.refused import Answered
from sift.slices.auth.tuning import CODE_LOCKOUT_SECONDS

CODE_ASKED = {"Sift-Code": "asked"}


class AuthError(Exception):
    pass


class SetupAlreadyDone(Answered, AuthError):
    status = 409
    says = "Sift is already set up"


class InvalidCredentials(Answered, AuthError):
    status = 401


class CodeNeeded(Answered, AuthError):
    status = 401
    says = "Enter the code from your authenticator app."
    headers = CODE_ASKED


class WrongCode(Answered, AuthError):
    status = 401
    says = "That code isn't correct."
    headers = CODE_ASKED


class CodeAlreadyOn(Answered, AuthError):
    status = 409
    says = "Sign-in codes are already on."


class OnlyFromHome(Answered, AuthError):
    status = 401
    says = "Incorrect username or password."


class NoSuchInvite(Answered, AuthError):
    status = 404
    says = "That link doesn't work. It may have been used already, or it expired."


class LockedOut(Answered, AuthError):
    status = 429
    says = "Too many attempts. Try again later"


class CodesLocked(LockedOut):
    says = "Too many wrong codes. Try again in 15 minutes."
    headers = CODE_ASKED | {"Retry-After": str(CODE_LOCKOUT_SECONDS)}


class SignInBusy(Answered, AuthError):
    status = 429

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(
            "Sift is already checking a sign-in for that username. Try again in a moment."
        )
        self.retry_after_seconds = retry_after_seconds
        self.headers = {"Retry-After": str(retry_after_seconds)}


class UsernameTaken(Answered, AuthError):
    status = 409


class UnusableUsername(Answered, AuthError):
    status = 422


class UnusableGuestName(UnusableUsername):
    status = 409


class TooManyRenames(Answered, AuthError):
    status = 429


class NoSuchUser(Answered, AuthError):
    status = 404
    says = "there's no such user"


class NotAGuestUser(Answered, AuthError):
    status = 403
    says = "you can only manage guest users here"


class MasterKeyCorrupted(Answered, AuthError):
    status = 409
    says = "Sift couldn't change the key that protects your saved cookies and keys. The old key still works."


class MasterKeyNotCarried(MasterKeyCorrupted):
    status = 500
    says = "that user's key couldn't be updated"


class NoMasterKey(Answered, AuthError):
    status = 409
    says = "Sift couldn't change the key that protects your saved cookies and keys. The old key still works."


class MasterKeyShared(Answered, AuthError):
    status = 409
    says = "Sift couldn't change the key that protects your saved cookies and keys. The old key still works."
