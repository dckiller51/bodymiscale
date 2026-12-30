"""Decoder for the Xiaomi Mijia S800 scale (xiaomi.scales.ms116).

The scale broadcasts encrypted MiBeacon v5 frames (service data 0xFE95). One
weigh-in is split over six frames, each carrying a 9-byte 0x4E16 object:

    byte 0      constant (0x90)
    bytes 1-4   uint32 LE: message id (8 bit), index (4), last index (4), data (16)
    bytes 5-8   uint32 LE: data (32 bit)

Joining the 16 + 32 data bits of all six frames, big-endian, gives 36 bytes:

    0-1    unknown
    2-3    weight, 0.01 kg
    4-7    unix timestamp (UTC)
    8      heart rate - 50 (0 = not measured)
    9-32   12 raw impedances (uint16), six electrode pairs at two frequencies
    33-35  unknown

The unit of the impedances is not documented. RAW_PER_OHM is an estimate that
makes a published body composition equation agree with the Xiaomi Home app.

This module does not depend on Home Assistant.
"""

import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

SERVICE_DATA_UUID = "0000fe95-0000-1000-8000-00805f9b34fb"
PRODUCT_ID = 0x51E2

_OBJ_MEASUREMENT = 0x4E16
_LAST_INDEX = 5
_FRAME_ENCRYPTED = 0x08
_FRAME_HAS_MAC = 0x10
_FRAME_HAS_CAPABILITY = 0x20
_FRAME_HAS_OBJECT = 0x40

# Estimated, see the module docstring.
RAW_PER_OHM = 32

# Fragments further apart than this (s) belong to different weigh-ins.
MESSAGE_TIMEOUT = 60


class DecryptionError(Exception):
    """The frame cannot be decrypted with this bindkey."""


@dataclass
class S800Update:
    """New values from one frame. ``None`` means "not in this frame"."""

    weight: float | None = None
    heart_rate_known: bool = False
    heart_rate: int | None = None
    measured_at: datetime | None = None
    impedance_low: list[int] | None = None
    impedance_high: list[int] | None = None

    @property
    def hand_to_foot_impedance(self) -> float | None:
        """Mean of the four hand-to-foot paths at the lower frequency (ohm)."""
        if self.impedance_low is None:
            return None
        return round(sum(self.impedance_low[1:5]) / 4 / RAW_PER_OHM, 1)


@dataclass
class _Message:
    message_id: int
    last_seen: float
    fragments: dict[int, bytes] = field(default_factory=dict)


def is_s800(data: bytes | None) -> bool:
    """Return True if this 0xFE95 service data comes from an S800."""
    return (
        data is not None
        and len(data) >= 5
        and int.from_bytes(data[2:4], "little") == PRODUCT_ID
    )


def has_encrypted_object(data: bytes) -> bool:
    """Return True if the frame carries an encrypted payload."""
    flags = _FRAME_HAS_OBJECT | _FRAME_ENCRYPTED
    return is_s800(data) and data[0] & flags == flags


def parse_bindkey(value: str) -> bytes | None:
    """Return the 16-byte key, or None if it is not 32 hex characters."""
    value = value.strip()
    if len(value) != 32:
        return None
    try:
        return bytes.fromhex(value)
    except ValueError:
        return None


def decrypt(data: bytes, bindkey: bytes, address: str) -> bytes:
    """Decrypt a MiBeacon v4/v5 frame and return its objects."""
    start = 5
    if data[0] & _FRAME_HAS_MAC:
        start += 6
    if data[0] & _FRAME_HAS_CAPABILITY:
        start += 1
    if len(data) < start + 7 + 3:
        raise ValueError("frame too short")
    mac = bytes.fromhex(address.replace(":", ""))[::-1]
    nonce = mac + data[2:5] + data[-7:-4]
    try:
        return AESCCM(bindkey, tag_length=4).decrypt(
            nonce, data[start:-7] + data[-4:], b"\x11"
        )
    except InvalidTag as err:
        raise DecryptionError from err


class S800Decoder:
    """Decrypts frames and joins the fragments of a weigh-in."""

    def __init__(self, bindkey: bytes, address: str) -> None:
        """Initialize the decoder."""
        self._bindkey = bindkey
        self._address = address
        self._message: _Message | None = None

    def update(self, data: bytes, now: float) -> S800Update | None:
        """Process a frame; return the new values, if any.

        *now* is a monotonic time in seconds. Raises DecryptionError if the
        bindkey does not match.
        """
        if not has_encrypted_object(data):
            return None
        try:
            payload = decrypt(data, self._bindkey, self._address)
        except ValueError:
            return None

        obj = payload[3 : 3 + payload[2]]
        if int.from_bytes(payload[:2], "little") != _OBJ_MEASUREMENT or len(obj) != 9:
            return None

        _, head, tail = struct.unpack("<BII", obj)
        index = head >> 20 & 0xF
        if head >> 16 & 0xF != _LAST_INDEX or index > _LAST_INDEX:
            return None
        return self._add(
            head >> 24, index, struct.pack(">HI", head & 0xFFFF, tail), now
        )

    def _add(
        self, message_id: int, index: int, fragment: bytes, now: float
    ) -> S800Update | None:
        msg = self._message
        if (
            msg is None
            or msg.message_id != message_id
            or now - msg.last_seen > MESSAGE_TIMEOUT
            or msg.fragments.get(index, fragment) != fragment
        ):
            msg = self._message = _Message(message_id, now)
        msg.last_seen = now
        if index in msg.fragments:
            return None
        msg.fragments[index] = fragment

        parts = msg.fragments
        update = S800Update()
        if index == 0:
            update.weight = int.from_bytes(fragment[2:4], "big") / 100 or None
        if index == 1 or (index == 0 and 1 not in parts):
            # A new weigh-in also clears the previous person's heart rate.
            update.heart_rate_known = True
            if index == 1 and fragment[2]:
                update.heart_rate = fragment[2] + 50
        if 0 in parts and 1 in parts:
            update.measured_at = datetime.fromtimestamp(
                int.from_bytes(parts[0][4:6] + parts[1][:2], "big"), UTC
            )
        if len(parts) == _LAST_INDEX + 1:
            raw = b"".join(parts[i] for i in range(_LAST_INDEX + 1))
            values = list(struct.unpack(">12H", raw[9:33]))
            if all(values):
                update.impedance_low = values[:6]
                update.impedance_high = values[6:]
        return update
