"""校园服务请求师生端路由（API_SPECIFICATION.md §6）。

router 变量名与 prefix 由 C-ROUTER-WIRING@1 冻结：`router`，`/api/v1/service-requests`。
正常响应按 C-ENVELOPE@1 返回统一包络；错误路径 raise AppError 由 main.py 全局异常处理器包装。
"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_tenant, get_current_user, require_roles
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import Tenant, User
from app.modules.tickets.schemas import (
    TicketStatus,
    ServiceRequestCreate,
    ServiceRequestOut,
    ServiceRequestProcess,
)
from app.modules.tickets.service import TicketService, get_client_ip

router = APIRouter(prefix="/api/v1/service-requests", tags=["service-requests"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.post("", response_model=Envelope[ServiceRequestOut], summary="提交服务请求")
async def create_service_request(
    payload: ServiceRequestCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
) -> Envelope[ServiceRequestOut]:
    req = await TicketService(session, tenant.id).create_request(
        requester=user, payload=payload
    )
    return Envelope(
        message="服务请求提交成功",
        data=ServiceRequestOut.model_validate(req),
        request_id=_request_id(request),
    )


@router.get(
    "/my",
    response_model=Envelope[PageData[ServiceRequestOut]],
    summary="本人提交的服务请求",
)
async def list_my_service_requests(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: TicketStatus | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
) -> Envelope[PageData[ServiceRequestOut]]:
    items, total = await TicketService(session, tenant.id).list_my(
        requester_id=user.id, page=page, page_size=page_size, status=status
    )
    data = PageData[ServiceRequestOut](
        items=[ServiceRequestOut.model_validate(x) for x in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.get(
    "/assigned",
    response_model=Envelope[PageData[ServiceRequestOut]],
    summary="指派给我的服务请求",
)
async def list_assigned_service_requests(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: TicketStatus | None = Query(default=None),
    _: None = Depends(require_roles("TEACHER", "ADMIN")),
    session: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
) -> Envelope[PageData[ServiceRequestOut]]:
    items, total = await TicketService(session, tenant.id).list_assigned(
        assignee_id=user.id, page=page, page_size=page_size, status=status
    )
    data = PageData[ServiceRequestOut](
        items=[ServiceRequestOut.model_validate(x) for x in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.get(
    "/{request_id}",
    response_model=Envelope[ServiceRequestOut],
    summary="服务请求详情",
)
async def get_service_request(
    request_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
) -> Envelope[ServiceRequestOut]:
    req = await TicketService(session, tenant.id).get_detail(
        viewer=user, request_id=request_id
    )
    return Envelope(
        data=ServiceRequestOut.model_validate(req),
        request_id=_request_id(request),
    )


@router.patch(
    "/{request_id}/process",
    response_model=Envelope[ServiceRequestOut],
    summary="处理服务请求",
)
async def process_service_request(
    request_id: str,
    payload: ServiceRequestProcess,
    request: Request,
    session: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
) -> Envelope[ServiceRequestOut]:
    req = await TicketService(session, tenant.id).process_request(
        actor=user,
        request_id=request_id,
        payload=payload,
        ip_address=get_client_ip(request),
    )
    return Envelope(
        message="处理结果已更新",
        data=ServiceRequestOut.model_validate(req),
        request_id=_request_id(request),
    )