import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bandcontrol.protocol import BandIdentityMismatchError, BandProtocolError, keys, wire  # noqa: E402
from bandcontrol.protocol.airshield import AirShieldCipher, AirShieldKeys, AirShieldReceiver  # noqa: E402
from bandcontrol.protocol.ceremony import EnrollmentIdentity, OwnershipCeremony  # noqa: E402
from bandcontrol.protocol.session import BandSession  # noqa: E402
from fake_band import FakeBand, battery_reply  # noqa: E402

FIRST = bytes.fromhex("40c9f748fb0f0ae8e0018675352ee743a1e58ccd288d25d27f6e72551887e4aad6fc68175e7287a1eee1")
SECOND = bytes.fromhex("4038cb0decaa0692b900d5962230f8734c8a3de4d262936261f1")


# -- crypto: same vectors as Kinesis' nativeCryptoMatchesIndependentPythonVectors -------------

def test_key_derivation_vector():
    k = AirShieldKeys.derive(bytes(range(32)), bytes(range(16)), bytes(range(32, 64)))
    assert k.encryption.hex() == "5080496832e72e0a4de90f22e7797a3c6277197b4bd29f296bd7142850db1998"
    assert k.mac == k.encryption


def test_stream_decrypt_byte_by_byte_with_control_records_and_counter_wrap():
    fixed = AirShieldKeys(bytes(range(32)), bytes(range(32)))
    receiver = AirShieldReceiver(AirShieldCipher(fixed, bytes(range(16)), 0xFFFFFFFF))
    data = FIRST + bytes([0x81, 0, 1, 2, 42, 43, 44]) + SECOND
    decoded = []
    for b in data:
        decoded += receiver.feed(bytes([b]))
    receiver.finish()
    assert decoded == [b"first block.....second block....", b"last block......"]
    assert receiver.cipher.counter == 1
    sender = AirShieldCipher(fixed, bytes(range(16)), 0xFFFFFFFF)
    assert sender.encrypt(decoded[0]) == FIRST
    assert sender.encrypt(decoded[1]) == SECOND


@pytest.mark.parametrize("index", [1, 12])
def test_bad_mac_releases_nothing_and_keeps_state(index):
    fixed = AirShieldKeys(bytes(range(32)), bytes(range(32)))
    bad = AirShieldReceiver(AirShieldCipher(fixed, bytes(range(16)), 0xFFFFFFFF))
    corrupted = bytearray(FIRST)
    corrupted[index] ^= 1
    with pytest.raises(BandProtocolError):
        bad.feed(bytes(corrupted))
    assert bad.cipher.counter == 0xFFFFFFFF and bad.cipher.iv == bytes(range(16))


def test_truncated_packet():
    fixed = AirShieldKeys(bytes(range(32)), bytes(range(32)))
    r = AirShieldReceiver(AirShieldCipher(fixed, bytes(range(16)), 0xFFFFFFFF))
    assert r.feed(FIRST[:-1]) == []
    with pytest.raises(BandProtocolError):
        r.finish()


def test_protobuf_rejects_malformed():
    with pytest.raises(BandProtocolError):
        wire.ProtoFields(bytes([0x08, 0x80]))
    with pytest.raises(BandProtocolError):
        wire.ProtoFields(bytes([0x08, 1, 0x08, 2])).required_integer(1)
    with pytest.raises(BandProtocolError):
        wire.ProtoFields(bytes([0x1A, 12, 1]))


def test_request_header_matches_kinesis():
    assert BandSession().request()[:12] == bytes.fromhex("806280018100000502000001")


def test_ecdsa_raw_roundtrip():
    k = keys.new_private_key()
    d = bytes(range(32))
    sig = keys.sign_digest(k, d)
    assert len(sig) == 64 and keys.verify_digest(k.public_key(), sig, d)
    assert not keys.verify_digest(k.public_key(), sig, bytes(32))


# -- full sessions against the simulated band ------------------------------------------------

def run(session: BandSession, band: FakeBand, data: bytes, at: float = 100.0, chunk: int = 0):
    """Feed band bytes into the session and shuttle replies until quiet. Returns events."""
    events = []
    pending = data
    while pending:
        pieces = [pending] if not chunk else [pending[i:i + chunk] for i in range(0, len(pending), chunk)]
        outgoing = b""
        for piece in pieces:
            out, ev = session.feed(piece, at)
            outgoing += out
            events += ev
        pending = band.receive(outgoing) if outgoing else b""
    return events


def connect(session, band, chunk=0):
    return run(session, band, band.receive(session.request()), chunk=chunk)


@pytest.mark.parametrize("chunk", [0, 1, 7])
def test_legacy_startup_reaches_streaming(chunk):
    band = FakeBand()
    session = BandSession()
    events = connect(session, band, chunk)
    kinds = [e.kind for e in events]
    assert "connected" in kinds
    assert session.streams_enabled
    assert session.hand == "right"
    assert ("handedness", "right") in [(e.kind, e.value) for e in events]
    # The subscription asks for gestures, gyro and orientation, on channel 0x8005.
    asks = [f for f in band.received if f.channel == 0x8005]
    ask = wire.ProtoFields(wire.ProtoFields(asks[1].payload).bytes(4))
    assert [ask.integer(n) for n in (3, 6, 8)] == [1, 1, 1]


def test_gestures_gyro_orientation_decode():
    band = FakeBand(left_handed=True)
    session = BandSession()
    connect(session, band)
    assert session.hand == "left"
    ev = run(session, band, band.gesture(action=3, finger=2, derived=1))  # index tap / singleTap
    g = [e.value for e in ev if e.kind == "gesture"][0]
    assert (g.finger, g.action, g.derived_action) == ("index", "tap", "singleTap")
    ev = run(session, band, band.gyro(1000, -5, 7))
    gy = [e.value for e in ev if e.kind == "gyro"][0]
    assert gy[1] == (1000.0, -5.0, 7.0)
    ev = run(session, band, band.orientation(0.5, -0.5, 0.5, 0.5))
    q = [e.value for e in ev if e.kind == "orientation"][0]
    assert q[1] == (0.5, -0.5, 0.5, 0.5)


def test_dial_turns_while_index_pinch_held():
    band = FakeBand()
    session = BandSession()
    connect(session, band)
    t = 100.0
    events = []
    for _ in range(5):
        t += 0.0078
        events += run(session, band, band.gyro(0, 0, 0), at=t)
    events += run(session, band, band.gesture(action=1, finger=2), at=t)  # index press
    for _ in range(80):
        t += 0.0078
        events += session.tick(t)
        events += run(session, band, band.gyro(2000, 0, 0), at=t)
    assert ("dial_state", True) in [(e.kind, e.value) for e in events]
    turns = [e.value for e in events if e.kind == "dial_turn"]
    assert turns and sum(turns) > 5
    events = run(session, band, band.gesture(action=2, finger=2), at=t)  # release
    assert ("dial_state", False) in [(e.kind, e.value) for e in events]


def test_battery_query_and_stop():
    band = FakeBand()
    session = BandSession()
    connect(session, band)
    q = session.query_battery_status(100)
    ev = run(session, band, band.receive(q))
    status = [e.value for e in ev if e.kind == "battery_status"][0]
    assert (status.level, status.charging) == (84, True)
    assert BandSession.parse_battery(battery_reply(1, charging=None)).charging is None
    with pytest.raises(BandProtocolError):
        BandSession.parse_battery(battery_reply(1, level=101))
    run(session, band, band.receive(session.stop()))
    assert session.stop_acknowledged


def test_enrolled_trust_flow_with_band_key_verification():
    app = keys.new_private_key()
    band = FakeBand(owner_point=keys.public_point(app), require_owner=True)
    identity = EnrollmentIdentity(app, band.identity_key.public_key())
    session = BandSession(enrollment=identity)
    events = connect(session, band)
    assert band.trusted_host
    assert "connected" in [e.kind for e in events]


def test_enrolled_trust_rejects_wrong_band_key():
    app = keys.new_private_key()
    band = FakeBand(owner_point=keys.public_point(app))
    identity = EnrollmentIdentity(app, keys.new_private_key().public_key())  # wrong band key
    with pytest.raises(BandProtocolError):
        connect(BandSession(enrollment=identity), band)


def test_band_owned_by_other_key_is_reported():
    band = FakeBand(owner_point=keys.public_point(keys.new_private_key()))
    with pytest.raises(BandIdentityMismatchError):
        connect(BandSession(enrollment=EnrollmentIdentity(keys.new_private_key())), band)


def test_ownership_ceremony_end_to_end():
    band = FakeBand(pairing_mode=True, require_owner=True)
    ceremony = OwnershipCeremony()
    session = BandSession(ceremony=ceremony)
    events = connect(session, band)
    http = [e.value for e in events if e.kind == "ceremony_http"]
    assert http and http[0][0] == "pair_request"
    request = http[0][1]
    assert request.identity.serial == "SERIAL123" and request.nonce == band.nonce
    # A fake Meta server: put the app key into the pending receipt for the band.
    pending = json.dumps({"app_pubkey_hex": request.app_public_key.hex()})
    events = run(session, band, band.receive(session.ceremony_pair_request_completed(b"sig", pending)))
    http = [e.value for e in events if e.kind == "ceremony_http"]
    assert http and http[0][0] == "pair"
    events = run(session, band, band.receive(
        session.ceremony_pair_completed(b"finalsig", "{\"final\":1}", band.device_public_point())))
    kinds = [e.kind for e in events]
    assert "enrolled" in kinds and "connected" in kinds
    enrolled = [e.value for e in events if e.kind == "enrolled"][0]
    assert keys.public_point(enrolled.private_key) == band.owner_point
    # The next connection uses the stored identity directly.
    band2 = FakeBand(owner_point=band.owner_point, require_owner=True)
    band2.identity_key = band.identity_key
    assert "connected" in [e.kind for e in connect(BandSession(enrollment=enrolled), band2)]
