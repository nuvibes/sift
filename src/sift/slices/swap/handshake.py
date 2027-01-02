# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import base64
import json
import os
import struct
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from blake3 import blake3
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from sift.kernel.text import clean_stored_text
from sift.slices.swap.device import LOCKED as LOCKED
from sift.slices.swap.device import Device, device_id_of
from sift.slices.swap.device import SwapRefused as SwapRefused
from sift.slices.swap.frames import Chunk as Chunk
from sift.slices.swap.frames import Conn as Conn
from sift.slices.swap.frames import ProtocolError as ProtocolError

SWAP_SESSION = "swap_session"

WATCHDOG_SECONDS = 10.0

IDLE_SECONDS = 60 * 60

BUSY_MOST = 24 * 60 * 60

PING_SECONDS = 2.0

STREAMS_START = 8
STREAMS_CAP = 16
RATE_WINDOW_SECONDS = 10.0

UNLOCKED_CAP = 64

TREND_WINDOWS = 3
TREND_HOLDS = 0.9
TREND_RISES = 1.05
TREND_RESUMES = 1.10
STREAMS_WITHOUT_A_RISE = 4

PACE_WINDOWS = 6

READY_AHEAD = 8
READYING_AT_A_TIME = 2

WINDOW = 2

SHARE_MOST = 8

HELLO_WAIT_SECONDS = 60.0

REDIAL_LIMIT = 5

REDIAL_PAUSE_FIRST = 0.5
REDIAL_PAUSE_MOST = 8.0

RETRY_SECONDS = 10.0

REJOIN_SECONDS = 24 * 60 * 60
REJOIN_CEILING_SECONDS = 7 * 24 * 60 * 60


def rejoin_until(*, joined: bool, started_at: int, cut_at: int, token_expires: int) -> int:
    if not joined:
        return token_expires
    return min(cut_at + REJOIN_SECONDS, started_at + REJOIN_CEILING_SECONDS)


REHOST_AFTER_SECONDS = 300.0
REJOIN_AFTER_SECONDS = 330.0
REDIAL_GAP_MOST = 300.0

CUT_SILENT = "silent"
CUT_SEND_FAILED = "control_send_failed"
CUT_CONTROL_CLOSED = "control_closed"
CUT_STREAMS_LOST = "streams_lost"
CUT_HOSTING_LOST = "hosting_lost"

WAITING_NOTE = "Waiting for the other person to join"
CUT_OFF_NOTE = "Connection lost. Waiting for the other person"

CODE_LENGTH = 6

REASON_DONE = "done"
ENDED_BY_YOU = "ended by you"
ENDED_BY_THEM = "ended by them"
LOST = "lost"
REFUSED = "refused"
WRONG_DEVICE = "wrong device"
EXPIRED = "expired"
USED = "used"
TRIED = "tried"
JOININGS_MOST = 8
OLDER = "older"
DISK_FULL = "disk full"
THEIRS_OLDER = "theirs older"
MINE_OLDER = "mine older"
NOT_TAKEN = "not taken"
NOT_REACHED = "not reached"
TUNNEL_DOWN = "tunnel down"
DEVICE_KEY = "device key"
OTHER_GUEST = "other guest"
REASONS = (
    THEIRS_OLDER,
    MINE_OLDER,
    REASON_DONE,
    ENDED_BY_YOU,
    ENDED_BY_THEM,
    LOST,
    REFUSED,
    WRONG_DEVICE,
    EXPIRED,
    USED,
    TRIED,
    OLDER,
    DISK_FULL,
    NOT_TAKEN,
    NOT_REACHED,
    TUNNEL_DOWN,
    OTHER_GUEST,
    DEVICE_KEY,
)

_STATE_OF = {
    REASON_DONE: "done",
    ENDED_BY_YOU: "ended",
    ENDED_BY_THEM: "ended",
    REFUSED: "ended",
    WRONG_DEVICE: "ended",
    EXPIRED: "ended",
    USED: "ended",
    TRIED: "ended",
    OLDER: "ended",
    THEIRS_OLDER: "ended",
    MINE_OLDER: "ended",
    NOT_TAKEN: "failed",
    NOT_REACHED: "failed",
    TUNNEL_DOWN: "failed",
    OTHER_GUEST: "ended",
    LOST: "failed",
    DEVICE_KEY: "failed",
    DISK_FULL: "failed",
}

FAILED_WORDS = {
    LOST: "The Swap lost its connection.",
    EXPIRED: "The token expired before anyone joined.",
    REFUSED: "The codes didn't match, so Sift didn't send anything.",
    WRONG_DEVICE: "A different device used the token, so Sift didn't send anything.",
    USED: "That token was already used. Ask for a new one.",
    TRIED: "There were too many attempts to use this token. Start a new Swap.",
    OLDER: "The other person's version of Sift can't exchange files. Ask them to update Sift.",
    THEIRS_OLDER: (
        "The other person's version of Sift is too old. Ask them to update Sift, then swap again."
    ),
    MINE_OLDER: ("Your version of Sift is too old. Update Sift, then swap again."),
    DISK_FULL: (
        "This device ran out of disk space, so the Swap stopped. Free up disk space, then"
        " swap again."
    ),
    NOT_TAKEN: (
        "The other person's Sift didn't accept that token. It may be from a Swap that"
        " ended, so ask for a new one."
    ),
    NOT_REACHED: (
        "Sift couldn't connect to the other person's Sift. Join again with the token on"
        " the other person's screen."
    ),
    TUNNEL_DOWN: (
        "Your tunnel couldn't connect. Check it in Settings > Sites and Tunnels, then join again."
    ),
    DEVICE_KEY: ("Sift couldn't open the key for your device ID. Try again."),
    OTHER_GUEST: (
        "A different device tried to join this Swap, so Sift blocked it. Swap again to"
        " get a new token."
    ),
}

_TELL = {ENDED_BY_YOU: "ended", REFUSED: "refused", DISK_FULL: "ended", LOST: "ended"}
_HEARD = {"ended": ENDED_BY_THEM, "refused": REFUSED}

PROTOCOL = 2

_COMMIT_CONTEXT = b"sift-swap-commit-3"
_TRANSCRIPT_CONTEXT = b"sift-swap-transcript-2"
_SIGN_CONTEXT = b"sift-swap-sign-2"
_CODE_CONTEXT = b"sift-swap-code-2"
_KEY_CONTEXT = b"sift-swap-key-2"

NO_TUNNEL = "You need a tunnel to join a Swap. Select one, then join again."
DEVICE_KEY_GONE = (
    "Sift can't open the key for your device ID. In Settings > Swaps, open the three"
    " dots next to your device ID and click Reset device ID, then try again."
)
SAME_SERVER = (
    "You and the other person are using the same VPN server. Select a tunnel to a different one."
)

PAUSED = (
    "All tasks are paused, and a Swap is a task. Click Resume all tasks in Settings >"
    " Tasks and Activity, then try again."
)

NO_FOLDER = "Choose a folder for the files you receive."
CHOOSE_FIRST = "Choose what to send, then click They match."


def no_room_words(folder: str | None) -> str:
    where = (
        f'the disk the folder "{folder}" is on'
        if folder
        else "the disk Sift uses for files it hasn't added to your library yet"
    )
    return (
        f"There isn't enough free space for these files on {where}. Select fewer files or"
        " free up disk space, then try again."
    )


EXIT_WAIT_SECONDS = 30.0


PASTED_FIELD = "token"
TUNNEL_FIELD = "tunnel_id"
FOLDER_FIELD = "dest_folder_id"


@dataclass(frozen=True, slots=True)
class Peer:
    device: str
    nonce: bytes
    session: str | None = None
    model: str | None = None
    striped: bool = False
    both: bool = False
    songs: bool = False
    once: bool = False
    counts: bool = False
    receive: bool = False


@dataclass(frozen=True, slots=True)
class Joined:
    peer: Peer
    code: str
    key: bytes = field(repr=False)


class OtherVersion(ProtocolError):
    def __init__(self, theirs: int) -> None:
        super().__init__("a Swap of another version")
        self.theirs = theirs

    @property
    def reason(self) -> str:
        return MINE_OLDER if self.theirs > PROTOCOL else THEIRS_OLDER


def version_said(frame: Mapping[str, Any]) -> None:
    if frame.get("refused") == "version":
        theirs = frame.get("v")
        raise OtherVersion(
            theirs if isinstance(theirs, int) and not isinstance(theirs, bool) else 0
        )
    said = frame.get("v")
    if not isinstance(said, int) or isinstance(said, bool):
        raise ProtocolError("a first frame of no version")
    if said != PROTOCOL:
        raise OtherVersion(said)


def refused_version() -> dict[str, Any]:
    return {"refused": "version", "v": PROTOCOL}


_MODEL_NAME = 128

_FLAGS = ("striped", "both", "songs", "once", "counts", "receive")

_SESSION_ID = 64


def _says_bytes(says: Mapping[str, Any]) -> bytes:
    if not isinstance(says, Mapping) or len(says) > len(_FLAGS) + 1:
        raise ProtocolError("a claim no Sift makes")
    for name, value in says.items():
        if name in _FLAGS:
            if value != 1 or isinstance(value, bool):
                raise ProtocolError("a flag other than 1")
        elif name == "model":
            if not isinstance(value, str) or not 0 < len(value) <= _MODEL_NAME:
                raise ProtocolError("a face model of no name")
        else:
            raise ProtocolError("a claim no Sift makes")
    return json.dumps(dict(says), sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass(frozen=True, slots=True)
class _Side:
    public: bytes
    nonce: bytes
    exchange: bytes
    says: bytes

    def framed(self) -> bytes:
        return (
            self.public + self.nonce + self.exchange + struct.pack(">I", len(self.says)) + self.says
        )


def _hex(value: object, length: int) -> bytes:
    if not isinstance(value, str) or len(value) != 2 * length:
        raise ProtocolError("a field of the wrong length")
    try:
        return bytes.fromhex(value)
    except ValueError as error:
        raise ProtocolError("a field that isn't hex") from error


def _side_of(frame: Mapping[str, Any]) -> tuple[str, _Side, dict[str, Any]]:
    public = _hex(frame.get("key"), 32)
    side = _Side(
        public,
        _hex(frame.get("nonce"), 32),
        _hex(frame.get("x"), 32),
        _says_bytes(frame.get("says", {})),
    )
    device = frame.get("device")
    if not isinstance(device, str) or device != device_id_of(public):
        raise ProtocolError("a side whose device ID isn't its key's")
    return device, side, dict(frame.get("says", {}))


def _frame_of(device: Device, side: _Side, says: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "device": device.id,
        "key": side.public.hex(),
        "nonce": side.nonce.hex(),
        "x": side.exchange.hex(),
        "says": dict(says),
    }


def _commit(side: _Side) -> bytes:
    return blake3(_COMMIT_CONTEXT + side.framed()).digest()


def _transcript(secret: bytes, commit: bytes, guest: _Side, host: _Side) -> bytes:
    return blake3(
        _TRANSCRIPT_CONTEXT + blake3(secret).digest() + commit + guest.framed() + host.framed()
    ).digest()


def _signed(role: str, digest: bytes, session: str = "") -> bytes:
    named = session.encode("ascii")
    return _SIGN_CONTEXT + role.encode("ascii") + digest + struct.pack(">H", len(named)) + named


def _verify(public: bytes, signature: object, message: bytes) -> None:
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(_hex(signature, 64), message)
    except (InvalidSignature, ValueError) as error:
        raise ProtocolError("a side not signed for this exchange") from error


def _code(digest: bytes) -> str:
    return base64.b32encode(blake3(_CODE_CONTEXT + digest).digest()).decode("ascii")[:CODE_LENGTH]


def _session_key(mine: X25519PrivateKey, theirs: bytes, secret: bytes, digest: bytes) -> bytes:
    try:
        shared = mine.exchange(X25519PublicKey.from_public_bytes(theirs))
    except ValueError as error:
        raise ProtocolError("an exchange key of no use") from error
    if shared == bytes(len(shared)):
        raise ProtocolError("an exchange key of no use")
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=secret, info=_KEY_CONTEXT + digest
    ).derive(shared)


def _peer(device: str, side: _Side, says: Mapping[str, Any], session: str | None) -> Peer:
    model = says.get("model")
    return Peer(
        device,
        side.nonce,
        session,
        clean_stored_text(model)[:_MODEL_NAME] or None if isinstance(model, str) else None,
        *(says.get(name) == 1 for name in _FLAGS),
    )


def _mine(device: Device, says: Mapping[str, Any]) -> tuple[X25519PrivateKey, _Side]:
    exchange = X25519PrivateKey.generate()
    raw = exchange.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return exchange, _Side(device.public, os.urandom(32), raw, _says_bytes(says))


class GuestJoining:
    def __init__(self, device: Device, secret: bytes, says: Mapping[str, Any]) -> None:
        self.device = device
        self.secret = secret
        self.says = dict(says)
        self._exchange, self.side = _mine(device, self.says)
        self.commit = _commit(self.side)
        self.host_device: str | None = None
        self._host: _Side | None = None
        self._host_says: dict[str, Any] = {}
        self._digest = b""

    def opening(self) -> dict[str, Any]:
        return {"v": PROTOCOL, "commit": self.commit.hex()}

    def reveal(self, answer: Mapping[str, Any]) -> dict[str, Any]:
        version_said(answer)
        self.host_device, self._host, self._host_says = _side_of(answer)
        self._digest = _transcript(self.secret, self.commit, self.side, self._host)
        signature = self.device.signer.sign(_signed("guest", self._digest))
        return {**_frame_of(self.device, self.side, self.says), "sig": signature.hex()}

    def finish(self, final: Mapping[str, Any]) -> Joined:
        host = self._host
        if host is None or self.host_device is None:
            raise ProtocolError("an end before the exchange")
        session = final.get("session")
        if (
            not isinstance(session, str)
            or not 0 < len(session) <= _SESSION_ID
            or not session.isascii()
        ):
            raise ProtocolError("a session of no name")
        _verify(host.public, final.get("sig"), _signed("host", self._digest, session))
        key = _session_key(self._exchange, host.exchange, self.secret, self._digest)
        peer = _peer(self.host_device, host, self._host_says, session)
        return Joined(peer, _code(self._digest), key)


class HostJoining:
    def __init__(
        self, device: Device, secret: bytes, says: Mapping[str, Any], session_id: str
    ) -> None:
        self.device = device
        self.secret = secret
        self.says = dict(says)
        self.session_id = session_id
        self._exchange, self.side = _mine(device, self.says)
        self._commit = b""

    def answer(self, opening: Mapping[str, Any]) -> dict[str, Any]:
        version_said(opening)
        self._commit = _hex(opening.get("commit"), 32)
        return {"v": PROTOCOL, **_frame_of(self.device, self.side, self.says)}

    def check(self, reveal: Mapping[str, Any]) -> tuple[dict[str, Any], Joined]:
        if not self._commit:
            raise ProtocolError("values before a commitment")
        device, guest, says = _side_of(reveal)
        if _commit(guest) != self._commit:
            raise ProtocolError("values other than the ones committed to")
        digest = _transcript(self.secret, self._commit, guest, self.side)
        _verify(guest.public, reveal.get("sig"), _signed("guest", digest))
        key = _session_key(self._exchange, guest.exchange, self.secret, digest)
        signature = self.device.signer.sign(_signed("host", digest, self.session_id))
        final = {"sig": signature.hex(), "session": self.session_id}
        return final, Joined(_peer(device, guest, says, None), _code(digest), key)
