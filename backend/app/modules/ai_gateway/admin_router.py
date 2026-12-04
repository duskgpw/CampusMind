"""AI 模型配置管理端点（API_SPECIFICATION.md §7.4；C-ROUTER-WIRING@1: admin_models_router）。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user, require_roles
from app.common.schemas import Envelope
from app.core.database import get_db
from app.models import User
from app.modules.ai_gateway.schemas import (
    AiModelCreate,
    AiModelOut,
    AiModelTestResult,
    AiModelUpdate,
)
from app.modules.ai_gateway.service import AiModelConfigService

admin_models_router = APIRouter(prefix="/api/v1/admin/ai-models", tags=["admin-ai-models"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@admin_models_router.get("", response_model=Envelope[list[AiModelOut]])
async def list_ai_models(
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    service = AiModelConfigService(session)
    configs = await service.list_configs(admin.tenant_id)
    return Envelope(
        data=[AiModelOut.model_validate(c) for c in configs],
        request_id=getattr(request.state, "request_id", None),
    )


@admin_models_router.post("", response_model=Envelope[AiModelOut])
async def create_ai_model(
    payload: AiModelCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    service = AiModelConfigService(session)
    config = await service.create_config(
        tenant_id=admin.tenant_id, actor=admin, payload=payload, ip_address=_client_ip(request)
    )
    await session.commit()
    return Envelope(
        data=AiModelOut.model_validate(config),
        request_id=getattr(request.state, "request_id", None),
    )


@admin_models_router.patch("/{model_id}", response_model=Envelope[AiModelOut])
async def update_ai_model(
    model_id: str,
    payload: AiModelUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    service = AiModelConfigService(session)
    config = await service.update_config(
        tenant_id=admin.tenant_id,
        config_id=model_id,
        actor=admin,
        payload=payload,
        ip_address=_client_ip(request),
    )
    await session.commit()
    return Envelope(
        data=AiModelOut.model_validate(config),
        request_id=getattr(request.state, "request_id", None),
    )


@admin_models_router.delete("/{model_id}", response_model=Envelope[None])
async def delete_ai_model(
    model_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    service = AiModelConfigService(session)
    await service.delete_config(
        tenant_id=admin.tenant_id,
        config_id=model_id,
        actor=admin,
        ip_address=_client_ip(request),
    )
    await session.commit()
    return Envelope(
        message="删除成功", request_id=getattr(request.state, "request_id", None)
    )


@admin_models_router.post("/{model_id}/test", response_model=Envelope[AiModelTestResult])
async def test_ai_model(
    model_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    service = AiModelConfigService(session)
    result = await service.test_config(tenant_id=admin.tenant_id, config_id=model_id)
    return Envelope(
        data=AiModelTestResult(**result),
        request_id=getattr(request.state, "request_id", None),
    )