"""Crypto primitives for the Tuya-whitelabel PetLibro Lite cloud API (`a1.tuyaus.com`).

Adapted from `louis-thiery/ha-petlibro-lite` (MIT) using `cryptography` primitives.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any

from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import load_der_public_key

PACKAGE_NAME = "com.dl.petlibro"
CERT_FP = (
    "1D:AE:14:11:EC:89:5A:CE:2F:63:A5:B4:C4:C0:54:C9"
    ":B7:67:2A:F2:BD:22:EC:DA:43:58:7F:F0:8F:C8:26:55"
)
STATE_1 = "qknk7ns9r98tuumwgy9ydjxvedgm9jvd"
STATE_2 = "utdnvvf395hxtna5c983hs4u53hthecq"
CH_KEY_SALT = "z2z7az772917a1z7"

APP_ID = f"{PACKAGE_NAME}_{CERT_FP}_{STATE_1}_{STATE_2}"
APP_ID_SHORT = f"{PACKAGE_NAME}_{CERT_FP}"


def md5_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.md5(data).hexdigest()


def tuya_swapped_md5_hex(data: str | bytes) -> str:
    """Standard MD5 with adjacent 32-bit word pairs swapped: (w1, w0, w3, w2)."""
    if isinstance(data, str):
        data = data.encode("ascii")
    d = hashlib.md5(data).digest()
    return (d[4:8] + d[0:4] + d[12:16] + d[8:12]).hex()


def _mac(key: bytes | str, msg: bytes | str) -> bytes:
    if isinstance(key, str):
        key = key.encode("utf-8")
    if isinstance(msg, str):
        msg = msg.encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).digest()


def get_ch_key(client_id: str) -> str:
    """Derive 8-hex-char `chKey` from `clientId`."""
    return _mac(client_id, APP_ID_SHORT)[4:8].hex()


def request_key(request_id: str) -> bytes:
    """Derive unsalted 16-byte ASCII AES-128 key for pre-login requests."""
    return _mac(request_id, APP_ID)[:8].hex().encode("ascii")


def get_encrypto_key(request_id: str, salt: str = CH_KEY_SALT) -> bytes:
    """Derive salted 16-byte ASCII AES-128 key for authenticated requests."""
    if salt is None:
        raise ValueError("salt must not be None")
    return _mac(request_id, f"{APP_ID}_{salt}")[:8].hex().encode("ascii")


def sign_request(sign_input: str) -> str:
    """Compute 64-hex-char HMAC-SHA256 `sign` field."""
    return _mac(APP_ID, sign_input).hex()


def encrypt_postdata(
    request_id: str,
    plaintext: str | bytes,
    *,
    iv: bytes | None = None,
    key: bytes | None = None,
) -> str:
    """AES-128-GCM encrypt `postData` as base64([12-byte IV][ciphertext][16-byte GCM tag])."""
    if isinstance(plaintext, str):
        plaintext = plaintext.encode("utf-8")
    if iv is None:
        iv = os.urandom(12)
    if len(iv) != 12:
        raise ValueError("AES-GCM IV must be 12 bytes")
    aes_key = key if key is not None else request_key(request_id)
    ct_and_tag = AESGCM(aes_key).encrypt(iv, plaintext, None)
    return base64.b64encode(iv + ct_and_tag).decode("ascii")


def decrypt_response_with_key(result_b64: str, key: bytes) -> dict[str, Any]:
    """Decrypt base64([12-byte IV][ciphertext][16-byte GCM tag]) JSON response."""
    raw = base64.b64decode(result_b64)
    if len(raw) < 28:
        raise ValueError("Encrypted response payload too short")
    iv, ct_and_tag = raw[:12], raw[12:]
    pt = AESGCM(key).decrypt(iv, ct_and_tag, None)
    return json.loads(pt.decode("utf-8"))


def decrypt_response(result_b64: str, request_id: str) -> dict[str, Any]:
    """Decrypt pre-login response using unsalted `request_key`."""
    return decrypt_response_with_key(result_b64, request_key(request_id))


def rsa_encrypt_password(password: str, pb_key_b64: str) -> str:
    """RSA-1024 PKCS#1 v1.5 encrypt the lowercase MD5 hex digest of `password`."""
    digest_hex = md5_hex(password).encode("ascii")
    der = base64.b64decode(pb_key_b64)
    pub_key = load_der_public_key(der)
    ciphertext = pub_key.encrypt(digest_hex, padding.PKCS1v15())  # type: ignore[union-attr]
    return ciphertext.hex()
