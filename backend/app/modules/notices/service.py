"""通知公告业务服务。

角色边界（R4 / ARCHITECTURE.md §4.2）：
- 师生端列表与详情仅返回 PUBLISHED 且未过期（expires_at 为空或大于当前时间）的通知；
- STUDENT 发布请求由路由层 require_roles 拦截（403）；
- 教师仅可编辑/删除本人通知的内容字段，触碰上下架/置顶管控字段返回 400；
- 管理员可编辑任意通知、置顶与下架/恢复，相关写操作在调用方事务内经 AuditService 写审计日志。

"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.common.schemas import PageData
from app.models import Notice, User
from app.modules.audit.service import AuditService
from app.modules.notices.schemas import NoticeCreate, NoticeOut, NoticeUpdate

PUBLISHED = 'PUBLISHED'
OFFLINE = 'OFFLINE'

# AI 只读查询正文摘要截断长度（压缩换行以适配提示词上下文）
_AI_EXCERPT_CHARS = 500


def _excerpt(text: str, limit: int = _AI_EXCERPT_CHARS) -> str:
    normalized = ' '.join(text.split())
    return normalized[:limit]


class NoticeService:
    def __init__(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        audit: AuditService | None = None,
    ) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.audit = audit

    # ---------- 查询 ----------

    async def list_published(
        self,
        *,
        page: int,
        page_size: int,
        category: str | None = None,
        keyword: str | None = None,
    ) -> PageData[NoticeOut]:
        conditions = self._base_conditions(published_only=True)
        self._apply_filters(conditions, category=category, keyword=keyword)
        # 置顶优先，再按发布时间倒序（对齐 idx_notices_tenant_status_pub 索引）
        stmt = (
            select(Notice, User.display_name.label('author_name'))
            .join(User, User.id == Notice.author_id, isouter=True)
            .where(*conditions)
            .order_by(Notice.is_pinned.desc(), Notice.published_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).all()
        total = await self._count(conditions)
        items = [self._to_out(notice, author_name) for notice, author_name in rows]
        return PageData[NoticeOut](items=items, total=total, page=page, page_size=page_size)

    async def get_published(self, notice_id: uuid.UUID) -> NoticeOut:
        conditions = self._base_conditions(published_only=True)
        conditions.append(Notice.id == notice_id)
        stmt = (
            select(Notice, User.display_name.label('author_name'))
            .join(User, User.id == Notice.author_id, isouter=True)
            .where(*conditions)
        )
        row = (await self.session.execute(stmt)).first()
        if row is None:
            raise NotFoundError('通知不存在或已下架')
        notice, author_name = row
        return self._to_out(notice, author_name)

    async def list_published_for_ai(
        self,
        tenant_id: uuid.UUID,
        keyword: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """内部只读查询：供 AI 模块按租户/关键词检索已发布且未过期的通知。

        返回 ``[{id, title, category, summary}]``；只读，不 commit。
        """
        conditions = [
            Notice.tenant_id == tenant_id,
            Notice.status == PUBLISHED,
            (Notice.expires_at.is_(None)) | (Notice.expires_at > func.now()),
        ]
        if keyword:
            like = f'%{keyword}%'
            conditions.append((Notice.title.ilike(like)) | (Notice.content.ilike(like)))
        stmt = (
            select(Notice.id, Notice.title, Notice.category, Notice.content)
            .where(*conditions)
            .order_by(Notice.is_pinned.desc(), Notice.published_at.desc())
            .limit(max(1, min(limit, 50)))
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                'id': str(row.id),
                'title': row.title,
                'category': row.category,
                'summary': _excerpt(row.content),
            }
            for row in rows
        ]

    async def list_all(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        category: str | None = None,
        keyword: str | None = None,
    ) -> PageData[NoticeOut]:
        """管理端全量列表（含 OFFLINE）。"""
        conditions = [Notice.tenant_id == self.tenant_id]
        if status:
            conditions.append(Notice.status == status)
        self._apply_filters(conditions, category=category, keyword=keyword)
        stmt = (
            select(Notice, User.display_name.label('author_name'))
            .join(User, User.id == Notice.author_id, isouter=True)
            .where(*conditions)
            .order_by(Notice.published_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).all()
        total = await self._count(conditions)
        items = [self._to_out(notice, author_name) for notice, author_name in rows]
        return PageData[NoticeOut](items=items, total=total, page=page, page_size=page_size)

    # ---------- 写操作 ----------

    async def create(self, *, actor: User, data: NoticeCreate, ip_address: str | None = None) -> NoticeOut:
        now = datetime.now(timezone.utc)
        notice = Notice(
            tenant_id=self.tenant_id,
            title=data.title,
            content=data.content,
            category=data.category,
            status=PUBLISHED,
            is_pinned=False,
            expires_at=data.expires_at,
            author_id=actor.id,
            updated_by=actor.id,
            published_at=now,
            created_at=now,
            updated_at=now,
        )
        self.session.add(notice)
        await self.session.flush()
        if self.audit is not None and actor.role == 'ADMIN':
            await self.audit.log(
                actor_id=str(actor.id),
                action='NOTICE_CREATE',
                target_type='notice',
                target_id=str(notice.id),
                detail={
                    'title': notice.title,
                    'category': notice.category,
                    'status': notice.status,
                },
                ip_address=ip_address,
            )
        out = self._to_out(notice, actor.display_name)
        await self.session.commit()
        return out

    async def update(self, *, notice_id: uuid.UUID, actor: User, data: NoticeUpdate, ip_address: str | None = None) -> NoticeOut:
        notice = await self._get_tenant_notice(notice_id)
        if actor.role not in ('TEACHER', 'ADMIN'):
            raise ForbiddenError('当前角色无权编辑通知')
        is_admin = actor.role == 'ADMIN'
        if not is_admin and notice.author_id != actor.id:
            raise ForbiddenError('仅可编辑本人发布的通知')

        fields = data.model_fields_set
        if not is_admin and ('status' in fields or 'is_pinned' in fields):
            raise BadRequestError('教师无权变更通知的上下架或置顶状态')

        before_status = notice.status
        before_pinned = notice.is_pinned

        if 'title' in fields and data.title is not None:
            notice.title = data.title
        if 'content' in fields and data.content is not None:
            notice.content = data.content
        if 'category' in fields and data.category is not None:
            notice.category = data.category
        if 'expires_at' in fields:
            notice.expires_at = data.expires_at
        if is_admin:
            if 'is_pinned' in fields and data.is_pinned is not None:
                notice.is_pinned = data.is_pinned
            if 'status' in fields and data.status is not None:
                notice.status = data.status
        notice.updated_by = actor.id
        notice.updated_at = datetime.now(timezone.utc)

        if self.audit is not None and is_admin:
            if notice.status == OFFLINE and before_status != OFFLINE:
                action = 'NOTICE_OFFLINE'
            elif notice.status == PUBLISHED and before_status == OFFLINE:
                action = 'NOTICE_RESTORE'
            else:
                action = 'NOTICE_UPDATE'
            await self.audit.log(
                actor_id=str(actor.id),
                action=action,
                target_type='notice',
                target_id=str(notice.id),
                detail={
                    'title': notice.title,
                    'before': {'status': before_status, 'is_pinned': before_pinned},
                    'after': {'status': notice.status, 'is_pinned': notice.is_pinned},
                },
                ip_address=ip_address,
            )

        await self.session.flush()
        out = self._to_out(notice, await self._author_name(notice.author_id))
        await self.session.commit()
        return out

    async def delete(self, *, notice_id: uuid.UUID, actor: User, ip_address: str | None = None) -> None:
        notice = await self._get_tenant_notice(notice_id)
        if actor.role not in ('TEACHER', 'ADMIN'):
            raise ForbiddenError('当前角色无权删除通知')
        is_admin = actor.role == 'ADMIN'
        if not is_admin and notice.author_id != actor.id:
            raise ForbiddenError('仅可删除本人发布的通知')
        if self.audit is not None and is_admin:
            await self.audit.log(
                actor_id=str(actor.id),
                action='NOTICE_DELETE',
                target_type='notice',
                target_id=str(notice.id),
                detail={'title': notice.title, 'status': notice.status},
                ip_address=ip_address,
            )
        await self.session.delete(notice)
        await self.session.commit()

    # ---------- 内部 ----------

    def _base_conditions(self, *, published_only: bool) -> list[Any]:
        conditions: list[Any] = [Notice.tenant_id == self.tenant_id]
        if published_only:
            conditions.append(Notice.status == PUBLISHED)
            conditions.append(
                (Notice.expires_at.is_(None)) | (Notice.expires_at > func.now())
            )
        return conditions

    @staticmethod
    def _apply_filters(
        conditions: list[Any],
        *,
        category: str | None,
        keyword: str | None,
    ) -> None:
        if category:
            conditions.append(Notice.category == category)
        if keyword:
            like = f'%{keyword}%'
            conditions.append((Notice.title.ilike(like)) | (Notice.content.ilike(like)))

    async def _get_tenant_notice(self, notice_id: uuid.UUID) -> Notice:
        notice = await self.session.get(Notice, notice_id)
        if notice is None or notice.tenant_id != self.tenant_id:
            raise NotFoundError('通知不存在')
        return notice

    async def _count(self, conditions: list[Any]) -> int:
        stmt = select(func.count()).select_from(Notice).where(*conditions)
        return int((await self.session.execute(stmt)).scalar_one())

    async def _author_name(self, author_id: uuid.UUID) -> str | None:
        result = await self.session.execute(
            select(User.display_name).where(User.id == author_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _to_out(notice: Notice, author_name: str | None) -> NoticeOut:
        out = NoticeOut.model_validate(notice)
        out.author_name = author_name
        return out