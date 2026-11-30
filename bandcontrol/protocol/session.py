"""The band handshake, owner trust, input subscription and decoding.

Port of Kinesis BandSession.swift (raw EMG, model capture and live motion
switching are left out: gestures, gyro and orientation are always on).

Usage: write `request()` to the L2CAP channel, then pass every received chunk
to `feed()`; write back whatever it returns and act on the events. Call
`tick()` about every 50 ms.
"""

from __future__ import annotations

import hashlib
import logging
import math
import struct
from dataclasses import dataclass
from typing import Any

from . import keys, wire
from .airshield import AirShieldCipher, AirShieldKeys, AirShieldReceiver
from .ceremony import EnrollmentIdentity, OwnershipCeremony, PairData, PairRequestData, failure_message
from .errors import BandIdentityMismatchError, BandProtocolError
from .gestures import ACTIONS, DERIVED, FINGERS, BandGesture, PinchDial, name_of

log = logging.getLogger("bandcontrol.protocol")

STREAM_CHANNEL = 0x8005
CONFIGURATION_CHANNEL = 0x8006
BATTERY_CHANNEL = 0x8008
OPEN_INPUT_SERVICE = [0x8100CE56, 0x02000314]
STREAM_FIELDS = [3, 6, 8]  # gestures, gyro, orientation quaternion


@dataclass
class Event:
    kind: str
    value: Any = None
    at: float = 0.0


@dataclass
class BatteryStatus:
    level: int
    charging: bool | None


def _trust_digest(challenge: bytes, receiver: bytes, seed: bytes, sender: bytes) -> bytes:
    """SHA256(SHA256(receiver challenge || receiver key) || SHA256(sender seed || sender key))."""
    return hashlib.sha256(hashlib.sha256(challenge + receiver).digest()
                          + hashlib.sha256(seed + sender).digest()).digest()


class BandSession:
    def __init__(self, enrollment: EnrollmentIdentity | None = None, ceremony: OwnershipCeremony | None = None):
        self._private_key = keys.new_private_key()
        self._challenge = keys.random_bytes(16)
        self._seed = keys.random_bytes(32)
        self._iv = keys.random_bytes(16)
        self._base = int.from_bytes(keys.random_bytes(4), "little")
        self._peer_key: bytes | None = None
        self._peer_challenge: bytes | None = None
        self._peer_seed: bytes | None = None
        self._pending = bytearray()
        self._transmitter: AirShieldCipher | None = None
        self._receiver: AirShieldReceiver | None = None
        self._datax = wire.DataXReceiver()
        self._channel_types: dict[int, int] = {}
        self._dial = PinchDial()
        self._emitted_engagement = False
        self._dial_pending = 0.0
        self._last_dial = -math.inf
        self._last_heartbeat = -math.inf
        self._streaming = False
        self._stopping = False
        self.stop_acknowledged = False
        self.authenticated_packets = 0
        self.motion_messages = 0
        self.streams_enabled = False
        self._battery_channel_opened = False
        self._battery_request_id = 0
        self._battery_request: tuple[int, float] | None = None
        self._battery_unavailable = False
        self._setup_stage = "link"  # link, ceremony, identity, device_info, input
        self._enrollment = enrollment
        self._ceremony = ceremony
        self._app_trusted = False
        self._band_trusted = False
        self._end_link_sent = False
        self._configuration_id = 0
        self._hand_request: tuple[int, float] | None = None
        self.hand: str | None = None  # "left" / "right"
        self._startup_frames = 0

    # -- outgoing --------------------------------------------------------

    @property
    def public_key(self) -> bytes:
        return keys.public_point(self._private_key)

    @property
    def setup_stage(self) -> str:
        return self._setup_stage

    def request(self) -> bytes:
        return wire.frame(0x8001, [0x81000005, 0x02000001],
                          wire.field(1, self.public_key) + wire.field(2, self._challenge) + wire.field(3, 0)
                          + wire.field(4, 31) + wire.field(7, 16))

    def _encrypt(self, data: bytes) -> bytes:
        if self._transmitter is None:
            raise BandProtocolError("Band encryption is not ready")
        return self._transmitter.encrypt(data)

    def _end_link_setup(self) -> bytes:
        return self._encrypt(wire.frame(0x8001, [0x02001000],
                                        wire.field(1, 1) + wire.field(2, keys.random_bytes(16))))

    def _device_info_query(self) -> bytes:
        return self._encrypt(wire.frame(0x8003, OPEN_INPUT_SERVICE, wire.field(1, 1) + wire.field(3, b"")))

    def _stream_control(self) -> bytes:
        return b"".join(wire.field(n, 1) for n in STREAM_FIELDS)

    def _stream_request(self, request_id: int, enabled: bool | None) -> bytes:
        if enabled is True:
            control = self._stream_control()
        elif enabled is False:
            control = b"".join(wire.field(n, 0) for n in STREAM_FIELDS)
        else:
            control = b""
        return self._encrypt(wire.frame(STREAM_CHANNEL, OPEN_INPUT_SERVICE if request_id == 2 else [],
                                        wire.field(1, request_id) + wire.field(4, control)))

    def _request_hand(self, at: float) -> bytes:
        request_id = self._configuration_id + 1
        # ConfigReq.is_left_handed is field 10. An empty ConfigReq reads current settings.
        data = self._encrypt(wire.frame(CONFIGURATION_CHANNEL, OPEN_INPUT_SERVICE if self._configuration_id == 0 else [],
                                        wire.field(1, request_id) + wire.field(5, b"")))
        self._configuration_id = request_id
        self._hand_request = (request_id, at + 5)
        return data

    def query_battery_status(self, at: float) -> bytes:
        if not self.streams_enabled or self._stopping or self._battery_unavailable or self._battery_request:
            return b""
        self._battery_request_id += 1
        self._battery_request = (self._battery_request_id, at + 3)
        words = [] if self._battery_channel_opened else OPEN_INPUT_SERVICE
        self._battery_channel_opened = True
        return self._encrypt(wire.frame(BATTERY_CHANNEL, words,
                                        wire.field(1, self._battery_request_id) + wire.field(2, b"")))

    def query_stream_state(self) -> bytes:
        """Read the existing subscription's status when sensor traffic goes quiet."""
        if not self.streams_enabled or self._stopping:
            return b""
        return self._stream_request(5, None)

    def stop(self) -> bytes:
        if self._stopping:
            return b""
        self._stopping = True
        self._hand_request = None
        self._battery_request = None
        if self._transmitter is None or self._setup_stage != "input":
            return b""
        return self._stream_request(4, False)

    def _enable_trust(self, identity: EnrollmentIdentity, service_open: bool = False) -> bytes:
        if self._peer_key is None or self._peer_challenge is None:
            raise BandProtocolError("Band encryption is not ready")
        digest = _trust_digest(self._peer_challenge, self._peer_key, self._seed, self.public_key)
        signature = keys.sign_digest(identity.private_key, digest)
        identity_point = keys.public_point(identity.private_key)
        return wire.frame(0x8002, [0x02001000] if service_open else [0x81000024, 0x02001000],
                          wire.field(1, hashlib.sha256(identity_point).digest()) + wire.field(2, signature))

    # -- ceremony resume -------------------------------------------------

    def ceremony_pair_request_completed(self, signature: bytes, receipt: str) -> bytes:
        if self._ceremony is None:
            raise BandProtocolError("No enrollment is running")
        return self._encrypt(self._ceremony.pair_request_completed(signature, receipt))

    def ceremony_pair_completed(self, signature: bytes, receipt: str, device_public_key: bytes | None) -> bytes:
        if self._ceremony is None:
            raise BandProtocolError("No enrollment is running")
        return self._encrypt(self._ceremony.pair_completed(signature, receipt, device_public_key))

    # -- incoming --------------------------------------------------------

    def feed(self, data: bytes, at: float) -> tuple[bytes, list[Event]]:
        self._pending += data
        outgoing = bytearray()
        events: list[Event] = []
        while self._receiver is None and len(self._pending) >= 4:
            if not self._pending[0] & 0x80:
                raise BandProtocolError("Unexpected bytes before band encryption")
            size = (wire.be16(self._pending, 0) & 0x7FFF) + 4
            if size < 8:
                raise BandProtocolError("Invalid band setup length")
            if len(self._pending) < size:
                break
            frame = bytes(self._pending[:size])
            del self._pending[:size]
            offset = 8 if frame[2] & 0x80 else 4
            if size < offset + 4:
                raise BandProtocolError("Truncated band setup header")
            kind = wire.be32(frame, offset)
            fields = wire.ProtoFields(frame[offset + 4:])
            point = fields.bytes(1, 64)
            keys.public_key_from_point(point)  # validates the point
            if kind == 0x02000001:
                if self._peer_key is not None or fields.integer(3) != 0 or fields.integer(4) != 3:
                    raise BandProtocolError("Unsupported band encryption parameters")
                self._peer_key = point
                self._peer_challenge = fields.bytes(2, 16)
                outgoing += wire.frame(1, [0x02000002],
                                       wire.field(1, self.public_key) + wire.field(2, self._seed)
                                       + wire.field(3, self._iv) + wire.field(4, self._base) + wire.field(5, 3))
            elif kind == 0x02000002:
                if point != self._peer_key or self._peer_challenge is None or fields.integer(5) != 3:
                    raise BandProtocolError("Unexpected band encryption response")
                secret = keys.shared_secret(self._private_key, point)
                self._peer_seed = fields.bytes(2, 32)
                peer_iv = fields.bytes(3, 16)
                peer_counter = fields.integer(4)
                if peer_counter > 0xFFFFFFFF:
                    raise BandProtocolError("Invalid band packet counter")
                self._transmitter = AirShieldCipher(
                    AirShieldKeys.derive(secret, self._peer_challenge, self._seed), self._iv, self._base)
                self._receiver = AirShieldReceiver(AirShieldCipher(
                    AirShieldKeys.derive(secret, self._challenge, self._peer_seed), peer_iv, peer_counter))
                if self._ceremony is not None:
                    # Enrollment runs the ownership ceremony instead of the identity queries.
                    self._setup_stage = "ceremony"
                    outgoing += self._encrypt(self._ceremony.start())
                elif self._enrollment is not None:
                    # Enrolled startup replaces the empty identity query with an EnableTrust proof.
                    self._setup_stage = "identity"
                    outgoing += self._encrypt(self._enable_trust(self._enrollment))
                else:
                    # Legacy startup: empty identity query, then complete link setup.
                    outgoing += self._encrypt(wire.frame(0x8002, [0x81000024, 0x02003000]))
                    outgoing += self._end_link_setup()
            else:
                raise BandProtocolError("Unrecognized band setup message")
        if self._receiver is not None and self._pending:
            records = self._receiver.feed(bytes(self._pending))
            self._pending.clear()
            for plaintext in records:
                self.authenticated_packets += 1
                for frame in self._datax.feed(plaintext):
                    events += self._input(frame, at, outgoing)
                if self._streaming and not self._stopping and at - self._last_heartbeat >= 0.2:
                    self._last_heartbeat = at
                    events.append(Event("heartbeat", at=at))
        return bytes(outgoing), events

    def tick(self, at: float) -> list[Event]:
        self._dial.tick(at)
        events = self._engagement_events(at)
        if self._hand_request and at >= self._hand_request[1] and not self._stopping:
            self._hand_request = None
            self.hand = None
            events.append(Event("handedness_failure", "Die Hand-Einstellung des Bands kam nicht an.", at))
        if self._battery_request and at >= self._battery_request[1] and not self._stopping:
            self._battery_request = None
            events.append(Event("battery_status", None, at))
        return events

    def _engagement_events(self, at: float) -> list[Event]:
        if self._dial.engaged == self._emitted_engagement:
            return []
        self._emitted_engagement = self._dial.engaged
        self._dial_pending = 0.0
        self._last_dial = -math.inf
        return [Event("dial_state", self._dial.engaged, at)]

    def _receive_ceremony(self, frame: wire.DataXFrame, at: float, outgoing: bytearray) -> list[Event]:
        ceremony = self._ceremony
        kind = frame.kind
        if ceremony is None or kind is None:
            return []
        if kind & 0xFF000000 == 0x03000000:
            raise BandProtocolError(failure_message(kind & 0xFFFFFF))
        if kind == 0x02003001:
            outgoing += self._encrypt(ceremony.identity_read(frame.payload))
            return [Event("ceremony_stage", "Band-Identität wird gelesen", at)]
        if kind == 0x02002001:
            request: PairRequestData = ceremony.skip_challenge(frame.payload)
            return [Event("ceremony_stage", "Band wird beansprucht", at),
                    Event("ceremony_http", ("pair_request", request), at)]
        if kind == 0x02002003:
            pair: PairData = ceremony.start_change_owner(frame.payload)
            return [Event("ceremony_stage", "Besitz wird bestätigt", at),
                    Event("ceremony_http", ("pair", pair), at)]
        if kind == 0x02002005:
            identity = ceremony.complete(frame.words, frame.payload)
            self._enrollment = identity
            self._app_trusted = False
            self._band_trusted = False
            self._end_link_sent = False
            self._setup_stage = "identity"
            outgoing += self._encrypt(self._enable_trust(identity, service_open=True))
            return [Event("enrolled", identity, at), Event("ceremony_stage", "Vertrauen wird aufgebaut", at)]
        return []

    def _receive_identity(self, frame: wire.DataXFrame, outgoing: bytearray) -> list[Event]:
        kind = frame.kind
        if kind is None:
            return []
        if kind & 0xFF000000 == 0x03000000 and frame.channel == 2:
            if kind != 0x03001000:
                if kind == 0x03001043:
                    raise BandIdentityMismatchError(
                        "Das Band ist mit einem anderen Schlüssel gekoppelt. Band neu koppeln.")
                raise BandIdentityMismatchError(f"Das Band hat die gespeicherte Identität abgelehnt ({kind:x}).")
            self._app_trusted = True
        elif kind == 0x02001001 and frame.channel & 0x8000:
            if self._band_trusted:
                raise BandProtocolError("The band sent a duplicate identity proof")
            fields = wire.ProtoFields(frame.payload)
            if self._peer_key is None or self._peer_seed is None:
                raise BandProtocolError("Band encryption is not ready")
            signature = fields.bytes(2, 64)
            band_key = self._enrollment.band_public_key if self._enrollment else None
            if band_key is not None:
                digest = _trust_digest(self._challenge, self.public_key, self._peer_seed, self._peer_key)
                if not keys.verify_digest(band_key, signature, digest):
                    raise BandProtocolError("Der Identitätsnachweis des Bands war ungültig. Neu verbinden.")
            self._band_trusted = True
            outgoing += self._encrypt(wire.frame(frame.channel & 0x7FFF, [0x03001000]))
        elif kind == 0x02001000 and frame.channel == 0x8001 and self._end_link_sent:
            fields = wire.ProtoFields(frame.payload)
            if fields.required_integer(1) != 1 or len(fields.bytes(2)) != 16:
                raise BandProtocolError("Unexpected band link setup response")
            self._setup_stage = "device_info"
            outgoing += self._device_info_query()
            return []
        else:
            return []
        if self._app_trusted and self._band_trusted and not self._end_link_sent:
            self._end_link_sent = True
            outgoing += self._end_link_setup()
        return []

    def _receive_hand(self, fields: wire.ProtoFields, at: float) -> list[Event]:
        request = self._hand_request
        if request is None or fields.integer(1) != request[0]:
            return []
        self._hand_request = None
        if at >= request[1] or fields.integer(2) != 1 or not fields.contains(6):
            self.hand = None
            return [Event("handedness_failure", "Das Band hat seine Hand-Einstellung nicht gemeldet.", at)]
        config = wire.ProtoFields(fields.bytes(6))
        if not config.contains(10) or config.integer(10) > 1:
            self.hand = None
            return [Event("handedness_failure", "Das Band hat seine Hand-Einstellung nicht gemeldet.", at)]
        self.hand = "left" if config.integer(10) == 1 else "right"
        return [Event("handedness", self.hand, at)]

    @staticmethod
    def parse_battery(payload: bytes) -> BatteryStatus:
        """BatteryInfoResp.batteryData: rpc field 3 -> response field 1 -> level (1), charging (2)."""
        rpc = wire.ProtoFields(payload)
        if rpc.required_integer(2) != 1:
            raise BandProtocolError("Battery status unavailable")
        response = wire.ProtoFields(rpc.bytes(3))
        battery = wire.ProtoFields(response.bytes(1))
        level = battery.required_integer(1)
        if level > 100:
            raise BandProtocolError("Invalid battery level")
        charging = None
        if battery.contains(2):
            value = battery.required_integer(2)
            if value > 1:
                raise BandProtocolError("Invalid charging flag")
            charging = value == 1
        return BatteryStatus(level, charging)

    def _battery(self, payload: bytes) -> BatteryStatus | None:
        try:
            return self.parse_battery(payload)
        except BandProtocolError:
            return None

    def _input(self, frame: wire.DataXFrame, at: float, outgoing: bytearray) -> list[Event]:
        if frame.kind is not None:
            if len(self._channel_types) >= 1024 and frame.channel not in self._channel_types:
                raise BandProtocolError("Too many band input channels")
            self._channel_types[frame.channel] = frame.kind
        kind = self._channel_types.get(frame.channel)
        if kind is None:
            return []
        if not self._streaming and self._startup_frames < 16:
            self._startup_frames += 1
            log.debug("Band startup response: channel %#x, type %#x, %d payload bytes",
                      frame.channel, kind, len(frame.payload))
        stopping = self._stopping
        if self._ceremony is not None and self._setup_stage == "ceremony" and not stopping:
            return self._receive_ceremony(frame, at, outgoing)
        if self._enrollment is not None and self._setup_stage == "identity" and not stopping:
            return self._receive_identity(frame, outgoing)
        if kind == 0x02001000 and frame.channel == 0x8001 and self._setup_stage == "link" and not stopping:
            if wire.ProtoFields(frame.payload).required_integer(1) != 1:
                raise BandProtocolError("Das Band konnte die Verbindung nicht fertig einrichten.")
            self._setup_stage = "device_info"
            outgoing += self._device_info_query()
            return []
        if frame.channel & 0x7FFF == BATTERY_CHANNEL & 0x7FFF and not stopping:
            if kind == 0x0300C001:
                self._battery_request = None
                self._battery_unavailable = True
                return [Event("battery_status", None, at)]
            if kind == 0x02000315 and self._battery_request:
                try:
                    if wire.ProtoFields(frame.payload).required_integer(1) != self._battery_request[0]:
                        return []
                except BandProtocolError:
                    return []
                self._battery_request = None
                return [Event("battery_status", self._battery(frame.payload), at)]
            return []
        if kind == 0x0300C001 and not stopping:
            if frame.channel == 3 and self._setup_stage == "device_info":
                raise BandProtocolError("Das Band hat die Gesten-Einrichtung abgelehnt.")
            if frame.channel == 5 and self._setup_stage == "input":
                raise BandProtocolError("Das Band hat das Eingabe-Abo abgelehnt.")
            if frame.channel == 6 and self._hand_request:
                self._hand_request = None
                self.hand = None
                return [Event("handedness_failure", "Das Band konnte seine Hand-Einstellung nicht melden.", at)]
            return []
        # Ignore unrelated services without trying to interpret their protobuf schema.
        if kind not in (0x02000315, 0x0200020A, 0x0200020D, 0x0200020F, 0x02000212):
            return []
        if kind == 0x02000315 and frame.channel == 3 and self._setup_stage == "device_info" and not stopping:
            fields = wire.ProtoFields(frame.payload)
            if fields.required_integer(1) != 1:
                return []
            if fields.required_integer(2) != 1:
                raise BandProtocolError("Das Band hat die Gesten-Einrichtung abgelehnt.")
            self._setup_stage = "input"
            outgoing += self._stream_request(2, None)
            outgoing += self._stream_request(3, True)
            outgoing += self._request_hand(at)
            return []
        if self._setup_stage != "input":
            return []
        if kind == 0x02000315 and frame.channel & 0x7FFF == CONFIGURATION_CHANNEL & 0x7FFF:
            return [] if stopping else self._receive_hand(wire.ProtoFields(frame.payload), at)
        if kind == 0x02000315 and frame.channel != STREAM_CHANNEL & 0x7FFF:
            return []
        if kind == 0x02000315:
            fields = wire.ProtoFields(frame.payload)
            request = fields.integer(1)
            if request in (3, 5):
                if stopping:
                    return []
                if fields.integer(2) != 1:
                    raise BandProtocolError("Das Band hat das Eingabe-Abo abgelehnt.")
                flags = wire.ProtoFields(fields.bytes(5))
                self.streams_enabled = all(flags.contains(n) and flags.integer(n) == 1 for n in STREAM_FIELDS)
                if not self.streams_enabled:
                    raise BandProtocolError("Das Eingabe-Abo des Bands wurde beendet.")
                if not self._streaming:
                    self._streaming = True
                    return [Event("connected", at=at)]
            elif request == 4 and fields.integer(2) == 1 and fields.contains(5):
                flags = wire.ProtoFields(fields.bytes(5))
                self.stop_acknowledged = all(flags.contains(n) and flags.integer(n) == 0 for n in STREAM_FIELDS)
            return []
        if stopping or kind == 0x0200020A:
            return []
        fields = wire.ProtoFields(frame.payload)
        sequence = fields.required_integer(1)
        timestamp = fields.required_integer(2)
        events: list[Event] = []
        if kind == 0x0200020D:
            gesture = BandGesture(
                sequence=sequence, timestamp_us=timestamp,
                finger=name_of(fields.integer(3), FINGERS),
                action=name_of(fields.integer(4), ACTIONS),
                derived_action=name_of(fields.integer(5), DERIVED),
                synthetic=fields.integer(12) != 0, received_at=at)
            events.append(Event("gesture", gesture, at))
            self._dial.gesture(gesture, at)
            events += self._engagement_events(at)
        else:
            raw = fields.bytes(3, 6 if kind == 0x0200020F else 16)
            self.motion_messages += 1
            if not self._streaming:
                self._streaming = True
                events += [Event("connected", at=at), Event("heartbeat", at=at)]
                self._last_heartbeat = at
            if kind == 0x0200020F:
                values = tuple(float(v) for v in struct.unpack("<3h", raw))
                delta = self._dial.gyro(timestamp, values, at)
                events += self._engagement_events(at)
                events.append(Event("gyro", (timestamp, values), at))
                if delta is not None:
                    self._dial_pending += delta
                    if at - self._last_dial >= 0.02:
                        events.append(Event("dial_turn", self._dial_pending, at))
                        self._last_dial = at
                        self._dial_pending = 0.0
            else:
                quaternion = struct.unpack("<4f", raw)
                norm = sum(v * v for v in quaternion)
                if not all(math.isfinite(v) for v in quaternion) or not 0.9 <= norm <= 1.1:
                    raise BandProtocolError("Invalid band orientation sample")
                events.append(Event("orientation", (timestamp, quaternion), at))
        events.append(Event("data_seen", at=at))
        return events
