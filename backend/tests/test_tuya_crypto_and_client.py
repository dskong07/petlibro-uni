"""Unit tests for Tuya whitelabel crypto primitives and 2-step cloud login."""

from __future__ import annotations

import base64
import json
from urllib.parse import parse_qs

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.providers.petlibro_lite import cloud_crypto as crypto
from app.providers.petlibro_lite.cloud_client import TuyaCloudClient


def test_ch_key_matches_verified_petlibro_constant() -> None:
    assert crypto.get_ch_key("vmwyfs95mmaqg5awvcjt") == "9fbad9d4"


def test_unsalted_and_salted_aes_gcm_roundtrip() -> None:
    req_id = "11111111-2222-3333-4444-555555555555"
    payload = {"countryCode": "1", "username": "cat@example.com"}

    ct_unsalted = crypto.encrypt_postdata(req_id, json.dumps(payload))
    dec_unsalted = crypto.decrypt_response(ct_unsalted, req_id)
    assert dec_unsalted == payload

    salt = "z2z7az773917a1z7"
    salted_key = crypto.get_encrypto_key(req_id, salt=salt)
    ct_salted = crypto.encrypt_postdata(req_id, json.dumps(payload), key=salted_key)
    dec_salted = crypto.decrypt_response_with_key(ct_salted, salted_key)
    assert dec_salted == payload


def test_rsa_password_encryption_uses_md5_hex() -> None:
    priv_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    pub_der = priv_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    pub_b64 = base64.b64encode(pub_der).decode("ascii")

    pw = "MyCatSecret!42"
    encrypted_hex = crypto.rsa_encrypt_password(pw, pub_b64)
    assert len(encrypted_hex) == 256  # 1024-bit RSA block = 128 bytes = 256 hex chars

    decrypted = priv_key.decrypt(bytes.fromhex(encrypted_hex), padding.PKCS1v15()).decode("ascii")
    assert decrypted == crypto.md5_hex(pw)


async def test_tuya_cloud_two_step_login_and_device_get() -> None:
    priv_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    pub_der = priv_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    pub_b64 = base64.b64encode(pub_der).decode("ascii")
    session_salt = "z2z7az779999a1z7"

    def handler(request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode("utf-8")).items()}
        api_name = form["a"]
        req_id = form["requestId"]
        sid = form.get("sid")

        # Verify request signature matches client computation
        expected_sign = crypto.sign_request(TuyaCloudClient._build_sign_input(form))
        assert form["sign"] == expected_sign

        key = crypto.get_encrypto_key(req_id, salt=session_salt) if sid else crypto.request_key(req_id)
        body = crypto.decrypt_response_with_key(form["postData"], key)

        if api_name == "smartlife.m.user.username.token.get":
            assert form["v"] == "2.0"
            assert body["username"] == "lite@example.com"
            reply = {"success": True, "result": {"pbKey": pub_b64, "token": "tok_oneshot_123"}}
        elif api_name == "smartlife.m.user.email.password.login":
            assert form["v"] == "3.0"
            assert body["token"] == "tok_oneshot_123"
            pt_md5 = priv_key.decrypt(bytes.fromhex(body["passwd"]), padding.PKCS1v15()).decode("ascii")
            assert pt_md5 == crypto.md5_hex("hunter2")
            reply = {
                "success": True,
                "result": {
                    "sid": "sid_live_abc",
                    "uid": "uid_001",
                    "ecode": session_salt,
                    "email": "lite@example.com",
                    "userAlias": "CatParent",
                },
            }
        elif api_name == "tuya.m.device.get":
            assert sid == "sid_live_abc"
            assert body["devId"] == "eb123456plaf103"
            reply = {
                "success": True,
                "result": {
                    "devId": "eb123456plaf103",
                    "name": "Kitchen PLAF103",
                    "localKey": "0123456789abcdef",
                    "productId": "prod_plaf103",
                    "mac": "AA:BB:CC:11:22:33",
                },
            }
        else:
            raise AssertionError(f"Unexpected API: {api_name}")

        enc_reply = crypto.encrypt_postdata(req_id, json.dumps(reply), key=key)
        return httpx.Response(200, json={"result": enc_reply})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TuyaCloudClient(http_client=http)
        login_res = await client.login("lite@example.com", "hunter2", country_code="1")
        assert login_res.sid == "sid_live_abc"
        assert login_res.ecode == session_salt

        dev_meta = await client.device_get("eb123456plaf103")
        assert dev_meta["localKey"] == "0123456789abcdef"
        assert dev_meta["name"] == "Kitchen PLAF103"
