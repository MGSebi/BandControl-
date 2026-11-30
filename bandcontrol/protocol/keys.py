"""P-256 helpers matching CryptoKit's raw representations."""

from __future__ import annotations

import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import (
    Prehashed, decode_dss_signature, encode_dss_signature)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .errors import BandProtocolError

CURVE = ec.SECP256R1()


def random_bytes(count: int) -> bytes:
    return os.urandom(count)


def new_private_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(CURVE)


def private_key_from_raw(raw: bytes) -> ec.EllipticCurvePrivateKey:
    if len(raw) != 32:
        raise BandProtocolError("Invalid P-256 private key")
    return ec.derive_private_key(int.from_bytes(raw, "big"), CURVE)


def private_key_raw(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_numbers().private_value.to_bytes(32, "big")


def public_point(key) -> bytes:
    """The raw 64-byte X||Y point (x963 without the 0x04 prefix)."""
    public = key.public_key() if isinstance(key, ec.EllipticCurvePrivateKey) else key
    return public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)[1:]


def public_key_from_point(point: bytes) -> ec.EllipticCurvePublicKey:
    if len(point) != 64:
        raise BandProtocolError("Invalid P-256 point")
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(CURVE, b"\x04" + point)
    except ValueError as error:
        raise BandProtocolError("Invalid P-256 point") from error


def shared_secret(private: ec.EllipticCurvePrivateKey, peer_point: bytes) -> bytes:
    return private.exchange(ec.ECDH(), public_key_from_point(peer_point))


def sign_digest(private: ec.EllipticCurvePrivateKey, digest: bytes) -> bytes:
    """ECDSA over an existing SHA-256 digest, as raw 64-byte r||s."""
    der = private.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))
    r, s = decode_dss_signature(der)
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def verify_digest(public: ec.EllipticCurvePublicKey, signature: bytes, digest: bytes) -> bool:
    if len(signature) != 64:
        return False
    der = encode_dss_signature(int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big"))
    try:
        public.verify(der, digest, ec.ECDSA(Prehashed(hashes.SHA256())))
        return True
    except Exception:
        return False
