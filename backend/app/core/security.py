"""安全底座（design.md C-SECURITY@1）：Argon2id 密码哈希、JWT 签发与校验、
AES-256-GCM 模型 API Key 加解密、掩码工具。

密码哈希与 JWT 均从 settings 读取配置；AES 主密钥为 APP_MASTER_KEY（base64，
解码后 32 字节，config.py 启动时已 fail-fast 校验）。
"""

import base64
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import argon2
import argon2.exceptions
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.common.exceptions import TokenRevokedError
from app.core.config import settings

# PasswordHasher 默认参数即 Argon2id（v=19, t=3, m=64MB, p=4），满足 R1 要求
_password_hasher = argon2.PasswordHasher()

# GCM 标准随机 nonce 长度；密文末尾附 16 字节认证 tag
_GCM_NONCE_BYTES = 12
_GCM_TAG_BYTES = 16

def _get_master_key() -> bytes:
    return base64.b64decode(settings.APP_MASTER_KEY, validate=True)


_last_ns: int = 0


def next_monotonic_ns() -> int:
    """进程内严格单调递增的纳秒级时间戳，确保同毫秒内签发与吊销先后顺序精确可判。"""
    global _last_ns
    now_ns = time.time_ns()
    if now_ns <= _last_ns:
        now_ns = _last_ns + 1
    _last_ns = now_ns
    return now_ns


def hash_password(plain: str) -> str:
    """Argon2id 哈希（自动加盐）。"""
    return _password_hasher.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        _password_hasher.verify(hashed, plain)
        return True
    except (argon2.exceptions.VerificationError, argon2.exceptions.InvalidHashError):
        # VerificationError 覆盖 VerifyMismatchError；损坏的哈希由 InvalidHashError 分支兜底
        return False


def create_access_token(*, user_id: str, role: str, tenant_id: str) -> str:
    """签发 JWT：claims = sub(user_id)/role/tid(tenant_id)/jti/iat/iat_ns/exp；有效期按 settings。"""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "role": role,
        "tid": tenant_id,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "iat_ns": next_monotonic_ns(),
        "exp": now + timedelta(hours=settings.ACCESS_TOKEN_EXPIRE_HOURS),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """校验并解出 claims；过期或签名/格式非法一律按契约抛 TokenRevokedError。"""
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise TokenRevokedError("登录凭证已过期，请重新登录") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenRevokedError("登录凭证无效，请重新登录") from exc


def encrypt_api_key(plain: str) -> str:
    """AES-256-GCM 加密，返回 base64(nonce || ciphertext-with-tag)。"""
    nonce = os.urandom(_GCM_NONCE_BYTES)
    ct_with_tag = AESGCM(_get_master_key()).encrypt(nonce, plain.encode("utf-8"), None)
    return base64.b64encode(nonce + ct_with_tag).decode("ascii")


def decrypt_api_key(cipher: str) -> str:
    """解密密文；密文损坏、长度非法或密钥不符时按契约抛 ValueError。"""
    try:
        raw = base64.b64decode(cipher, validate=True)
        if len(raw) < _GCM_NONCE_BYTES + _GCM_TAG_BYTES:
            raise ValueError("ciphertext too short")
        nonce, ct_with_tag = raw[:_GCM_NONCE_BYTES], raw[_GCM_NONCE_BYTES:]
        return AESGCM(_get_master_key()).decrypt(nonce, ct_with_tag, None).decode("utf-8")
    except Exception as exc:
        raise ValueError("API Key 解密失败：密文损坏或 APP_MASTER_KEY 不匹配") from exc


def mask_api_key(plain: str) -> str:
    """掩码展示：长度 > 8 时保留前 3 后 4（如 sk-****9f1a）；否则全掩码。"""
    if len(plain) <= 8:
        return "****"
    return f"{plain[:3]}****{plain[-4:]}"