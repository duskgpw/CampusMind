"""安全底座测试（R11）：Argon2 哈希不可逆、AES-256-GCM 往返与防篡改、JWT 过期/签名校验、
Redis 滑动窗口限流、登出黑名单即时失效（C-SECURITY@1）。"""

import base64
import time
import uuid as uuid_lib

import jwt as pyjwt
import pytest

from app.common.exceptions import RateLimitedError, TokenRevokedError
from app.core.config import settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_api_key,
    encrypt_api_key,
    hash_password,
    mask_api_key,
    verify_password,
)
from tests.conftest import bearer, register_user

pytestmark = pytest.mark.anyio


# ---------- 密码哈希 ----------


def test_password_hash_irreversible():
    hashed = hash_password("Passw0rd123")
    assert hashed != "Passw0rd123"
    assert hashed.startswith("$argon2id$")
    assert verify_password("Passw0rd123", hashed)
    assert not verify_password("WrongPass1", hashed)


def test_password_hash_unique_salt():
    assert hash_password("same-password") != hash_password("same-password")


# ---------- AES-256-GCM ----------


def test_aes_roundtrip():
    plain = "sk-secret-key-abcdef123456"
    cipher = encrypt_api_key(plain)
    assert cipher != plain
    assert decrypt_api_key(cipher) == plain


def test_aes_tamper_detected():
    cipher = encrypt_api_key("sk-tamper-target")
    raw = bytearray(base64.b64decode(cipher))
    raw[-1] ^= 0xFF  # 翻转最后一个密文字节
    with pytest.raises(ValueError):
        decrypt_api_key(base64.b64encode(bytes(raw)).decode())


def test_aes_wrong_key_rejected(monkeypatch):
    cipher = encrypt_api_key("sk-wrong-key-target")
    monkeypatch.setattr(settings, "APP_MASTER_KEY", base64.b64encode(b"x" * 32).decode())
    with pytest.raises(ValueError):
        decrypt_api_key(cipher)


def test_mask_api_key():
    assert mask_api_key("sk-abcdef1234567890") == "sk-****7890"
    assert mask_api_key("short") == "****"


# ---------- JWT ----------


def test_jwt_roundtrip_claims():
    user_id, tenant_id = str(uuid_lib.uuid4()), str(uuid_lib.uuid4())
    token = create_access_token(user_id=user_id, role="TEACHER", tenant_id=tenant_id)
    claims = decode_access_token(token)
    assert claims["sub"] == user_id
    assert claims["role"] == "TEACHER"
    assert claims["tid"] == tenant_id
    assert claims["jti"]
    assert claims["exp"] > int(time.time())


def test_jwt_expired_rejected():
    payload = {
        "sub": str(uuid_lib.uuid4()),
        "role": "STUDENT",
        "tid": str(uuid_lib.uuid4()),
        "jti": str(uuid_lib.uuid4()),
        "exp": int(time.time()) - 7200,
    }
    expired = pyjwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    with pytest.raises(TokenRevokedError):
        decode_access_token(expired)


def test_jwt_tampered_signature_rejected():
    token = create_access_token(
        user_id=str(uuid_lib.uuid4()),
        role="STUDENT",
        tenant_id=str(uuid_lib.uuid4()),
    )
    header, body, signature = token.split(".")
    tampered = f"{header}.{body}.{signature[:-4]}AAAA"
    with pytest.raises(TokenRevokedError):
        decode_access_token(tampered)


# ---------- Redis 滑动窗口限流 ----------


async def test_rate_limit_sliding_window(clean_env):
    from app.common.rate_limit import enforce_rate_limit
    from app.core.redis import get_redis

    redis_client = get_redis()
    key = f"test:rl:{uuid_lib.uuid4()}"
    await enforce_rate_limit(redis_client, key, 2)
    await enforce_rate_limit(redis_client, key, 2)
    with pytest.raises(RateLimitedError):
        await enforce_rate_limit(redis_client, key, 2)


# ---------- 登出黑名单（HTTP 级） ----------


async def test_logout_blacklists_token_immediately(client):
    data = await register_user(client, "logout@test.edu")
    headers = bearer(data["access_token"])

    resp = await client.post("/api/v1/auth/logout", headers=headers)
    assert resp.status_code == 200

    resp = await client.get("/api/v1/users/me", headers=headers)
    assert resp.status_code == 401
    assert resp.json()["code"] == "TOKEN_REVOKED"


async def test_invalid_token_rejected(client):
    resp = await client.get(
        "/api/v1/users/me", headers=bearer("not-a-real-token")
    )
    assert resp.status_code == 401

# ---------- 可信代理解析（XFF 伪造防护） ----------


class _FakeClient:
    def __init__(self, host):
        self.host = host


class _FakeRequest:
    def __init__(self, host, headers=None):
        self.client = _FakeClient(host) if host is not None else None
        self.headers = headers or {}


def test_get_client_ip_ignores_forged_xff_from_untrusted_direct():
    from app.common.deps import get_client_ip

    # 直连对端为公网地址（不在可信网段），伪造的 XFF 必须被忽略
    req = _FakeRequest("203.0.113.5", {"x-forwarded-for": "1.2.3.4"})
    assert get_client_ip(req) == "203.0.113.5"


def test_get_client_ip_trusted_chain_takes_rightmost_untrusted_hop():
    from app.common.deps import get_client_ip

    # 直连为可信反代 127.0.0.1；链路 "客户端, 内网代理" 取右侧第一个非可信跳
    req = _FakeRequest("127.0.0.1", {"x-forwarded-for": "1.2.3.4, 10.0.0.5"})
    assert get_client_ip(req) == "1.2.3.4"


def test_get_client_ip_invalid_header_falls_back_to_direct():
    from app.common.deps import get_client_ip

    # 可信链下但 XFF 非法，回退直连地址
    req = _FakeRequest("127.0.0.1", {"x-forwarded-for": "not-an-ip"})
    assert get_client_ip(req) == "127.0.0.1"


def test_get_client_ip_returns_within_45_chars():
    from app.common.deps import get_client_ip

    ipv6 = "2001:0db8:85a3:0000:0000:8a2e:0370:7334"
    req = _FakeRequest("127.0.0.1", {"x-forwarded-for": ipv6})
    result = get_client_ip(req)
    assert result == str(__import__("ipaddress").ip_address(ipv6))
    assert len(result) <= 45


# ---------- 登录账号维度限流（同 email 第 11 次 → 429） ----------


async def test_login_account_rate_limit_returns_429(client):
    email = "bruteforce@test.edu"
    await register_user(client, email)

    statuses = []
    for i in range(11):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "WrongPass999"},
            # 每请求轮换来源 IP，隔离 IP 维度限流，专门验证账号维度限流
            headers={"x-forwarded-for": f"203.0.113.{i + 1}"},
        )
        statuses.append(resp.status_code)

    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429