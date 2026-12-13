"""个人偏好与受控记忆服务（V1.1_API_DESIGN.md §三.1 第 2 小节、C-PERSONAL-PROFILE@1）。

- 偏好：按 (user_id, pref_category, pref_key) 唯一口径 upsert，仅 is_active=true 参与授权上下文。
- 记忆：memory_source=USER_EXPLICIT 由用户主动创建且 is_confirmed=True；AI 推断记忆需经
  confirm 接口置 is_confirmed=True 后才可进入授权上下文（模型推断隔离）。
- 所有查询强制 user_id + tenant_id 归属，跨用户按 404 处理（G-06）。
- 写操作单次 commit（RFC-002）；并发 upsert 撞唯一键时回滚后转为更新，仍只成功提交一次。
"""

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import NotFoundError
from app.models import User
from app.modules.personal.models import PersonalMemory, PersonalPreference
from app.modules.personal.schemas import (
    AuthorizedContext,
    AuthorizedContextEntry,
    MemoryCreate,
    MemoryOut,
    PreferenceOut,
    PreferenceUpsert,
)

logger = logging.getLogger("app.personal.memory")

DEFAULT_CONTEXT_LIMIT = 10


class PreferenceMemoryService:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user

    # ---------- 偏好 ----------

    async def _find_preference(
        self, pref_category: str, pref_key: str, *, for_update: bool = False
    ) -> PersonalPreference | None:
        stmt = select(PersonalPreference).where(
            PersonalPreference.user_id == self.user.id,
            PersonalPreference.tenant_id == self.user.tenant_id,
            PersonalPreference.pref_category == pref_category,
            PersonalPreference.pref_key == pref_key,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    def _apply_preference(pref: PersonalPreference, payload: PreferenceUpsert) -> None:
        pref.pref_value = payload.pref_value
        pref.description = payload.description
        pref.is_active = payload.is_active

    async def list_preferences(self, pref_category: str | None = None) -> list[PersonalPreference]:
        stmt = select(PersonalPreference).where(
            PersonalPreference.user_id == self.user.id,
            PersonalPreference.tenant_id == self.user.tenant_id,
        )
        if pref_category is not None:
            stmt = stmt.where(PersonalPreference.pref_category == pref_category)
        stmt = stmt.order_by(
            PersonalPreference.pref_category,
            PersonalPreference.pref_key,
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def upsert_preference(self, payload: PreferenceUpsert) -> PersonalPreference:
        pref = await self._find_preference(payload.pref_category, payload.pref_key)
        if pref is None:
            pref = PersonalPreference(
                tenant_id=self.user.tenant_id,
                user_id=self.user.id,
                pref_category=payload.pref_category,
                pref_key=payload.pref_key,
            )
            self._apply_preference(pref, payload)
            self.session.add(pref)
        else:
            self._apply_preference(pref, payload)

        try:
            await self.session.commit()
        except IntegrityError:
            # 并发首次写入撞 uq_personal_prefs_user_key：回滚后以已有行更新，避免 500
            await self.session.rollback()
            existing = await self._find_preference(
                payload.pref_category, payload.pref_key, for_update=True
            )
            if existing is None:
                raise
            self._apply_preference(existing, payload)
            await self.session.commit()
            pref = existing

        await self.session.refresh(pref)
        return pref

    async def delete_preference(self, pref_id: uuid.UUID) -> None:
        pref = (
            await self.session.execute(
                select(PersonalPreference).where(
                    PersonalPreference.id == pref_id,
                    PersonalPreference.user_id == self.user.id,
                    PersonalPreference.tenant_id == self.user.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if pref is None:
            raise NotFoundError("偏好不存在")
        await self.session.delete(pref)
        await self.session.commit()

    # ---------- 记忆 ----------

    async def list_memories(
        self,
        *,
        page: int,
        page_size: int,
        memory_type: str | None = None,
        is_confirmed: bool | None = None,
    ) -> tuple[int, list[PersonalMemory]]:
        conditions = [
            PersonalMemory.user_id == self.user.id,
            PersonalMemory.tenant_id == self.user.tenant_id,
        ]
        if memory_type is not None:
            conditions.append(PersonalMemory.memory_type == memory_type)
        if is_confirmed is not None:
            conditions.append(PersonalMemory.is_confirmed.is_(is_confirmed))

        total = (
            await self.session.execute(
                select(func.count(PersonalMemory.id)).where(*conditions)
            )
        ).scalar_one()
        items = (
            await self.session.execute(
                select(PersonalMemory)
                .where(*conditions)
                .order_by(PersonalMemory.updated_at.desc(), PersonalMemory.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return int(total), list(items)

    async def create_memory(self, payload: MemoryCreate) -> PersonalMemory:
        memory = PersonalMemory(
            tenant_id=self.user.tenant_id,
            user_id=self.user.id,
            memory_type=payload.memory_type,
            memory_source="USER_EXPLICIT",
            content=payload.content,
            is_confirmed=True,
            expires_at=payload.expires_at,
        )
        self.session.add(memory)
        await self.session.commit()
        await self.session.refresh(memory)
        return memory

    async def _get_owned_memory(self, memory_id: uuid.UUID) -> PersonalMemory:
        memory = (
            await self.session.execute(
                select(PersonalMemory).where(
                    PersonalMemory.id == memory_id,
                    PersonalMemory.user_id == self.user.id,
                    PersonalMemory.tenant_id == self.user.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if memory is None:
            raise NotFoundError("记忆不存在")
        return memory

    async def confirm_memory(self, memory_id: uuid.UUID) -> PersonalMemory:
        memory = await self._get_owned_memory(memory_id)
        if not memory.is_confirmed:
            memory.is_confirmed = True
            await self.session.commit()
            await self.session.refresh(memory)
        # 已确认时幂等返回，不产生额外写入
        return memory

    async def delete_memory(self, memory_id: uuid.UUID) -> None:
        memory = await self._get_owned_memory(memory_id)
        await self.session.delete(memory)
        await self.session.commit()

    # ---------- 授权上下文 ----------

    async def build_authorized_context(
        self, limit: int = DEFAULT_CONTEXT_LIMIT
    ) -> AuthorizedContext:
        """仅 is_active=true 偏好 + is_confirmed=true 记忆，按 updated_at 倒序取前 limit 条。

        两个来源各自先按 updated_at 倒序截取 limit 条，再合并排序取前 limit 条，
        保证返回总量不超过 limit，且单用户数据规模不影响查询成本。
        """
        if limit <= 0:
            return AuthorizedContext(
                user_id=self.user.id, entries=[], preferences=[], memories=[], total=0
            )

        preferences = list(
            (
                await self.session.execute(
                    select(PersonalPreference)
                    .where(
                        PersonalPreference.user_id == self.user.id,
                        PersonalPreference.tenant_id == self.user.tenant_id,
                        PersonalPreference.is_active.is_(True),
                    )
                    .order_by(
                        PersonalPreference.updated_at.desc(),
                        PersonalPreference.id.desc(),
                    )
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        now = datetime.now(UTC)
        memories = list(
            (
                await self.session.execute(
                    select(PersonalMemory)
                    .where(
                        PersonalMemory.user_id == self.user.id,
                        PersonalMemory.tenant_id == self.user.tenant_id,
                        PersonalMemory.is_confirmed.is_(True),
                        # 过期记忆（expires_at < now）不得进入授权上下文；无过期时间视为长期有效
                        or_(
                            PersonalMemory.expires_at.is_(None),
                            PersonalMemory.expires_at >= now,
                        ),
                    )
                    .order_by(
                        PersonalMemory.updated_at.desc(),
                        PersonalMemory.id.desc(),
                    )
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )

        entries: list[tuple[AuthorizedContextEntry, PersonalPreference | PersonalMemory]] = []
        for pref in preferences:
            entries.append(
                (
                    AuthorizedContextEntry(
                        kind="preference",
                        id=pref.id,
                        content=f"{pref.pref_category}.{pref.pref_key}",
                        updated_at=pref.updated_at,
                        pref_category=pref.pref_category,
                        pref_key=pref.pref_key,
                        pref_value=pref.pref_value,
                    ),
                    pref,
                )
            )
        for memory in memories:
            entries.append(
                (
                    AuthorizedContextEntry(
                        kind="memory",
                        id=memory.id,
                        content=memory.content,
                        updated_at=memory.updated_at,
                        memory_type=memory.memory_type,
                        memory_source=memory.memory_source,
                    ),
                    memory,
                )
            )
        entries.sort(key=lambda item: (item[0].updated_at, str(item[0].id)), reverse=True)
        selected = entries[:limit]

        return AuthorizedContext(
            user_id=self.user.id,
            entries=[entry for entry, _ in selected],
            preferences=[
                PreferenceOut.model_validate(row)
                for entry, row in selected
                if entry.kind == "preference"
            ],
            memories=[
                MemoryOut.model_validate(row)
                for entry, row in selected
                if entry.kind == "memory"
            ],
            total=len(selected),
        )


async def build_authorized_context(
    session: AsyncSession, user: User, limit: int = DEFAULT_CONTEXT_LIMIT
) -> AuthorizedContext:
    """C-PERSONAL-PROFILE@1 授权上下文入口（供后续 Agent 装配调用）。"""
    return await PreferenceMemoryService(session, user).build_authorized_context(limit=limit)