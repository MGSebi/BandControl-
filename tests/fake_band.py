"""A simulated Neural Band for tests: the band side of the protocol.

It follows the message shapes the Kinesis tests use (MIT). Its transport key
is public P-256 scalar 1 by default; identity keys are generated per test.
"""

from __future__ import annotations

import hashlib
import json
import struct

from bandcontrol.protocol import keys, wire
from bandcontrol.protocol.airshield import AirShieldCipher, AirShieldKeys, AirShieldReceiver

OPEN = [0x8100CE56, 0x02000314]


def digest(challenge, receiver, seed, sender):
    return hashlib.sha256(hashlib.sha256(challenge + receiver).digest()
                          + hashlib.sha256(seed + sender).digest()).digest()


def stream_reply(request_id: int, on: bool = True) -> bytes:
    v = 1 if on else 0
    return wire.field(1, request_id) + wire.field(2, 1) + wire.field(
        5, wire.field(3, v) + wire.field(6, v) + wire.field(8, v))


def battery_reply(request_id: int, level: int = 84, charging: int | None = 1) -> bytes:
    battery = wire.field(1, level) + (wire.field(2, charging) if charging is not None else b"")
    return wire.field(1, request_id) + wire.field(2, 1) + wire.field(3, wire.field(1, battery))


class FakeBand:
    def __init__(self, owner_point: bytes | None = None, pairing_mode: bool = False, left_handed: bool = False,
                 require_owner: bool = False):
        self.transport = keys.private_key_from_raw(bytes(31) + b"\x01")
        self.point = keys.public_point(self.transport)
        self.challenge = bytes(range(16))
        self.seed = bytes(range(32))
        self.iv = bytes(range(16, 32))
        self.identity_key = keys.new_private_key()  # the band's own device identity key
        self.owner_point = owner_point  # 64-byte public point of the enrolled owner app key
        self.pairing_mode = pairing_mode
        self.left_handed = left_handed
        self.require_owner = require_owner
        self.host_point: bytes | None = None
        self.host_challenge: bytes | None = None
        self.host_seed: bytes | None = None
        self.sender: AirShieldCipher | None = None
        self.receiver: AirShieldReceiver | None = None
        self.datax = wire.DataXReceiver()
        self._setup = bytearray()
        self.received: list[wire.DataXFrame] = []
        self.trusted_host = False
        self.streaming = False
        self.nonce = bytes(range(100, 116))
        self.pending_app_key: bytes | None = None
        self.sequence = 0
        self.stamp = 1_000_000
        self.log: list[str] = []

    # -- helpers -------------------------------------------------------------
    def _send(self, channel: int, words: list[int], payload: bytes = b"") -> bytes:
        return self.sender.encrypt(wire.frame(channel, words, payload))

    def device_public_point(self) -> bytes:
        return keys.public_point(self.identity_key)

    # -- receive host bytes, return band bytes --------------------------------
    def receive(self, data: bytes) -> bytes:
        out = bytearray()
        if self.receiver is None:
            self._setup += data
            while len(self._setup) >= 4 and self.receiver is None:
                size = (wire.be16(self._setup, 0) & 0x7FFF) + 4
                if len(self._setup) < size:
                    break
                frame = bytes(self._setup[:size])
                del self._setup[:size]
                offset = 8 if frame[2] & 0x80 else 4
                kind = wire.be32(frame, offset)
                fields = wire.ProtoFields(frame[offset + 4:])
                if kind == 0x02000001:
                    self.host_point = fields.bytes(1, 64)
                    self.host_challenge = fields.bytes(2, 16)
                    secret = keys.shared_secret(self.transport, self.host_point)
                    self.sender = AirShieldCipher(AirShieldKeys.derive(secret, self.host_challenge, self.seed),
                                                  self.iv, 42)
                    out += wire.frame(0x8001, [0x81000005, 0x02000001],
                                      wire.field(1, self.point) + wire.field(2, self.challenge)
                                      + wire.field(3, 0) + wire.field(4, 3))
                    out += wire.frame(1, [0x02000002],
                                      wire.field(1, self.point) + wire.field(2, self.seed) + wire.field(3, self.iv)
                                      + wire.field(4, 42) + wire.field(5, 3))
                elif kind == 0x02000002:
                    self.host_seed = fields.bytes(2, 32)
                    secret = keys.shared_secret(self.transport, self.host_point)
                    self.receiver = AirShieldReceiver(AirShieldCipher(
                        AirShieldKeys.derive(secret, self.challenge, self.host_seed),
                        fields.bytes(3, 16), fields.integer(4)))
            if self.receiver is not None and self._setup:
                rest = bytes(self._setup)
                self._setup.clear()
                out += self.receive(rest)
            return bytes(out)
        for plain in self.receiver.feed(data):
            for frame in self.datax.feed(plain):
                self.received.append(frame)
                out += self._handle(frame)
        return bytes(out)

    def _handle(self, frame: wire.DataXFrame) -> bytes:
        kind = frame.kind
        payload = frame.payload
        ch = frame.channel
        self.log.append(f"{ch:#06x}:{kind if kind is None else hex(kind)}")
        if ch == 0x8002 and kind == 0x02003000:
            if self.pairing_mode:
                return self._send(2, [0x02003001], wire.field(1, b"C" * 300) + wire.field(2, b"SERIAL123")
                                  + wire.field(5, b"S" * 300))
            return b""  # legacy identity query: no answer
        if ch == 0x8002 and kind == 0x02002000:
            return self._send(2, [0x02002001], wire.field(1, self.nonce))
        if ch == 0x8002 and kind == 0x02002002:
            fields = wire.ProtoFields(payload)
            receipt = json.loads(fields.bytes(2).decode())
            self.pending_app_key = bytes.fromhex(receipt["app_pubkey_hex"])
            device_receipt = json.dumps({"serial": "SERIAL123", "stage": "device_pending"})
            return self._send(2, [0x02002003], wire.field(1, b"devsig") + wire.field(2, device_receipt.encode()))
        if ch == 0x8002 and kind == 0x02002004:
            self.owner_point = self.pending_app_key
            return self._send(2, [0x02002005])
        if ch == 0x8002 and kind == 0x02001000:
            fields = wire.ProtoFields(payload)
            ok = self.owner_point is not None and fields.bytes(1) == hashlib.sha256(self.owner_point).digest()
            if ok:
                d = digest(self.challenge, self.point, self.host_seed, self.host_point)
                ok = keys.verify_digest(keys.public_key_from_point(self.owner_point), fields.bytes(2, 64), d)
            if not ok:
                return self._send(2, [0x03001043])
            self.trusted_host = True
            proof_digest = digest(self.host_challenge, self.host_point, self.seed, self.point)
            proof = keys.sign_digest(self.identity_key, proof_digest)
            return self._send(2, [0x03001000]) + self._send(0x8003, [0x02001001],
                                                            wire.field(1, b"h") + wire.field(2, proof)
                                                            + wire.field(3, 1))
        if ch == 0x0003 and kind == 0x03001000:
            return b""  # host acknowledged our proof
        if ch == 0x8001 and kind == 0x02001000:
            if self.require_owner and not self.trusted_host:
                return self._send(1, [0x02001000], wire.field(1, 2) + wire.field(2, bytes(16)))
            return self._send(0x8001, [0x02001000], wire.field(1, 1) + wire.field(2, bytes([1]) * 16))
        if ch == 0x8003 and kind == 0x02000314:
            return self._send(3, [0x02000315], wire.field(1, 1) + wire.field(2, 1) + wire.field(4, b""))
        if ch & 0x7FFF == 5:
            request_id = wire.ProtoFields(payload).integer(1)
            if request_id == 4:
                self.streaming = False
                return self._send(5, [0x02000315], stream_reply(4, on=False))
            self.streaming = True
            return self._send(5, [0x02000315], stream_reply(request_id))
        if ch & 0x7FFF == 6:
            request_id = wire.ProtoFields(payload).integer(1)
            config = wire.field(10, 1 if self.left_handed else 0) + wire.field(2, 2048)
            return self._send(6, [0x02000315], wire.field(1, request_id) + wire.field(2, 1) + wire.field(6, config))
        if ch & 0x7FFF == 8:
            request_id = wire.ProtoFields(payload).integer(1)
            return self._send(8, [0x02000315], battery_reply(request_id))
        return b""

    # -- sensor data ------------------------------------------------------------
    def gesture(self, action: int, finger: int = 2, derived: int = 0, synthetic: int = 0) -> bytes:
        self.sequence += 1
        return self._send(0x8010, [0x0200020D], wire.field(1, self.sequence) + wire.field(2, self.stamp)
                          + wire.field(3, finger) + wire.field(4, action) + wire.field(5, derived)
                          + wire.field(12, synthetic))

    def gyro(self, x: int = 0, y: int = 0, z: int = 0, step_us: int = 7812) -> bytes:
        self.stamp += step_us
        return self._send(0x8011, [0x0200020F], wire.field(1, self.stamp) + wire.field(2, self.stamp)
                          + wire.field(3, struct.pack("<3h", x, y, z)))

    def orientation(self, w: float, x: float, y: float, z: float) -> bytes:
        return self._send(0x8012, [0x02000212], wire.field(1, self.stamp) + wire.field(2, self.stamp)
                          + wire.field(3, struct.pack("<4f", w, x, y, z)))
