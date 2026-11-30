"""AirShield link encryption (port of Kinesis AirShield.swift).

AES-256-CBC with a chained IV, authenticated with a truncated HMAC-SHA256 over
a little-endian packet counter. Only the parameter-3 key derivation, which the
band negotiates, is implemented.
"""

from __future__ import annotations

import hashlib
import hmac

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .errors import BandProtocolError


class AirShieldKeys:
    def __init__(self, encryption: bytes, mac: bytes):
        self.encryption = encryption
        self.mac = mac

    @classmethod
    def derive(cls, secret: bytes, challenge: bytes, seed: bytes) -> "AirShieldKeys":
        if len(secret) != 32 or len(challenge) != 16 or len(seed) != 32:
            raise BandProtocolError("Invalid AirShield key material")
        hashed = hashlib.sha256(secret).digest()
        salt = hashlib.sha256(hashed + challenge + seed).digest()
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"AirShield").derive(hashed)
        return cls(key, key)


def _crypt(data: bytes, key: bytes, iv: bytes, encrypt: bool) -> bytes:
    if len(key) != 32 or len(iv) != 16 or not data or len(data) % 16:
        raise BandProtocolError("Invalid AES block shape")
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    op = cipher.encryptor() if encrypt else cipher.decryptor()
    return op.update(data) + op.finalize()


class AirShieldCipher:
    def __init__(self, keys: AirShieldKeys, iv: bytes, counter: int):
        self.keys = keys
        self.iv = bytes(iv)
        self.counter = counter & 0xFFFFFFFF

    def encrypt(self, frame: bytes) -> bytes:
        count = (16 - len(frame) % 16) % 16
        padded = bytes(frame) + bytes([0xC0 + count]) * count
        if not padded or len(padded) > 4096:
            raise BandProtocolError("AirShield frame too large")
        ciphertext = _crypt(padded, self.keys.encryption, self.iv, True)
        body = bytes([len(ciphertext) // 16 - 1]) + ciphertext
        tag = hmac.new(self.keys.mac, self.counter.to_bytes(4, "little") + body, hashlib.sha256).digest()
        self.iv = ciphertext[-16:]
        self.counter = (self.counter + 1) & 0xFFFFFFFF
        return b"\x40" + tag[:8] + body

    def decrypt(self, packet: bytes) -> bytes:
        expected = hmac.new(self.keys.mac, self.counter.to_bytes(4, "little") + packet[9:], hashlib.sha256).digest()
        # Compare every byte before decrypting. No unauthenticated plaintext leaves this type.
        if not hmac.compare_digest(expected[:8], packet[1:9]):
            raise BandProtocolError("Band packet authentication failed")
        ciphertext = packet[10:]
        plaintext = _crypt(ciphertext, self.keys.encryption, self.iv, False)
        self.iv = ciphertext[-16:]
        self.counter = (self.counter + 1) & 0xFFFFFFFF
        return plaintext


class AirShieldReceiver:
    """Splits the band's byte stream into AirShield records and decrypts them."""

    def __init__(self, cipher: AirShieldCipher):
        self.cipher = cipher
        self._pending = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self._pending += data
        plaintext: list[bytes] = []
        p = self._pending
        while p:
            marker = p[0]
            if marker in (0x81, 0x82) and len(p) >= 2 and p[1] <= 1:
                del p[:2]
                continue
            if marker in (0x01, 0x02):
                if len(p) < 2:
                    break
                size = 3 + p[1]
                if len(p) < size:
                    break
                del p[:size]
                continue
            if marker in (0x81, 0x82) and len(p) < 2:
                break
            if marker not in (0x40, 0x41, 0x42):
                raise BandProtocolError("Unsupported band transport marker")
            if len(p) < 10:
                break
            size = 10 + (p[9] + 1) * 16
            if len(p) < size:
                break
            if marker == 0x40:
                plaintext.append(self.cipher.decrypt(bytes(p[:size])))
            # Relay channels are not part of the authenticated input service.
            del p[:size]
        return plaintext

    def finish(self) -> None:
        if self._pending:
            raise BandProtocolError("Truncated AirShield packet")
