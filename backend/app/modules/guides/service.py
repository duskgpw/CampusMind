"""FAQ 与办事指南业务服务。

师生端（§5.2）仅返回 PUBLISHED 记录：FAQ 列表按 sort_order 升序（不分页），
指南列表分页并支持 category/keyword 过滤。管理端（§7.3）全量 CRUD 与上下架，
全部写操作在调用方事务内经 AuditService 写审计日志（§7 全局规则）。

"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import NotFoundError
from app.common.schemas import PageData
from app.models import Faq, ServiceGuide, User
from app.modules.audit.service import AuditService
from app.modules.guides.schemas import (
    FaqCreate,
    FaqOut,
    FaqUpdate,
    GuideCreate,
    GuideOut,
    GuideUpdate,
)

PUBLISHED = "PUBLISHED"
OFFLINE = "OFFLINE"

# AI 只读查询正文摘要截断长度（压缩换行以适配提示词上下文）
_AI_EXCERPT_CHARS = 500


def _excerpt(text: str, limit: int = _AI_EXCERPT_CHARS) -> str:
    normalized = " ".join(text.split())
    return normalized[:limit]


class FaqService:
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
        category: str | None = None,
        keyword: str | None = None,
    ) -> list[FaqOut]:
        conditions = [Faq.tenant_id == self.tenant_id, Faq.status == PUBLISHED]
        self._apply_filters(conditions, category=category, keyword=keyword)
        stmt = (
            select(Faq)
            .where(*conditions)
            .order_by(Faq.sort_order.asc(), Faq.created_at.desc())
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return [FaqOut.model_validate(row) for row in rows]

    async def list_for_ai(
        self,
        tenant_id: uuid.UUID,
        keyword: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """内部只读查询：供 AI 模块按租户/关键词检索已发布 FAQ。

        返回 ``[{id, title(=问题), category, summary(=答案摘要)}]``；只读，不 commit。
        """
        conditions = [Faq.tenant_id == tenant_id, Faq.status == PUBLISHED]
        if keyword:
            like = f"%{keyword}%"
            conditions.append((Faq.question.ilike(like)) | (Faq.answer.ilike(like)))
        stmt = (
            select(Faq.id, Faq.question, Faq.category, Faq.answer)
            .where(*conditions)
            .order_by(Faq.sort_order.asc(), Faq.created_at.desc())
            .limit(max(1, min(limit, 50)))
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                "id": str(row.id),
                "title": row.question,
                "category": row.category,
                "summary": _excerpt(row.answer),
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
    ) -> PageData[FaqOut]:
        conditions = [Faq.tenant_id == self.tenant_id]
        if status:
            conditions.append(Faq.status == status)
        self._apply_filters(conditions, category=category, keyword=keyword)
        stmt = (
            select(Faq)
            .where(*conditions)
            .order_by(Faq.sort_order.asc(), Faq.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        total = await self._count(conditions)
        return PageData[FaqOut](
            items=[FaqOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    # ---------- 写操作（管理端） ----------

    async def create(
        self, *, actor: User, data: FaqCreate, ip_address: str | None = None
    ) -> FaqOut:
        now = datetime.now(timezone.utc)
        faq = Faq(
            tenant_id=self.tenant_id,
            category=data.category,
            question=data.question,
            answer=data.answer,
            sort_order=data.sort_order,
            status=data.status,
            created_by=actor.id,
            created_at=now,
            updated_at=now,
        )
        self.session.add(faq)
        await self.session.flush()
        if self.audit is not None:
            await self.audit.log(
                actor_id=str(actor.id),
                action="FAQ_CREATE",
                target_type="faq",
                target_id=str(faq.id),
                detail={"question": faq.question, "category": faq.category, "status": faq.status},
                ip_address=ip_address,
            )
        out = FaqOut.model_validate(faq)
        await self.session.commit()
        return out

    async def update(
        self,
        *,
        faq_id: uuid.UUID,
        actor: User,
        data: FaqUpdate,
        ip_address: str | None = None,
    ) -> FaqOut:
        faq = await self._get_tenant_faq(faq_id)
        before_status = faq.status
        fields = data.model_fields_set
        if "category" in fields and data.category is not None:
            faq.category = data.category
        if "question" in fields and data.question is not None:
            faq.question = data.question
        if "answer" in fields and data.answer is not None:
            faq.answer = data.answer
        if "sort_order" in fields and data.sort_order is not None:
            faq.sort_order = data.sort_order
        if "status" in fields and data.status is not None:
            faq.status = data.status
        faq.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        if self.audit is not None:
            await self.audit.log(
                actor_id=str(actor.id),
                action="FAQ_UPDATE",
                target_type="faq",
                target_id=str(faq.id),
                detail={
                    "question": faq.question,
                    "before": {"status": before_status},
                    "after": {"status": faq.status, "sort_order": faq.sort_order},
                },
                ip_address=ip_address,
            )
        out = FaqOut.model_validate(faq)
        await self.session.commit()
        return out

    async def delete(
        self, *, faq_id: uuid.UUID, actor: User, ip_address: str | None = None
    ) -> None:
        faq = await self._get_tenant_faq(faq_id)
        if self.audit is not None:
            await self.audit.log(
                actor_id=str(actor.id),
                action="FAQ_DELETE",
                target_type="faq",
                target_id=str(faq.id),
                detail={"question": faq.question, "status": faq.status},
                ip_address=ip_address,
            )
        await self.session.delete(faq)
        await self.session.commit()

    # ---------- 内部 ----------

    @staticmethod
    def _apply_filters(
        conditions: list[Any], *, category: str | None, keyword: str | None
    ) -> None:
        if category:
            conditions.append(Faq.category == category)
        if keyword:
            like = f"%{keyword}%"
            conditions.append((Faq.question.ilike(like)) | (Faq.answer.ilike(like)))

    async def _get_tenant_faq(self, faq_id: uuid.UUID) -> Faq:
        faq = await self.session.get(Faq, faq_id)
        if faq is None or faq.tenant_id != self.tenant_id:
            raise NotFoundError("FAQ 不存在")
        return faq

    async def _count(self, conditions: list[Any]) -> int:
        stmt = select(func.count()).select_from(Faq).where(*conditions)
        return int((await self.session.execute(stmt)).scalar_one())


class GuideService:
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
    ) -> PageData[GuideOut]:
        conditions = [ServiceGuide.tenant_id == self.tenant_id, ServiceGuide.status == PUBLISHED]
        self._apply_filters(conditions, category=category, keyword=keyword)
        stmt = (
            select(ServiceGuide)
            .where(*conditions)
            .order_by(ServiceGuide.sort_order.asc(), ServiceGuide.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        total = await self._count(conditions)
        return PageData[GuideOut](
            items=[GuideOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_published(self, guide_id: uuid.UUID) -> GuideOut:
        guide = await self.session.get(ServiceGuide, guide_id)
        if guide is None or guide.tenant_id != self.tenant_id or guide.status != PUBLISHED:
            raise NotFoundError("办事指南不存在或已下架")
        return GuideOut.model_validate(guide)

    async def list_for_ai(
        self,
        tenant_id: uuid.UUID,
        keyword: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """内部只读查询：供 AI 模块按租户/关键词检索已发布办事指南。

        返回 ``[{id, title, category, summary(=摘要或流程正文节选)}]``；只读，不 commit。
        """
        conditions = [ServiceGuide.tenant_id == tenant_id, ServiceGuide.status == PUBLISHED]
        if keyword:
            like = f"%{keyword}%"
            conditions.append(
                (ServiceGuide.title.ilike(like))
                | (ServiceGuide.summary.ilike(like))
                | (ServiceGuide.process_content.ilike(like))
                | (ServiceGuide.department.ilike(like))
            )
        stmt = (
            select(
                ServiceGuide.id,
                ServiceGuide.title,
                ServiceGuide.category,
                ServiceGuide.summary,
                ServiceGuide.process_content,
            )
            .where(*conditions)
            .order_by(ServiceGuide.sort_order.asc(), ServiceGuide.created_at.desc())
            .limit(max(1, min(limit, 50)))
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                "id": str(row.id),
                "title": row.title,
                "category": row.category,
                "summary": _excerpt(row.summary or row.process_content),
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
    ) -> PageData[GuideOut]:
        conditions = [ServiceGuide.tenant_id == self.tenant_id]
        if status:
            conditions.append(ServiceGuide.status == status)
        self._apply_filters(conditions, category=category, keyword=keyword)
        stmt = (
            select(ServiceGuide)
            .where(*conditions)
            .order_by(ServiceGuide.sort_order.asc(), ServiceGuide.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        total = await self._count(conditions)
        return PageData[GuideOut](
            items=[GuideOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    # ---------- 写操作（管理端） ----------

    async def create(
        self, *, actor: User, data: GuideCreate, ip_address: str | None = None
    ) -> GuideOut:
        now = datetime.now(timezone.utc)
        guide = ServiceGuide(
            tenant_id=self.tenant_id,
            title=data.title,
            category=data.category,
            department=data.department,
            target_roles=data.target_roles,
            summary=data.summary,
            process_content=data.process_content,
            external_link=data.external_link,
            sort_order=data.sort_order,
            status=data.status,
            created_by=actor.id,
            created_at=now,
            updated_at=now,
        )
        self.session.add(guide)
        await self.session.flush()
        if self.audit is not None:
            await self.audit.log(
                actor_id=str(actor.id),
                action="GUIDE_CREATE",
                target_type="guide",
                target_id=str(guide.id),
                detail={"title": guide.title, "category": guide.category, "status": guide.status},
                ip_address=ip_address,
            )
        out = GuideOut.model_validate(guide)
        await self.session.commit()
        return out

    async def update(
        self,
        *,
        guide_id: uuid.UUID,
        actor: User,
        data: GuideUpdate,
        ip_address: str | None = None,
    ) -> GuideOut:
        guide = await self._get_tenant_guide(guide_id)
        before_status = guide.status
        fields = data.model_fields_set
        if "title" in fields and data.title is not None:
            guide.title = data.title
        if "category" in fields and data.category is not None:
            guide.category = data.category
        if "department" in fields and data.department is not None:
            guide.department = data.department
        if "target_roles" in fields and data.target_roles is not None:
            guide.target_roles = data.target_roles
        if "summary" in fields:
            guide.summary = data.summary
        if "process_content" in fields and data.process_content is not None:
            guide.process_content = data.process_content
        if "external_link" in fields:
            guide.external_link = data.external_link
        if "sort_order" in fields and data.sort_order is not None:
            guide.sort_order = data.sort_order
        if "status" in fields and data.status is not None:
            guide.status = data.status
        guide.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        if self.audit is not None:
            await self.audit.log(
                actor_id=str(actor.id),
                action="GUIDE_UPDATE",
                target_type="guide",
                target_id=str(guide.id),
                detail={
                    "title": guide.title,
                    "before": {"status": before_status},
                    "after": {"status": guide.status, "sort_order": guide.sort_order},
                },
                ip_address=ip_address,
            )
        out = GuideOut.model_validate(guide)
        await self.session.commit()
        return out

    async def delete(
        self, *, guide_id: uuid.UUID, actor: User, ip_address: str | None = None
    ) -> None:
        guide = await self._get_tenant_guide(guide_id)
        if self.audit is not None:
            await self.audit.log(
                actor_id=str(actor.id),
                action="GUIDE_DELETE",
                target_type="guide",
                target_id=str(guide.id),
                detail={"title": guide.title, "status": guide.status},
                ip_address=ip_address,
            )
        await self.session.delete(guide)
        await self.session.commit()

    # ---------- 内部 ----------

    @staticmethod
    def _apply_filters(
        conditions: list[Any], *, category: str | None, keyword: str | None
    ) -> None:
        if category:
            conditions.append(ServiceGuide.category == category)
        if keyword:
            like = f"%{keyword}%"
            conditions.append(
                (ServiceGuide.title.ilike(like))
                | (ServiceGuide.summary.ilike(like))
                | (ServiceGuide.process_content.ilike(like))
                | (ServiceGuide.department.ilike(like))
            )

    async def _get_tenant_guide(self, guide_id: uuid.UUID) -> ServiceGuide:
        guide = await self.session.get(ServiceGuide, guide_id)
        if guide is None or guide.tenant_id != self.tenant_id:
            raise NotFoundError("办事指南不存在")
        return guide

    async def _count(self, conditions: list[Any]) -> int:
        stmt = select(func.count()).select_from(ServiceGuide).where(*conditions)
        return int((await self.session.execute(stmt)).scalar_one())