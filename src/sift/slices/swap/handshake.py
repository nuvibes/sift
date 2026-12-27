# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who is on the other end of a swap, and the key every connection after the first is locked with.

## Joining

The first connection, locked by the token's secret, carries four frames and nothing else:

1. the guest's commitment to everything it will put in the exchange: its device key, a nonce,
   a one-time X25519 key and what it says about itself (`_commit`);
2. the host's device key, nonce, one-time key and what it says about itself;
3. the guest's three values, checked against the commitment, what it says, and its signature;
4. the host's signature and the session's id.

Each signature covers its side's role and the whole exchange (`_transcript`): the secret's digest,
the commitment, both sides' keys, nonces, one-time keys and what each said. The code both screens
show is read from that exchange, so a relay holding the token that sits between the two devices,
with keys of its own on each side, shows each person a different code. Neither side can choose
anything the code reads after it has seen the other's values: the guest is bound by its
commitment, and the host gives all of its values before it sees the guest's. The session's id is
in the host's signature only, never in the code.

What a relay can do is try again: each joining that reaches the host's values is one more guess
at a matching code. So each counts as a use of the token from the moment the host's values are
sent, one at a time, and after `JOININGS_MOST` the session ends (`TRIED`). The session's key is
the two one-time keys' shared value, salted with the secret and bound to the exchange
(HKDF-SHA256): a relay that passed the frames through has no way to it, so it opens no stream.
"""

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

#: The job type a session runs as, on both sides.
SWAP_SESSION = "swap_session"

#: Silence from the other side for this long cuts the session off. See `session.py`.
WATCHDOG_SECONDS = 10.0

#: How long a session waits on the other side when all it hears is pings: a Sift that keeps the
#: line open and does nothing else holds this side's listener and tunnel, and is let go. Time
#: this side's own person takes (comparing the code, choosing what to take) is never counted.
#: Nor is time cut off: a session cut off waits for its token to run out.
IDLE_SECONDS = 60 * 60

#: How long past the last frame that moved something a side still landing what it received keeps
#: the session alive: it says `busy` in place of a ping while it lands, and this side counts that,
#: and only that, as the other side at work. A side that only ever says busy is let go once this
#: is spent and the idle limit after it.
BUSY_MOST = 24 * 60 * 60

#: How often each side says it is still there, on the control connection.
PING_SECONDS = 2.0

#: The streams a transfer starts with, the most it will use, and the window the rate is read over.
STREAMS_START = 8
STREAMS_CAP = 16
RATE_WINDOW_SECONDS = 10.0

#: The most connections the host holds that have not locked yet. Past it the one that has waited
#: longest is dropped: a guest's connection locks in one round trip, so one held open without a key
#: is the oldest. Room for every stream of both directions dialled in the same instant.
UNLOCKED_CAP = 64

#: How the climb is judged (`Ladder`): the trend (the middle rate of the last three windows) holds
#: under nine tenths of the best, rises a twentieth over it and starts again a tenth over it; four
#: streams added with no rise end the climb.
TREND_WINDOWS = 3
TREND_HOLDS = 0.9
TREND_RISES = 1.05
TREND_RESUMES = 1.10
STREAMS_WITHOUT_A_RISE = 4

#: How many windows the estimate's pace is the mean of: a minute at ten seconds a window.
PACE_WINDOWS = 6

#: The wanted files the host makes ready before a stream asks for them, and how many at a time.
READY_AHEAD = 8
READYING_AT_A_TIME = 2

#: Chunks one stream may have sent and not yet had acknowledged.
WINDOW = 2

#: The most chunks one share holds (32 MiB): small enough that a file's end is spread over every
#: stream, large enough that a share's two answers cost a fraction of what it carries.
SHARE_MOST = 8

#: How long a guest waits for the host's hello: the host's task may be waiting for a worker.
HELLO_WAIT_SECONDS = 60.0

#: A guest gives up redialling a stream after this many failures in a row: the session is cut off.
REDIAL_LIMIT = 5

#: The pause before a stream dials again after a failure: the first, doubled per failure in a row,
#: and the longest, so a failure that repeats never turns into a loop of dials.
REDIAL_PAUSE_FIRST = 0.5
REDIAL_PAUSE_MOST = 8.0

#: How often a side that was cut off tries again: the host to host on its tunnel, the guest to dial.
RETRY_SECONDS = 10.0

#: How long a session somebody joined waits to be joined again, from the cut.
REJOIN_SECONDS = 24 * 60 * 60
#: No cut moves this end, counted from the start; as long as a swap's own list is kept.
REJOIN_CEILING_SECONDS = 7 * 24 * 60 * 60


def rejoin_until(*, joined: bool, started_at: int, cut_at: int, token_expires: int) -> int:
    """When a session cut off stops waiting; its token's own end until somebody has joined."""
    if not joined:
        return token_expires
    return min(cut_at + REJOIN_SECONDS, started_at + REJOIN_CEILING_SECONDS)


#: How long after a cut the host takes a fresh port and shows a new token. A judgement.
REHOST_AFTER_SECONDS = 300.0
#: How long after a cut the guest asks for that token: later, so it is on the host's screen.
REJOIN_AFTER_SECONDS = 330.0
#: The longest gap between a cut-off guest's dials, doubling from `RETRY_SECONDS`. A judgement.
REDIAL_GAP_MOST = 300.0

#: What cut a session off, on its `swap.cut_off` line.
CUT_SILENT = "silent"
CUT_SEND_FAILED = "control_send_failed"
CUT_CONTROL_CLOSED = "control_closed"
CUT_STREAMS_LOST = "streams_lost"
CUT_HOSTING_LOST = "hosting_lost"

#: What the session's task says of itself on Activity: before the other side is there, and cut off.
WAITING_NOTE = "Waiting for the other person to join"
CUT_OFF_NOTE = "Connection lost, waiting for the other person"

#: The code is this many characters of base32.
CODE_LENGTH = 6

#: The reasons a session ends with, as the row records them.
REASON_DONE = "done"
ENDED_BY_YOU = "ended by you"
ENDED_BY_THEM = "ended by them"
LOST = "lost"
REFUSED = "refused"
#: The token named one device and another answered: no code was ever compared, so its own reason.
WRONG_DEVICE = "wrong device"
#: The host's token ran out with nobody joining: nothing was connected, so nothing was lost.
EXPIRED = "expired"
#: The guest's token had been used already: the host takes one hello, and this was a second.
USED = "used"
#: The token was tried by more joinings than `JOININGS_MOST`: each is a guess at the code.
TRIED = "tried"
#: The joinings one session takes, one at a time, each counted once the host's values are sent:
#: room for a connection that drops half way, and few guesses for a relay.
JOININGS_MOST = 8
#: The host started a swap both ways and the guest's Sift cannot send back: an older one, whose
#: hello does not say `both` (see "Both ways"). Nothing was offered either way.
OLDER = "older"
#: The disk the received files are written to is full: dialling again would fail the same way.
DISK_FULL = "disk full"
#: The other side speaks an older swap than this one, or a newer one: nothing was offered.
THEIRS_OLDER = "theirs older"
MINE_OLDER = "mine older"
#: The host refused the token's key while the joining connection was locked: a token of a swap it
#: has ended or never made. Said by the guest from the failed lock alone; the host says nothing.
NOT_TAKEN = "not taken"
#: The guest's joining dial never got through, so there was no connection to lose: the other side was
#: not there to answer, or this device's own tunnel gave no way out.
NOT_REACHED = "not reached"
TUNNEL_DOWN = "tunnel down"
#: This device's key opened at the press and not when the task came to sign with it.
DEVICE_KEY = "device key"
#: A swap started for one device (Swap again), and another device's signature joined with its
#: token: refused before anything about the library went, and the token is spent.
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

#: Which state each reason leaves the row in.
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

#: What the session's task says when the swap did not happen or did not finish: the task fails with
#: it. Done, and an end either person pressed, are not failures.
FAILED_WORDS = {
    LOST: "The connection was lost.",
    EXPIRED: "The token ran out before anyone joined, so nothing was sent.",
    REFUSED: "The codes didn't match, so nothing was sent.",
    WRONG_DEVICE: "A different device answered the token, so nothing was sent.",
    USED: "That token has been used already, so nothing was sent.",
    TRIED: "The token was tried too often, so nothing was sent. Start a new swap.",
    OLDER: "The other person's Sift can't send files back, so nothing was sent.",
    THEIRS_OLDER: (
        "The other person's Sift is older than yours, so nothing was sent. Ask the other person "
        "to update Sift, then swap again."
    ),
    MINE_OLDER: (
        "Your Sift is older than the other person's, so nothing was sent. Update Sift, then swap "
        "again."
    ),
    DISK_FULL: (
        "This device ran out of disk space, so the swap stopped. Free some space, then swap again."
    ),
    NOT_TAKEN: (
        "The other person's Sift didn't accept that token, so nothing was sent. The token may be "
        "from a swap that has ended, so ask for the one on the other person's screen now."
    ),
    NOT_REACHED: (
        "Sift couldn't reach the other person's Sift, so nothing was sent. Join again with the token "
        "on the other person's screen."
    ),
    TUNNEL_DOWN: (
        "Your tunnel couldn't carry the swap, so nothing was sent. Check your tunnel in Settings > "
        "Sites and Tunnels, then join again."
    ),
    DEVICE_KEY: (
        "Sift couldn't open the key for your device id, so nothing was sent. Try the swap again."
    ),
    OTHER_GUEST: (
        "A different device tried to join this swap, so Sift refused the device and sent "
        "nothing. Swap again to get a new token."
    ),
}

#: What a session told to end says to the other side, and what the other side then records.
_TELL = {ENDED_BY_YOU: "ended", REFUSED: "refused", DISK_FULL: "ended"}
_HEARD = {"ended": ENDED_BY_THEM, "refused": REFUSED}

#: The swap this Sift speaks: the joining exchange below and every frame after it. A first frame of
#: another version is answered with this one, and each side ends saying which needs updating.
PROTOCOL = 2

_COMMIT_CONTEXT = b"sift-swap-commit-3"
_TRANSCRIPT_CONTEXT = b"sift-swap-transcript-2"
_SIGN_CONTEXT = b"sift-swap-sign-2"
_CODE_CONTEXT = b"sift-swap-code-2"
_KEY_CONTEXT = b"sift-swap-key-2"

#: What the screens say when a swap cannot start. Each is shown as it is.
NO_TUNNEL = "A swap goes through a tunnel on your side too. Choose a tunnel, then join again."
#: The saved keys are open and this device's own is not among them, as after a password reset, or
#: is not its id's: nothing but a reset of the id gives a swap a key to sign with.
DEVICE_KEY_GONE = (
    "Sift can't open the key for your device id, so you can't swap. In Settings > Swaps, open the "
    "three dots next to your device id and press Reset device id, then try again."
)
#: A guest tunnel on the server the token names, or leaving from its address, has its dial answered
#: by that server and never reaches them. Refused before dialling (`SwapSessions.join`).
SAME_SERVER = (
    "Your tunnel and the other person's tunnel use the same VPN server. Choose a tunnel on "
    "another VPN server."
)

PAUSED = (
    "All tasks are paused, and a swap runs as a task. Press Resume all tasks in Settings > Tasks "
    "and Activity, then try again."
)

#: A swap both ways asks for a folder beside Start, and the guest's files with its They match.
NO_FOLDER = "Choose a folder to put received files in."
CHOOSE_FIRST = "Choose what to send, then press They match."


def no_room_words(folder: str | None) -> str:
    """Take these refused for want of free space, naming the drive short of it."""
    where = (
        f'the disk the folder "{folder}" is on'
        if folder
        else "the disk where Sift keeps received files until they're added to your library"
    )
    return (
        f"There isn't enough free space on {where} for these files. Take fewer, or free some "
        "space, then try again."
    )


#: How long a Join or a Start waits to read its tunnel's addresses, its start included. Past it the
#: join goes ahead unchecked, and the token says the server is unknown.
EXIT_WAIT_SECONDS = 30.0


#: The parts of the Join form a refusal can be about, so the form says it under that part.
PASTED_FIELD = "token"
TUNNEL_FIELD = "tunnel_id"
FOLDER_FIELD = "dest_folder_id"


@dataclass(frozen=True, slots=True)
class Peer:
    """The other side, as the joining exchange proved it. Every field but `session` is covered by
    both signatures (`_transcript`)."""

    device: str
    nonce: bytes
    session: str | None = None
    #: The face model the other side uses, or None: another model than the sender's has the face
    #: pictures sent beside the facial fingerprints (`offer.FaceDescriptions`).
    model: str | None = None
    #: Whether the guest takes a file in shares over several streams (`sending.py`).
    striped: bool = False
    #: From a guest, that it can send back; from a host, that this session goes both ways.
    both: bool = False
    #: That this side takes a file's song in an offer (`Offer.as_sent`).
    songs: bool = False
    #: That this side checks a file whole after its last piece (`pieces`).
    once: bool = False
    #: That this side takes how many confirmed faces an offered person has (`OfferedFaces`).
    counts: bool = False
    #: From a host, that it only receives: it offers nothing, and the guest only sends.
    receive: bool = False


@dataclass(frozen=True, slots=True)
class Joined:
    """Two devices joined: the other side, the code both screens show, and the session's key that
    locks every connection after the joining one."""

    peer: Peer
    code: str
    key: bytes = field(repr=False)


class OtherVersion(ProtocolError):
    """The other side speaks another version of the swap. `theirs` is the one it said."""

    def __init__(self, theirs: int) -> None:
        super().__init__("a swap of another version")
        self.theirs = theirs

    @property
    def reason(self) -> str:
        """Which side needs updating, as the row records it."""
        return MINE_OLDER if self.theirs > PROTOCOL else THEIRS_OLDER


def version_said(frame: Mapping[str, Any]) -> None:
    """Refuse a first frame of another version, or this side's answer to one (`refused_version`)."""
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
    """What a host answers a first frame of another version with: the version it speaks."""
    return {"refused": "version", "v": PROTOCOL}


#: The longest face model name a side may say it uses.
_MODEL_NAME = 128

#: What a side may say about itself, beside its keys: each flag as 1, and the face model's name.
_FLAGS = ("striped", "both", "songs", "once", "counts", "receive")

#: The longest session id the host may name.
_SESSION_ID = 64


def _says_bytes(says: Mapping[str, Any]) -> bytes:
    """What a side says about itself, checked and written one way only, for the transcript."""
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
    """A side's device, keys and what it says, from its frame; its id must be its key's."""
    public = _hex(frame.get("key"), 32)
    side = _Side(
        public,
        _hex(frame.get("nonce"), 32),
        _hex(frame.get("x"), 32),
        _says_bytes(frame.get("says", {})),
    )
    device = frame.get("device")
    if not isinstance(device, str) or device != device_id_of(public):
        raise ProtocolError("a side whose device id isn't its key's")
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
    """Everything the guest puts in the exchange (`_Side.framed`, the very bytes the transcript
    reads), bound before it sees the host's: nothing of it, its face model included, can be chosen
    afterwards to steer the code. A field added to a side later is covered without a change here."""
    return blake3(_COMMIT_CONTEXT + side.framed()).digest()


def _transcript(secret: bytes, commit: bytes, guest: _Side, host: _Side) -> bytes:
    """Everything the exchange said, both sides', under the token's secret. Every part is of a
    fixed length or carries its length, so it reads one way only."""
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
    """The six characters both screens show, from the whole exchange."""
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
    """The guest's half of the joining exchange: its commitment, then, the host's values heard,
    its own and its signature, then the host's signature checked."""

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
        """The host's values read, and this side's, signed. Raises `ProtocolError`."""
        version_said(answer)
        self.host_device, self._host, self._host_says = _side_of(answer)
        self._digest = _transcript(self.secret, self.commit, self.side, self._host)
        signature = self.device.signer.sign(_signed("guest", self._digest))
        return {**_frame_of(self.device, self.side, self.says), "sig": signature.hex()}

    def finish(self, final: Mapping[str, Any]) -> Joined:
        """The host's signature over the same exchange and the session it names."""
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
    """The host's half: the guest's commitment taken, this side's values given, the guest's
    checked against its commitment and its signature, and this side's signature with the
    session's id."""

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
        """Raises `OtherVersion` for another version, `ProtocolError` for anything else wrong."""
        version_said(opening)
        self._commit = _hex(opening.get("commit"), 32)
        return {"v": PROTOCOL, **_frame_of(self.device, self.side, self.says)}

    def check(self, reveal: Mapping[str, Any]) -> tuple[dict[str, Any], Joined]:
        """The guest's values against its commitment, and its signature over the exchange."""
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
