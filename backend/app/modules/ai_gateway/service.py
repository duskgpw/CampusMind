"""AI 模型配置管理服务（API_SPECIFICATION.md §7.4）。

写操作均在调用方事务内执行（写 ai_model_configs + AuditService.log，flush 不 commit），
由 router 层统一提交（服务交互矩阵 #9：单事务）；主备唯一性由部分唯一索引
uq_ai_models_active_role 兜底，冲突转 400。api_key 一律经 encrypt_api_key
（AES-256-GCM）加密落库，对外仅暴露 mask 后的 preview。
"""

import time
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AiProviderUnavailableError, BadRequestError, NotFoundError
from app.core import net_guard
from app.core.config import settings
from app.core.net_guard import UnsafeUrlError
from app.core.security import decrypt_api_key, encrypt_api_key, mask_api_key
from app.models import AiModelConfig, User
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.audit.service import AuditService

_FIRST_PACKET_TIMEOUT_SECONDS = 8.0
_DECIMAL_FIELDS = ("temperature", "input_price_per_1k", "output_price_per_1k")
_COPY_FIELDS = (
    "name",
    "model_type",
    "provider",
    "base_url",
    "model_name",
    "priority_role",
    "temperature",
    "max_tokens",
    "timeout_seconds",
    "input_price_per_1k",
    "output_price_per_1k",
)


class AiModelConfigService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_configs(self, tenant_id: str) -> list[AiModelConfig]:
        rows = await self._session.execute(
            select(AiModelConfig)
            .where(AiModelConfig.tenant_id == tenant_id)
            .order_by(AiModelConfig.model_type, AiModelConfig.priority_role, AiModelConfig.created_at)
        )
        return list(rows.scalars().all())

    async def get_config(self, tenant_id: str, config_id: str) -> AiModelConfig:
        try:
            uid = UUID(config_id)
        except (TypeError, ValueError):
            raise NotFoundError("模型配置不存在") from None
        config = (
            await self._session.execute(
                select(AiModelConfig).where(
                    AiModelConfig.id == uid, AiModelConfig.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
        if config is None:
            raise NotFoundError("模型配置不存在")
        return config

    async def create_config(
        self,
        *,
        tenant_id: str,
        actor: User,
        payload,
        ip_address: str | None = None,
    ) -> AiModelConfig:
        config = AiModelConfig(
            tenant_id=tenant_id,
            name=payload.name,
            model_type=payload.model_type,
            provider=payload.provider,
            base_url=payload.base_url,
            model_name=payload.model_name,
            encrypted_api_key=encrypt_api_key(payload.api_key),
            api_key_preview=mask_api_key(payload.api_key),
            priority_role=payload.priority_role,
            temperature=Decimal(str(payload.temperature))
            if payload.temperature is not None
            else Decimal("0.30"),
            max_tokens=payload.max_tokens if payload.max_tokens is not None else 2048,
            timeout_seconds=payload.timeout_seconds if payload.timeout_seconds is not None else 30,
            input_price_per_1k=Decimal(str(payload.input_price_per_1k))
            if payload.input_price_per_1k is not None
            else Decimal("0"),
            output_price_per_1k=Decimal(str(payload.output_price_per_1k))
            if payload.output_price_per_1k is not None
            else Decimal("0"),
            updated_by=actor.id,
        )
        self._session.add(config)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise BadRequestError("该模型类型下已存在同优先级（主/备）配置，请先调整原配置") from exc
        await AuditService(self._session).log(
            actor_id=actor.id,
            action="MODEL_CONFIG_CREATE",
            target_type="ai_model",
            target_id=str(config.id),
            detail={
                "name": config.name,
                "model_type": config.model_type,
                "priority_role": config.priority_role,
            },
            ip_address=ip_address,
        )
        # audit 写入后事务已提交，对象属性失效；刷新以返回完整字段，避免序列化 MissingGreenlet
        await self._session.refresh(config)
        return config

    async def update_config(
        self,
        *,
        tenant_id: str,
        config_id: str,
        actor: User,
        payload,
        ip_address: str | None = None,
    ) -> AiModelConfig:
        config = await self.get_config(tenant_id, config_id)
        data = payload.model_dump(exclude_unset=True)
        api_key = data.pop("api_key", None)
        if api_key:
            config.encrypted_api_key = encrypt_api_key(api_key)
            config.api_key_preview = mask_api_key(api_key)
        for field in _COPY_FIELDS:
            if field in data and data[field] is not None:
                value = data[field]
                if field in _DECIMAL_FIELDS:
                    value = Decimal(str(value))
                setattr(config, field, value)
        config.updated_by = actor.id
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise BadRequestError("该模型类型下已存在同优先级（主/备）配置，请先调整原配置") from exc
        await AuditService(self._session).log(
            actor_id=actor.id,
            action="MODEL_CONFIG_UPDATE",
            target_type="ai_model",
            target_id=str(config.id),
            detail={
                "fields": sorted(data.keys()),
                "name": config.name,
                "priority_role": config.priority_role,
            },
            ip_address=ip_address,
        )
        await self._session.refresh(config)
        return config

    async def delete_config(
        self,
        *,
        tenant_id: str,
        config_id: str,
        actor: User,
        ip_address: str | None = None,
    ) -> None:
        config = await self.get_config(tenant_id, config_id)
        if config.priority_role != "DISABLED":
            raise BadRequestError("仅处于 DISABLED 状态的模型配置可删除，请先停用")
        await self._session.delete(config)
        await AuditService(self._session).log(
            actor_id=actor.id,
            action="MODEL_CONFIG_DELETE",
            target_type="ai_model",
            target_id=str(config.id),
            detail={"name": config.name, "model_type": config.model_type},
            ip_address=ip_address,
        )

    async def test_config(self, *, tenant_id: str, config_id: str) -> dict:
        """最小连通性探测：CHAT 发极短 ping，EMBEDDING 发测试词。失败返回结果不抛异常。"""
        config = await self.get_config(tenant_id, config_id)
        start = time.perf_counter()
        try:
            api_key = decrypt_api_key(config.encrypted_api_key)
        except ValueError:
            return {
                "success": False,
                "latency_ms": self._elapsed_ms(start),
                "message": "API Key 解密失败（密文损坏或主密钥不匹配）",
            }
        if config.model_type == "CHAT":
            path, payload = "/chat/completions", {
                "model": config.model_name,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
                "stream": False,
            }
        else:
            path, payload = "/embeddings", {
                "model": config.model_name,
                "input": ["ping"],
                "dimensions": settings.EMBEDDING_DIM,
                "encoding_format": "float",
            }
        final_url = config.base_url.rstrip("/") + path

        try:
            client, request = await net_guard.prepare_safe_request(
                "POST",
                final_url,
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
                timeout=httpx.Timeout(_FIRST_PACKET_TIMEOUT_SECONDS),
            )
        except UnsafeUrlError as exc:
            return {
                "success": False,
                "latency_ms": self._elapsed_ms(start),
                "message": f"目标地址不被允许：{exc}",
            }
        try:
            async with client:
                # 以流式方式发送并限额读取响应体：连通性探测只需状态码，避免异常上游
                # 返回超大响应体时把整个内容读入内存（复用网关 8MiB 上限）。
                response = await client.send(request, stream=True)
                try:
                    await LLMGateway._read_limited_body(response)
                finally:
                    await response.aclose()
        except AiProviderUnavailableError as exc:
            return {
                "success": False,
                "latency_ms": self._elapsed_ms(start),
                "message": f"上游响应体超限：{exc}",
            }
        except httpx.HTTPError as exc:
            return {
                "success": False,
                "latency_ms": self._elapsed_ms(start),
                "message": f"连接失败：{type(exc).__name__}",
            }
        if response.status_code < 400:
            return {"success": True, "latency_ms": self._elapsed_ms(start), "message": "连接成功"}
        return {
            "success": False,
            "latency_ms": self._elapsed_ms(start),
            "message": f"上游返回 HTTP {response.status_code}",
        }

    @staticmethod
    def _elapsed_ms(start: float) -> int:
        return int((time.perf_counter() - start) * 1000)