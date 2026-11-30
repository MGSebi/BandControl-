"""Protobuf field reader/writer and DataX framing (port of Kinesis BandWire.swift)."""

from __future__ import annotations

from dataclasses import dataclass

from .errors import BandProtocolError


class ProtoFields:
    """A minimal protobuf reader: integers and byte fields by number."""

    def __init__(self, data: bytes):
        self._values: dict[int, list] = {}
        data = bytes(data)
        offset = 0

        def varint() -> int:
            nonlocal offset
            value = 0
            for shift in range(0, 64, 7):
                if offset >= len(data):
                    raise BandProtocolError("Truncated protobuf varint")
                byte = data[offset]
                offset += 1
                if shift == 63 and byte > 1:
                    raise BandProtocolError("Protobuf varint overflow")
                value |= (byte & 127) << shift
                if byte < 128:
                    return value
            raise BandProtocolError("Unterminated protobuf varint")

        while offset < len(data):
            tag = varint()
            number = tag >> 3
            if not (0 < number < (1 << 29)):
                raise BandProtocolError("Invalid protobuf field number")
            wire = tag & 7
            if wire == 0:
                self._values.setdefault(number, []).append(("int", varint()))
                continue
            if wire == 1:
                size = 8
            elif wire == 2:
                size = varint()
            elif wire == 5:
                size = 4
            else:
                raise BandProtocolError("Unsupported protobuf wire type")
            if size > len(data) - offset:
                raise BandProtocolError("Truncated protobuf field")
            if wire == 2:
                self._values.setdefault(number, []).append(("bytes", data[offset:offset + size]))
            else:
                self._values.setdefault(number, []).append(("fixed", None))
            offset += size

    def integer(self, field: int, default: int = 0) -> int:
        values = self._values.get(field)
        if values is None:
            return default
        if len(values) != 1 or values[0][0] != "int":
            raise BandProtocolError("Expected protobuf integer")
        return values[0][1]

    def required_integer(self, field: int) -> int:
        if field not in self._values:
            raise BandProtocolError("Missing protobuf integer")
        return self.integer(field)

    def bytes(self, field: int, count: int | None = None) -> bytes:
        values = self._values.get(field)
        if not values or len(values) != 1 or values[0][0] != "bytes" or (
                count is not None and len(values[0][1]) != count):
            raise BandProtocolError("Invalid protobuf byte field")
        return values[0][1]

    def contains(self, field: int) -> bool:
        return field in self._values


def varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("negative varint")
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


def field(number: int, value) -> bytes:
    """Encode one protobuf field: an int/bool as varint, bytes as length-delimited."""
    if isinstance(value, (bytes, bytearray)):
        return varint(number << 3 | 2) + varint(len(value)) + bytes(value)
    return varint(number << 3) + varint(int(value))


def frame(channel: int, words: list[int] | tuple = (), payload: bytes = b"") -> bytes:
    body = b"".join(w.to_bytes(4, "big") for w in words) + payload
    if len(body) > 0x7FFF:
        raise BandProtocolError("DataX frame too large")
    size = len(body) | (0x8000 if words else 0)
    return size.to_bytes(2, "big") + channel.to_bytes(2, "big") + body


@dataclass
class DataXFrame:
    channel: int
    words: list[int]
    payload: bytes

    @property
    def kind(self) -> int | None:
        return self.words[-1] if self.words else None


def be16(data: bytes, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def be32(data: bytes, offset: int) -> int:
    return (be16(data, offset) << 16) | be16(data, offset + 2)


class DataXReceiver:
    """Reassembles DataX frames across decrypted AirShield records."""

    def __init__(self):
        self._pending = bytearray()

    def feed(self, plaintext: bytes) -> list[DataXFrame]:
        if not plaintext or len(plaintext) % 16:
            raise BandProtocolError("Unaligned DataX plaintext")
        data = bytes(plaintext)
        padding = data[-1] - 0xC0
        # Only the repeated suffix observed on the tested firmware is stripped.
        if 1 <= padding <= 15 and all(b == 0xC0 + padding for b in data[-padding:]):
            data = data[:-padding]
        self._pending += data
        frames: list[DataXFrame] = []
        while len(self._pending) >= 4:
            length = be16(self._pending, 0)
            size = (length & 0x7FFF) + 4
            if len(self._pending) < size:
                break
            channel = be16(self._pending, 2)
            offset = 4
            words: list[int] = []
            if length & 0x8000:
                while True:
                    if offset + 4 > size:
                        raise BandProtocolError("Truncated DataX typed header")
                    words.append(be32(self._pending, offset))
                    offset += 4
                    if not words[-1] & 0x80000000:
                        break
            frames.append(DataXFrame(channel, words, bytes(self._pending[offset:size])))
            del self._pending[:size]
        return frames
