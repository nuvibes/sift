# SPDX-License-Identifier: AGPL-3.0-or-later
"""The joining exchange on its own: four frames between a guest and a host, each changed in turn.

Every field either side sends is covered by both signatures, so changing any of them on the way is
refused by the side that reads it; the commitment, the one-time keys and what each side says
included. One on the path who sets keys of its own on each side shows the two people different
codes. The session's key is the same on both sides, and nobody else's.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from sift.slices.swap import handshake
from sift.slices.swap.device import Device, device_id_of, public_bytes
from sift.slices.swap.frames import ProtocolError
from sift.slices.swap.handshake import GuestJoining, HostJoining, Joined, OtherVersion

_SESSION = "01HJOININGSESSION00000001"
_GUEST_SAYS = {"striped": 1, "both": 1, "songs": 1, "once": 1, "counts": 1, "model": "model-g"}
_HOST_SAYS = {"both": 1, "songs": 1, "model": "model-h"}


def _device() -> Device:
    key = Ed25519PrivateKey.generate()
    return Device(device_id_of(public_bytes(key.public_key())), key)


Change = Callable[[dict[str, Any]], dict[str, Any]]


def _exchange(
    secret: bytes | None = None,
    *,
    opening: Change = dict,
    answer: Change = dict,
    reveal: Change = dict,
    final: Change = dict,
) -> tuple[Joined, Joined]:
    """The four frames between a fresh guest and host, each passed through its change. Returns
    what each side holds at the end: the guest's, then the host's."""
    secret = secret or os.urandom(32)
    guest = GuestJoining(_device(), secret, _GUEST_SAYS)
    host = HostJoining(_device(), secret, _HOST_SAYS, _SESSION)
    said = host.answer(opening(guest.opening()))
    shown = guest.reveal(answer(said))
    ended, host_joined = host.check(reveal(shown))
    return guest.finish(final(ended)), host_joined


def _hex_flipped(value: str) -> str:
    raw = bytearray(bytes.fromhex(value))
    raw[-1] ^= 1
    return raw.hex()


@pytest.mark.unit
def test_both_sides_reach_one_code_and_one_key_and_read_what_the_other_said() -> None:
    guest, host = _exchange()
    assert guest.code == host.code and len(guest.code) == handshake.CODE_LENGTH
    assert guest.code.isalnum() and guest.code.upper() == guest.code
    assert guest.key == host.key and len(guest.key) == 32
    assert guest.peer.session == _SESSION and host.peer.session is None
    assert (guest.peer.both, guest.peer.songs, guest.peer.striped) == (True, True, False)
    assert guest.peer.model == "model-h" and host.peer.model == "model-g"
    assert (host.peer.striped, host.peer.once, host.peer.counts) == (True, True, True)
    # Fresh keys every time: two exchanges under one secret share neither code nor key.
    again, _host = _exchange()
    assert again.key != guest.key


@pytest.mark.unit
@pytest.mark.parametrize("field", ["device", "key", "nonce", "x"])
@pytest.mark.parametrize("frame", ["answer", "reveal"])
def test_every_value_either_side_sends_changed_on_the_way_is_refused(
    field: str, frame: str
) -> None:
    def changed(said: dict[str, Any]) -> dict[str, Any]:
        if field == "device":
            return {**said, "device": _device().id}
        return {**said, field: _hex_flipped(said[field])}

    with pytest.raises(ProtocolError):
        _exchange(**{frame: changed})  # type: ignore[arg-type]


@pytest.mark.unit
@pytest.mark.parametrize(
    "says",
    [
        {},
        {"both": 1},
        {"both": 1, "songs": 1, "model": "model-x"},
        {"both": 1, "songs": 1, "model": "model-h", "counts": 1},
    ],
)
@pytest.mark.parametrize("frame", ["answer", "reveal"])
def test_what_a_side_says_of_itself_changed_on_the_way_is_refused(
    says: dict[str, Any], frame: str
) -> None:
    """The flags and the face model are in the exchange both signatures cover: a side cannot be
    made to read the other as one that takes less, or more, than it said."""
    with pytest.raises(ProtocolError):
        _exchange(**{frame: lambda said: {**said, "says": says}})  # type: ignore[arg-type]


@pytest.mark.unit
def test_the_commitment_and_the_signatures_changed_on_the_way_are_refused() -> None:
    cases: list[dict[str, Change]] = [
        {"opening": lambda said: {**said, "commit": _hex_flipped(said["commit"])}},
        {"reveal": lambda said: {**said, "sig": _hex_flipped(said["sig"])}},
        {"final": lambda said: {**said, "sig": _hex_flipped(said["sig"])}},
        {"final": lambda said: {**said, "session": "01HANOTHERSESSION00000001"}},
        {"final": lambda said: {**said, "session": ""}},
        {"opening": lambda said: {**said, "commit": "zz" * 32}},
    ]
    for case in cases:
        with pytest.raises(ProtocolError):
            _exchange(**case)  # type: ignore[arg-type]


@pytest.mark.unit
def test_a_side_holding_another_secret_is_refused() -> None:
    secret = os.urandom(32)
    guest = GuestJoining(_device(), secret, _GUEST_SAYS)
    host = HostJoining(_device(), os.urandom(32), _HOST_SAYS, _SESSION)
    shown = guest.reveal(host.answer(guest.opening()))
    with pytest.raises(ProtocolError):
        host.check(shown)


@pytest.mark.unit
def test_one_on_the_path_with_keys_of_its_own_shows_the_two_people_different_codes() -> None:
    """Holding the token, it plays the host to the guest and the guest to the host. Each half is
    a good exchange, so neither side refuses: the codes are what tell them, and the guest's
    commitment leaves it one guess at a matching pair, never a search."""
    secret = os.urandom(32)
    guest = GuestJoining(_device(), secret, _GUEST_SAYS)
    host = HostJoining(_device(), secret, _HOST_SAYS, _SESSION)
    relay = _device()
    as_host = HostJoining(relay, secret, _HOST_SAYS, _SESSION)
    as_guest = GuestJoining(relay, secret, _GUEST_SAYS)

    toward_guest = as_host.answer(guest.opening())
    toward_host = host.answer(as_guest.opening())
    final_to_guest, _relay_held = as_host.check(guest.reveal(toward_guest))
    final_to_relay, host_joined = host.check(as_guest.reveal(toward_host))
    guest_joined = guest.finish(final_to_guest)
    as_guest.finish(final_to_relay)

    assert guest_joined.code != host_joined.code
    assert guest_joined.key != host_joined.key
    # And the device the guest heard is the relay's, not the one its token names.
    assert guest.host_device == relay.id != host.device.id


@pytest.mark.unit
def test_a_one_time_key_of_no_use_is_refused() -> None:
    """A one-time key whose shared value is all zeros (a low-order point) would give a key anybody
    could work out."""
    zero = "00" * 32
    for frame in ("answer", "reveal"):
        with pytest.raises(ProtocolError):
            _exchange(**{frame: lambda said: {**said, "x": zero}})  # type: ignore[arg-type]
    mine = X25519PrivateKey.generate()
    with pytest.raises(ProtocolError, match="of no use"):
        handshake._session_key(mine, bytes(32), os.urandom(32), os.urandom(32))

    class _Zeros:
        """A library that hands back the all-zero value rather than refusing it."""

        def exchange(self, _theirs: object) -> bytes:
            return bytes(32)

    theirs = X25519PrivateKey.generate().public_key().public_bytes_raw()
    with pytest.raises(ProtocolError, match="of no use"):
        handshake._session_key(_Zeros(), theirs, os.urandom(32), os.urandom(32))  # type: ignore[arg-type]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("said", "theirs", "reason"),
    [
        ({"v": 1, "device": "x"}, 1, handshake.THEIRS_OLDER),
        ({"v": 3, "commit": "00" * 32}, 3, handshake.MINE_OLDER),
        ({"refused": "version", "v": 1}, 1, handshake.THEIRS_OLDER),
        ({"refused": "version", "v": 3}, 3, handshake.MINE_OLDER),
    ],
)
def test_another_version_is_told_apart_and_says_which_side_to_update(
    said: dict[str, Any], theirs: int, reason: str
) -> None:
    with pytest.raises(OtherVersion) as other:
        handshake.version_said(said)
    assert (other.value.theirs, other.value.reason) == (theirs, reason)
    for nothing in ({}, {"v": "2"}, {"v": True}):
        with pytest.raises(ProtocolError) as refused:
            handshake.version_said(nothing)
        assert not isinstance(refused.value, OtherVersion), "no version is no version to update"


@pytest.mark.unit
def test_a_side_saying_what_a_sift_does_not_is_refused() -> None:
    for says in ({"both": True}, {"both": 2}, {"model": ""}, {"model": "m" * 129}, {"later": 1}):
        with pytest.raises(ProtocolError):
            GuestJoining(_device(), os.urandom(32), says)
    # A face model's name is read clean: what a screen or a log would show of it.
    secret = os.urandom(32)
    guest = GuestJoining(_device(), secret, {"model": "model\u202e-g\x07"})
    host = HostJoining(_device(), secret, {}, _SESSION)
    _final, joined = host.check(guest.reveal(host.answer(guest.opening())))
    assert joined.peer.model == "model-g"


@pytest.mark.unit
def test_values_other_than_the_ones_committed_to_are_refused_even_signed() -> None:
    """One holding the token who has seen the host's values and only then picks its own, to steer
    the code, signs the host's exchange properly with a key of its own: the commitment it sent
    first is what refuses it."""
    secret = os.urandom(32)
    host = HostJoining(_device(), secret, _HOST_SAYS, _SESSION)
    first = GuestJoining(_device(), secret, _GUEST_SAYS)
    answer = host.answer(first.opening())
    chosen_after = GuestJoining(_device(), secret, _GUEST_SAYS)
    chosen_after.reveal(answer)
    _device_id, host_side, _says = handshake._side_of(answer)
    digest = handshake._transcript(secret, first.commit, chosen_after.side, host_side)
    signature = chosen_after.device.signer.sign(handshake._signed("guest", digest))
    reveal = {
        **handshake._frame_of(chosen_after.device, chosen_after.side, _GUEST_SAYS),
        "sig": signature.hex(),
    }
    with pytest.raises(ProtocolError, match="committed"):
        host.check(reveal)


def _grind(says: dict[str, Any]) -> None:
    """A guest that committed, saw the host's values, and only then changed what it says (to steer
    the code), signing the exchange as changed with its own key: refused for its commitment."""
    secret = os.urandom(32)
    host = HostJoining(_device(), secret, _HOST_SAYS, _SESSION)
    guest = GuestJoining(_device(), secret, _GUEST_SAYS)
    answer = host.answer(guest.opening())
    guest.reveal(answer)
    _device_id, host_side, _said = handshake._side_of(answer)
    side = handshake._Side(
        guest.side.public, guest.side.nonce, guest.side.exchange, handshake._says_bytes(says)
    )
    digest = handshake._transcript(secret, guest.commit, side, host_side)
    reveal = {
        **handshake._frame_of(guest.device, side, says),
        "sig": guest.device.signer.sign(handshake._signed("guest", digest)).hex(),
    }
    with pytest.raises(ProtocolError, match="committed"):
        host.check(reveal)


@pytest.mark.parametrize("left_out", sorted(_GUEST_SAYS))
def test_what_a_guest_says_is_bound_by_its_commitment_field_by_field(left_out: str) -> None:
    _grind({name: value for name, value in _GUEST_SAYS.items() if name != left_out})


@pytest.mark.parametrize("model", ["model-h", "model-g ", "0", "m" * 128])
def test_a_face_model_chosen_after_the_hosts_values_is_refused(model: str) -> None:
    """The relay's search: the model is free text, so each try is another code. Every one is
    refused, so a search buys nothing."""
    _grind({**_GUEST_SAYS, "model": model})


def test_a_guest_saying_more_than_it_committed_to_is_refused() -> None:
    said = dict(_GUEST_SAYS)
    said.pop("counts")
    secret = os.urandom(32)
    host = HostJoining(_device(), secret, _HOST_SAYS, _SESSION)
    guest = GuestJoining(_device(), secret, said)
    answer = host.answer(guest.opening())
    guest.reveal(answer)
    _device_id, host_side, _said = handshake._side_of(answer)
    side = handshake._Side(
        guest.side.public,
        guest.side.nonce,
        guest.side.exchange,
        handshake._says_bytes(_GUEST_SAYS),
    )
    digest = handshake._transcript(secret, guest.commit, side, host_side)
    reveal = {
        **handshake._frame_of(guest.device, side, _GUEST_SAYS),
        "sig": guest.device.signer.sign(handshake._signed("guest", digest)).hex(),
    }
    with pytest.raises(ProtocolError, match="committed"):
        host.check(reveal)


@pytest.mark.unit
def test_a_claim_that_is_not_a_mapping_or_says_too_much_is_refused() -> None:
    with pytest.raises(ProtocolError, match="no Sift makes"):
        GuestJoining(_device(), os.urandom(32), {**_GUEST_SAYS, "receive": 1, "later": 1})
    secret = os.urandom(32)
    guest = GuestJoining(_device(), secret, _GUEST_SAYS)
    answer = HostJoining(_device(), secret, _HOST_SAYS, _SESSION).answer(guest.opening())
    with pytest.raises(ProtocolError, match="no Sift makes"):
        guest.reveal({**answer, "says": ["both"]})


@pytest.mark.unit
def test_a_key_of_the_wrong_length_is_refused_before_it_is_read() -> None:
    secret = os.urandom(32)
    guest = GuestJoining(_device(), secret, _GUEST_SAYS)
    host = HostJoining(_device(), secret, _HOST_SAYS, _SESSION)
    for short in ({"commit": "ab"}, {"commit": 7}):
        with pytest.raises(ProtocolError, match="wrong length"):
            host.answer({**guest.opening(), **short})
    answer = host.answer(guest.opening())
    with pytest.raises(ProtocolError, match="wrong length"):
        guest.reveal({**answer, "nonce": answer["nonce"] + "00"})


@pytest.mark.unit
def test_an_exchange_taken_out_of_order_is_refused_on_either_side() -> None:
    secret = os.urandom(32)
    guest = GuestJoining(_device(), secret, _GUEST_SAYS)
    host = HostJoining(_device(), secret, _HOST_SAYS, _SESSION)
    with pytest.raises(ProtocolError, match="before a commitment"):
        host.check(guest.opening())
    with pytest.raises(ProtocolError, match="before the exchange"):
        guest.finish({"session": _SESSION, "sig": "00" * 64})
