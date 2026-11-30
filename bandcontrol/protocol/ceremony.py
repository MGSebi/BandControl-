"""The BLE side of the one-time ownership ceremony (port of Kinesis OwnershipCeremony.swift).

The band only trusts an owner whose receipt Meta's server has signed. The
ceremony reads the band identity, gets a nonce, and relays two receipts
between the band and graph.facebook-hardware.com (see meta.pair_client).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import keys, wire
from .errors import BandProtocolError


@dataclass
class BandIdentityInfo:
    device_certificate: bytes
    serial: str
    secondary_certificate: bytes


@dataclass
class PairRequestData:
    identity: BandIdentityInfo
    nonce: bytes
    app_public_key: bytes


@dataclass
class PairData:
    receipt: str
    signature: bytes


@dataclass
class EnrollmentIdentity:
    """The owner key this PC uses to prove itself, and the band's key if known."""
    private_key: object  # ec.EllipticCurvePrivateKey
    band_public_key: object | None = None  # ec.EllipticCurvePublicKey


FACTORY_RESET_HINT = "Knopf am Band ca. 16 Sekunden gedrückt halten"


def failure_message(code: int) -> str:
    messages = {
        0x1040: "Das Band hat den Besitz-Beleg abgelehnt.",
        0x1041: "Das Band hat die Besitz-Challenge abgelehnt.",
        0x1042: ("Das Band gehört zu einem anderen Meta-Konto. Melde dich mit diesem Konto an "
                 f"oder setze das Band zurück ({FACTORY_RESET_HINT})."),
        0x1043: "Das Band hat die Identität dieses PCs abgelehnt.",
        0x1044: "Das Band hat eine Signatur abgelehnt.",
        0x1045: "Das Band hat den Zeitstempel des Belegs abgelehnt (PC-Uhrzeit prüfen).",
        0xC001: "Das Band bietet keinen Identitätsdienst an.",
        0xC004: "Das Band konnte die Besitz-Anfrage nicht lesen.",
    }
    if code in (0xD001, 0xD004, 0xD021):
        return "Das Band konnte die Besitz-Anfrage nicht lesen."
    return messages.get(code, f"Das Band hat einen Besitz-Fehler gemeldet ({code:x}).")


class OwnershipCeremony:
    STAGES = ("identity_read", "skip_challenge", "start_change_owner", "pair", "finish_change_owner", "done")

    def __init__(self, app_private_key=None):
        self.stage = "identity_read"
        self.app_private_key = app_private_key or keys.new_private_key()
        self.identity: BandIdentityInfo | None = None
        self.nonce: bytes | None = None
        self._device_public_key: bytes | None = None

    @property
    def app_public_key(self) -> bytes:
        return keys.public_point(self.app_private_key)

    def start(self) -> bytes:
        if self.stage != "identity_read":
            raise BandProtocolError("The enrollment is past its identity read")
        return wire.frame(0x8002, [0x81000024, 0x02003000])

    def identity_read(self, payload: bytes) -> bytes:
        if self.stage != "identity_read":
            raise BandProtocolError("The band sent an unexpected identity response")
        fields = wire.ProtoFields(payload)
        certificate = fields.bytes(1)
        serial_bytes = fields.bytes(2)
        secondary = fields.bytes(5)
        try:
            serial = serial_bytes.decode("ascii")
        except UnicodeDecodeError:
            serial = ""
        if len(certificate) <= 256 or len(secondary) <= 256 or not serial:
            raise BandProtocolError("Das Band hat keine brauchbare Identität gemeldet")
        self.identity = BandIdentityInfo(certificate, serial, secondary)
        self.stage = "skip_challenge"
        return wire.frame(0x8002, [0x02002000])

    def skip_challenge(self, payload: bytes) -> PairRequestData:
        if self.stage != "skip_challenge" or self.identity is None:
            raise BandProtocolError("The band sent an unexpected challenge response")
        self.nonce = wire.ProtoFields(payload).bytes(1, 16)
        self.stage = "start_change_owner"
        return PairRequestData(self.identity, self.nonce, self.app_public_key)

    def pair_request_completed(self, signature: bytes, receipt: str) -> bytes:
        if self.stage != "start_change_owner":
            raise BandProtocolError("The enrollment isn't waiting for its claim")
        if not signature or not receipt:
            raise BandProtocolError("The server didn't return a pending ownership receipt")
        self.stage = "pair"
        return wire.frame(0x8002, [0x02002002],
                          wire.field(1, signature) + wire.field(2, receipt.encode("utf-8")))

    def start_change_owner(self, payload: bytes) -> PairData:
        if self.stage != "pair":
            raise BandProtocolError("The band sent an unexpected ownership response")
        fields = wire.ProtoFields(payload)
        signature = fields.bytes(1)
        try:
            receipt = fields.bytes(2).decode("utf-8")
        except UnicodeDecodeError:
            receipt = ""
        if not receipt:
            raise BandProtocolError("The band didn't return its pending ownership receipt")
        self.stage = "finish_change_owner"
        return PairData(receipt, signature)

    def pair_completed(self, signature: bytes, receipt: str, device_public_key: bytes | None) -> bytes:
        if self.stage != "finish_change_owner":
            raise BandProtocolError("The enrollment isn't waiting for its final receipt")
        if not signature or not receipt:
            raise BandProtocolError("The server didn't return a final ownership receipt")
        self._device_public_key = device_public_key
        self.stage = "done"
        return wire.frame(0x8002, [0x02002004],
                          wire.field(1, signature) + wire.field(2, receipt.encode("utf-8")))

    def complete(self, words: list[int], payload: bytes) -> EnrollmentIdentity:
        if self.stage != "done":
            raise BandProtocolError("The enrollment isn't ready to finish")
        if words != [0x02002005] or payload:
            raise BandProtocolError("The band didn't confirm the ownership change")
        band_key = None
        if self._device_public_key and len(self._device_public_key) == 64:
            band_key = keys.public_key_from_point(self._device_public_key)
        return EnrollmentIdentity(self.app_private_key, band_key)
