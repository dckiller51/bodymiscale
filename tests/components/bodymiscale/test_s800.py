"""Tests for the Mijia S800 decoder. All frames are synthetic."""

from __future__ import annotations

import struct
from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from custom_components.bodymiscale.s800 import (
    DecryptionError,
    S800Decoder,
    S800Update,
    has_encrypted_object,
    is_s800,
    parse_bindkey,
)

KEY = bytes(range(16))
ADDRESS = "AA:BB:CC:DD:EE:FF"
MAC = bytes.fromhex("FFEEDDCCBBAA")
WHEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
LOW = [19000, 17700, 17650, 17800, 17750, 15300]
HIGH = [17500, 16400, 16350, 16500, 16450, 14300]


def _frames(
    weight: float = 80.25,
    heart_rate: int = 72,
    low: list[int] = LOW,
    high: list[int] = HIGH,
    message_id: int = 7,
    when: datetime = WHEN,
) -> list[bytes]:
    raw = struct.pack(
        ">HHIB12H3x",
        0x0100,
        round(weight * 100),
        int(when.timestamp()),
        heart_rate - 50 if heart_rate else 0,
        *low,
        *high,
    )
    frames = []
    for i in range(6):
        data, tail = struct.unpack(">HI", raw[i * 6 : i * 6 + 6])
        head = message_id << 24 | i << 20 | 5 << 16 | data
        payload = b"\x16\x4e\x09" + struct.pack("<BII", 0x90, head, tail)
        frames.append(_encrypt(payload, i))
    return frames


def _encrypt(payload: bytes, counter: int, with_mac: bool = False) -> bytes:
    header = (b"\x58" if with_mac else b"\x48") + b"\x59\xe2\x51" + bytes([counter])
    ext = b"\x01\x00\x00"
    sealed = AESCCM(KEY, tag_length=4).encrypt(
        MAC + header[2:5] + ext, payload, b"\x11"
    )
    return header + (MAC if with_mac else b"") + sealed[:-4] + ext + sealed[-4:]


def _run(decoder: S800Decoder, frames: list[bytes], now: float = 0) -> list[S800Update]:
    updates = [decoder.update(frame, now + i) for i, frame in enumerate(frames)]
    return [update for update in updates if update is not None]


def test_full_weigh_in() -> None:
    """Every value is reported, the weight exactly once."""
    updates = _run(S800Decoder(KEY, ADDRESS), _frames())
    assert [u.weight for u in updates if u.weight] == [80.25]
    assert updates[-1].measured_at == WHEN
    assert updates[-1].impedance_low == LOW
    assert updates[-1].impedance_high == HIGH
    assert updates[-1].hand_to_foot_impedance == round(sum(LOW[1:5]) / 128, 1)
    assert [u.heart_rate for u in updates if u.heart_rate_known] == [None, 72]


def test_fragments_out_of_order() -> None:
    """The order of the frames does not matter."""
    updates = _run(S800Decoder(KEY, ADDRESS), _frames()[::-1])
    assert [u.weight for u in updates if u.weight] == [80.25]
    assert [u.heart_rate for u in updates if u.heart_rate_known] == [72]
    assert updates[-1].impedance_low == LOW


def test_repeated_frames_are_ignored() -> None:
    """A rebroadcast is not a new weigh-in."""
    decoder = S800Decoder(KEY, ADDRESS)
    _run(decoder, _frames())
    assert _run(decoder, _frames(), now=10) == []


def test_lost_fragment_keeps_weight() -> None:
    """Only the impedances need all frames."""
    updates = _run(S800Decoder(KEY, ADDRESS), _frames()[:4])
    assert updates[0].weight == 80.25
    assert all(u.hand_to_foot_impedance is None for u in updates)


def test_without_impedance_and_heart_rate() -> None:
    """With socks on, only the weight is measured."""
    updates = _run(
        S800Decoder(KEY, ADDRESS), _frames(heart_rate=0, low=[0] * 6, high=[0] * 6)
    )
    assert updates[0].weight == 80.25
    assert all(u.heart_rate is None and u.impedance_low is None for u in updates)


@pytest.mark.parametrize(("message_id", "now"), [(8, 10), (7, 100)])
def test_same_weight_again_is_a_new_weigh_in(message_id: int, now: float) -> None:
    """A second weigh-in is reported even if the weight is identical."""
    decoder = S800Decoder(KEY, ADDRESS)
    _run(decoder, _frames())
    updates = _run(decoder, _frames(message_id=message_id), now=now)
    assert [u.weight for u in updates if u.weight] == [80.25]


def test_wrong_key() -> None:
    """A wrong bindkey raises."""
    with pytest.raises(DecryptionError):
        S800Decoder(bytes(16), ADDRESS).update(_frames()[0], 0)


def test_other_frames() -> None:
    """Idle, other objects and truncated frames give no values."""
    decoder = S800Decoder(KEY, ADDRESS)
    idle = bytes.fromhex("1059e25101") + MAC
    assert is_s800(idle)
    assert not has_encrypted_object(idle)
    assert decoder.update(idle, 0) is None
    assert decoder.update(_encrypt(b"\x01\x52\x01\x00", 1, with_mac=True), 0) is None
    assert decoder.update(_frames()[0][:9], 0) is None
    assert not is_s800(None)
    assert not is_s800(bytes.fromhex("1059d93001"))


def test_parse_bindkey() -> None:
    """The bindkey must be 32 hex characters."""
    assert parse_bindkey(f" {KEY.hex().upper()} ") == KEY
    assert parse_bindkey("00" * 15) is None
    assert parse_bindkey("zz" * 16) is None
