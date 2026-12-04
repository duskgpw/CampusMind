"""校园服务请求业务服务层（R6）。

事务边界遵循 design.md §2.3 #6：assign/process 在单事务内完成
UPDATE service_requests + AuditService.log（审计仅写入、不自行 commit），
由本层统一 commit。单号唯一性最终由 uq_service_requests_no 唯一索引兜底。
"""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip
from app.common.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.core.redis import get_redis
from app.models import ServiceRequest, User
from app.modules.audit.service import AuditService
from app.modules.tickets.schemas import (
    ServiceRequestAssign,
    ServiceRequestCreate,
    ServiceRequestProcess,
)

TZ_SHANGHAI = timezone(timedelta(hours=8))
_SEQ_KEY_TEMPLATE = "service_request_seq:{date}"
_SEQ_TTL_SECONDS = 172800  # 两天：覆盖跨日零点边界，避免序列键长期驻留
_MAX_REQUEST_NO_RETRIES = 3  # Redis 序列与唯一索引不一致等极端情形的兜底重试次数
_TERMINAL_STATUSES = ("COMPLETED", "REJECTED")
_VALID_ASSIGNEE_ROLES = ("TEACHER", "ADMIN")


def _parse_uuid(value: str, *, as_not_found: bool = False) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        if as_not_found:
            raise NotFoundError("服务请求不存在") from None
        raise BadRequestError("无效的 ID 格式") from None


def _shanghai_today() -> str:
    # 单号日期口径与 AI 配额一致，按 Asia/Shanghai 当日
    return datetime.now(TZ_SHANGHAI).strftime("%Y%m%d")


class TicketService:
    """服务请求领域服务：单号生成、可见性隔离、指派与状态机。"""

    def __init__(self, session: AsyncSession, tenant_id) -> None:
        self.session = session
        self.tenant_id = tenant_id

    # ---------- 查询 ----------

    async def _get_tenant_request(self, request_id: str) -> ServiceRequest:
        rid = _parse_uuid(request_id, as_not_found=True)
        req = await self.session.get(ServiceRequest, rid)
        if req is None or req.tenant_id != self.tenant_id:
            raise NotFoundError("服务请求不存在")
        return req

    async def _populate_names(self, reqs: list[ServiceRequest]) -> None:
        """批量填充提交人/处理人姓名（单次查询避免 N+1）。"""
        if not reqs:
            return
        user_ids = set()
        for req in reqs:
            user_ids.add(req.requester_id)
            if req.assignee_id is not None:
                user_ids.add(req.assignee_id)
        rows = await self.session.execute(
            select(User.id, User.display_name).where(User.id.in_(user_ids))
        )
        name_map = {uid: name for uid, name in rows.all()}
        for req in reqs:
            req.requester_name = name_map.get(req.requester_id)
            req.assignee_name = (
                name_map.get(req.assignee_id) if req.assignee_id is not None else None
            )

    async def get_detail(self, *, viewer: User, request_id: str) -> ServiceRequest:
        """详情可见性三重校验：提交人 / 被指派人 / ADMIN，否则 403。"""
        req = await self._get_tenant_request(request_id)
        if (
            viewer.role != "ADMIN"
            and req.requester_id != viewer.id
            and req.assignee_id != viewer.id
        ):
            raise ForbiddenError("仅提交人、被指派人或管理员可查看该请求")
        await self._populate_names([req])
        return req

    async def _list(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
        conditions=(),
    ) -> tuple[list[ServiceRequest], int]:
        stmt = select(ServiceRequest).where(
            ServiceRequest.tenant_id == self.tenant_id, *conditions
        )
        if status:
            stmt = stmt.where(ServiceRequest.status == status)
        total = await self.session.scalar(
            select(func.count()).select_from(stmt.subquery())
        )
        rows = await self.session.execute(
            stmt.order_by(ServiceRequest.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        reqs = list(rows.scalars().all())
        await self._populate_names(reqs)
        return reqs, int(total or 0)

    async def list_my(
        self,
        *,
        requester_id,
        page: int,
        page_size: int,
        status: str | None = None,
    ) -> tuple[list[ServiceRequest], int]:
        return await self._list(
            page=page,
            page_size=page_size,
            status=status,
            conditions=(ServiceRequest.requester_id == requester_id,),
        )

    async def list_assigned(
        self,
        *,
        assignee_id,
        page: int,
        page_size: int,
        status: str | None = None,
    ) -> tuple[list[ServiceRequest], int]:
        return await self._list(
            page=page,
            page_size=page_size,
            status=status,
            conditions=(ServiceRequest.assignee_id == assignee_id,),
        )

    async def admin_list(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        assignee_id: str | None = None,
        keyword: str | None = None,
    ) -> tuple[list[ServiceRequest], int]:
        conditions = []
        if assignee_id:
            conditions.append(ServiceRequest.assignee_id == _parse_uuid(assignee_id))
        if keyword and keyword.strip():
            kw = f"%{keyword.strip()}%"
            conditions.append(
                or_(
                    ServiceRequest.title.ilike(kw),
                    ServiceRequest.request_no.ilike(kw),
                    ServiceRequest.description.ilike(kw),
                )
            )
        return await self._list(
            page=page, page_size=page_size, status=status, conditions=conditions
        )

    # ---------- 写操作 ----------

    async def _max_daily_seq(self, date_str: str) -> int:
        """查询库内当日最大单号尾号，用于回落对齐 Redis 序列水位。"""
        prefix = f"SR-{date_str}-"
        max_no = await self.session.scalar(
            select(func.max(ServiceRequest.request_no)).where(
                ServiceRequest.tenant_id == self.tenant_id,
                ServiceRequest.request_no.like(f"{prefix}%"),
            )
        )
        if not max_no:
            return 0
        tail = max_no.rsplit("-", 1)[-1]
        try:
            return int(tail)
        except ValueError:
            return 0

    async def create_request(
        self, *, requester: User, payload: ServiceRequestCreate
    ) -> ServiceRequest:
        # rollback() 会使 session 内 ORM 实例全部过期，循环外先缓存所需标量
        requester_id = requester.id
        date_str = _shanghai_today()
        redis = get_redis()
        seq_key = _SEQ_KEY_TEMPLATE.format(date=date_str)
        for _ in range(_MAX_REQUEST_NO_RETRIES):
            seq = int(await redis.incr(seq_key))
            if seq == 1:
                await redis.expire(seq_key, _SEQ_TTL_SECONDS)
            req = ServiceRequest(
                tenant_id=self.tenant_id,
                request_no=f"SR-{date_str}-{seq:04d}",
                requester_id=requester_id,
                category=payload.category,
                title=payload.title,
                description=payload.description,
                contact_info=payload.contact_info,
                status="PENDING",
            )
            self.session.add(req)
            try:
                await self.session.commit()
            except IntegrityError:
                # uq_service_requests_no 冲突：回滚后将 Redis 水位对齐到库内当日最大单号再重试
                await self.session.rollback()
                db_max = await self._max_daily_seq(date_str)
                await redis.set(seq_key, db_max, ex=_SEQ_TTL_SECONDS)
                continue
            await self.session.refresh(req)
            await self._populate_names([req])
            return req
        raise BadRequestError("请求编号生成冲突，请稍后重试")

    async def process_request(
        self,
        *,
        actor: User,
        request_id: str,
        payload: ServiceRequestProcess,
        ip_address: str | None = None,
    ) -> ServiceRequest:
        req = await self._get_tenant_request(request_id)
        if actor.role != "ADMIN" and req.assignee_id != actor.id:
            raise ForbiddenError("仅被指派人或管理员可处理该请求")
        if req.status in _TERMINAL_STATUSES:
            raise BadRequestError("该请求已完结或已驳回，不允许再次流转")
        if payload.status in _TERMINAL_STATUSES and not (
            payload.resolution_note or ""
        ).strip():
            raise BadRequestError("完结或驳回时必须填写处理结果说明（resolution_note）")
        from_status = req.status
        req.status = payload.status
        if payload.resolution_note is not None:
            req.resolution_note = payload.resolution_note
        if payload.status in _TERMINAL_STATUSES:
            req.resolved_at = datetime.now(timezone.utc)
        await AuditService(self.session).log(
            actor_id=str(actor.id),
            action="service_request_process",
            target_type="service_request",
            target_id=str(req.id),
            detail={"from_status": from_status, "to_status": payload.status},
            ip_address=ip_address,
        )
        await self.session.flush()
        await self.session.commit()
        await self.session.refresh(req)
        await self._populate_names([req])
        return req

    async def assign_request(
        self,
        *,
        actor: User,
        request_id: str,
        payload: ServiceRequestAssign,
        ip_address: str | None = None,
    ) -> ServiceRequest:
        req = await self._get_tenant_request(request_id)
        if req.status in _TERMINAL_STATUSES:
            raise BadRequestError("已完结或已驳回的请求不可改派")
        assignee_id = _parse_uuid(payload.assignee_id)
        assignee = await self.session.get(User, assignee_id)
        if (
            assignee is None
            or assignee.tenant_id != self.tenant_id
            or assignee.status != "ACTIVE"
            or assignee.role not in _VALID_ASSIGNEE_ROLES
        ):
            raise BadRequestError(
                "指派对象无效：必须为本校 ACTIVE 状态的 TEACHER 或 ADMIN"
            )
        from_status = req.status
        req.assignee_id = assignee.id
        req.assigned_by = actor.id
        req.assigned_at = datetime.now(timezone.utc)
        if from_status == "PENDING":
            req.status = "IN_PROGRESS"
        await AuditService(self.session).log(
            actor_id=str(actor.id),
            action="service_request_assign",
            target_type="service_request",
            target_id=str(req.id),
            detail={
                "assignee_id": str(assignee.id),
                "from_status": from_status,
                "to_status": req.status,
            },
            ip_address=ip_address,
        )
        await self.session.flush()
        await self.session.commit()
        await self.session.refresh(req)
        await self._populate_names([req])
        return req