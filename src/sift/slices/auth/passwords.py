# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
import itertools
import secrets
from importlib import resources

from sift.kernel.refused import Answered
from sift.slices.auth.tuning import (
    GENERATED_PASSWORD_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    PIN_DIGITS,
)

_BREACH_LIST = "common_passwords.txt"

_SYMBOLS_EXCLUDED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


class PasswordPolicyError(Answered, ValueError):
    status = 422


def _parse_breach_list(text: str) -> frozenset[str]:
    words = frozenset(line.strip().lower() for line in text.splitlines() if line.strip())
    if not words:
        raise RuntimeError(
            f"the bundled breach list {_BREACH_LIST} is empty, so no password could be recognized "
            "as breached. This is a packaging error, not a configuration one."
        )
    return words


@functools.lru_cache(maxsize=1)
def _breached() -> frozenset[str]:
    try:
        text = (resources.files("sift.slices.auth.data") / _BREACH_LIST).read_text("utf-8")
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        raise RuntimeError(
            f"the bundled breach list {_BREACH_LIST} is missing, so a breached password could not "
            "be recognized. This is a packaging error, not a configuration one."
        ) from exc
    return _parse_breach_list(text)


_LEET = str.maketrans(
    {"4": "a", "@": "a", "3": "e", "1": "i", "!": "i", "0": "o", "5": "s", "$": "s", "7": "t"}
)


def _variants(password: str) -> tuple[str, ...]:
    lowered = password.lower()
    trimmed = lowered.rstrip("!@#$%^&*()-_=+.,?/\\|~`'\"[]{}<>:; ")
    forms = {lowered, trimmed}
    for one in (lowered, trimmed):
        forms.add(one.translate(_LEET))
    return tuple(form for form in forms if form)


def is_breached(password: str) -> bool:
    known = _breached()
    return any(form in known for form in _variants(password))


def _character_classes(password: str) -> tuple[bool, bool, bool, bool]:
    has_upper = any(c.isupper() for c in password)
    has_lower = any(c.islower() for c in password)
    has_digit = any(c.isdecimal() for c in password)
    has_symbol = any(not c.isspace() and c not in _SYMBOLS_EXCLUDED for c in password)
    return has_upper, has_lower, has_digit, has_symbol


def holds_line_break(text: str) -> bool:
    # quirk: A browser drops a CR or LF from what is put in a single-line field
    return "\n" in text or "\r" in text


def validate_password(password: str) -> None:
    if holds_line_break(password):
        raise PasswordPolicyError("A password can't contain a line break.")
    if len(password) < PASSWORD_MIN_LENGTH:
        raise PasswordPolicyError(f"Use {PASSWORD_MIN_LENGTH} characters or more.")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise PasswordPolicyError(f"Use {PASSWORD_MAX_LENGTH} characters or fewer.")

    has_upper, has_lower, has_digit, has_symbol = _character_classes(password)
    missing = []
    if not has_upper:
        missing.append("an upper-case letter")
    if not has_lower:
        missing.append("a lower-case letter")
    if not has_digit:
        missing.append("a number")
    if not has_symbol:
        missing.append("a symbol")
    if missing:
        raise PasswordPolicyError("Add " + ", ".join(missing) + ".")

    if is_breached(password):
        raise PasswordPolicyError(
            "That password is on a list of leaked passwords. Choose another one."
        )


def validate_pin(pin: str) -> None:
    if not pin.isdecimal():
        raise PasswordPolicyError("A PIN can only contain numbers.")
    if len(pin) != PIN_DIGITS:
        raise PasswordPolicyError(f"A PIN is {PIN_DIGITS} digits, using only numbers.")
    if is_trivial_pin(pin):
        raise PasswordPolicyError("That PIN is too easy to guess. Choose another one.")


_COMMON_PINS = frozenset(
    {"121212", "123123", "112233", "123321", "159753", "147258", "696969", "101010", "131313"}
)


def is_trivial_pin(pin: str) -> bool:
    steps = {(int(b) - int(a)) % 10 for a, b in itertools.pairwise(pin)}
    return (len(steps) <= 1 and steps <= {0, 1, 9}) or pin in _COMMON_PINS


_GENERATED_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_GENERATED_SYMBOLS = "!@#$%^&*-_=+"


def generated_password() -> str:
    length = GENERATED_PASSWORD_LENGTH
    characters = [
        secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ"),
        secrets.choice("abcdefghijkmnopqrstuvwxyz"),
        secrets.choice("23456789"),
        secrets.choice(_GENERATED_SYMBOLS),
    ]
    characters += [secrets.choice(_GENERATED_ALPHABET) for _ in range(length - len(characters))]
    secrets.SystemRandom().shuffle(characters)
    password = "".join(characters)
    validate_password(password)
    return password


def generated_username() -> str:
    number = secrets.randbelow(10_000)
    return f"guest-{number:04d}"
