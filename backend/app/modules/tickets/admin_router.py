"""服务请求管理端路由（API_SPECIFICATION.md §7.3）。

变量名与 prefix 由 C-ROUTER-WIRING@1 冻结：`admin_tickets_router`，
`/api/v1/admin/service-requests`。全程 require_roles("ADMIN") 守卫。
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
    ServiceRequestAssign,
    ServiceRequestOut,
)
from app.modules.tickets.service import TicketService, get_client_ip

admin_tickets_router = APIRouter(
    prefix="/api/v1/admin/service-requests", tags=["admin-service-requests"]
)


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@admin_tickets_router.get(
    "",
    response_model=Envelope[PageData[ServiceRequestOut]],
    summary="全校服务请求分页列表",
)
async def admin_list_service_requests(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: TicketStatus | None = Query(default=None),
    assignee_id: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    _: None = Depends(require_roles("ADMIN")),
    session: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_current_tenant),
) -> Envelope[PageData[ServiceRequestOut]]:
    items, total = await TicketService(session, tenant.id).admin_list(
        page=page,
        page_size=page_size,
        status=status,
        assignee_id=assignee_id,
        keyword=keyword,
    )
    data = PageData[ServiceRequestOut](
        items=[ServiceRequestOut.model_validate(x) for x in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))


@admin_tickets_router.patch(
    "/{request_id}/assign",
    response_model=Envelope[ServiceRequestOut],
    summary="指派处理人",
)
async def admin_assign_service_request(
    request_id: str,
    payload: ServiceRequestAssign,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope[ServiceRequestOut]:
    req = await TicketService(session, tenant.id).assign_request(
        actor=admin_user,
        request_id=request_id,
        payload=payload,
        ip_address=get_client_ip(request),
    )
    return Envelope(
        message="指派成功",
        data=ServiceRequestOut.model_validate(req),
        request_id=_request_id(request),
    )