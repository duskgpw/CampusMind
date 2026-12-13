"""P0-03 / P0-04 审计整改守卫测试（阶段 7 Batch 1A）。

覆盖：
- `ENV=prod` 或 `ENABLE_DEMO_RESET=false` 时 `/api/v1/admin/demo-env/reset` 返回 404；
- 真实业务记录（`is_mock_data=false`）不被演示重置清理；
- 重置成功写 `audit_logs(action="DEMO_RESET")`；
- `/api/v1/health` 在 db/redis 任一不可用时返回 503，全通时 200。
"""

import pytest
from sqlalchemy import select

import app.main as main_module
from app.core.config import settings
from app.models import (
    AuditLog,
    BusinessApplication,
    BusinessNotification,
    BusinessRepairOrder,
)
from tests.conftest import admin_headers, insert_user

pytestmark = pytest.mark.anyio

RESET_URL = "/api/v1/admin/demo-env/reset"


def test_business_models_default_to_real_data():
    """三张真实写工具落库的业务表：ORM 默认 is_mock_data=False。"""
    for model in (BusinessRepairOrder, BusinessNotification, BusinessApplication):
        default = model.__table__.c.is_mock_data.default
        assert default is not None and default.arg is False


async def test_demo_reset_404_in_prod(client, db_session, monkeypatch):
    """prod 环境下即使开关显式打开也不允许重置。"""
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "ENABLE_DEMO_RESET", True)
    _admin, headers = await admin_headers(db_session)

    resp = await client.post(RESET_URL, headers=headers)

    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"


async def test_demo_reset_404_when_switch_disabled(client, db_session, monkeypatch):
    """非 prod 但开关关闭（默认值）时同样 404。"""
    monkeypatch.setattr(settings, "ENV", "dev")
    monkeypatch.setattr(settings, "ENABLE_DEMO_RESET", False)
    _admin, headers = await admin_headers(db_session)

    resp = await client.post(RESET_URL, headers=headers)

    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"


async def test_demo_reset_keeps_real_records_and_writes_audit(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "ENV", "dev")
    monkeypatch.setattr(settings, "ENABLE_DEMO_RESET", True)
    admin, headers = await admin_headers(db_session)
    student = await insert_user(db_session, email="real-student@test.edu", role="STUDENT")
    tenant_id = student.tenant_id

    repair = BusinessRepairOrder(
        tenant_id=tenant_id,
        order_no="RP-20990101-0001",
        student_id=student.id,
        status="submitted",
    )
    notification = BusinessNotification(
        tenant_id=tenant_id,
        sender_id=student.id,
        notice_type="GENERAL",
        title="真实班级通知",
        content="真实写入内容",
        status="published",
    )
    application = BusinessApplication(
        tenant_id=tenant_id,
        user_id=student.id,
        app_type="SCHOLARSHIP",
        title="真实奖学金申请",
        status="submitted",
    )
    db_session.add_all([repair, notification, application])
    await db_session.commit()
    repair_id, notification_id, application_id = repair.id, notification.id, application.id

    resp = await client.post(RESET_URL, headers=headers)

    assert resp.status_code == 200, resp.text
    counts = resp.json()["data"]["counts"]
    assert counts["users"] == 8

    # 端点使用独立请求会话：回滚本地快照后按主键复核真实行
    await db_session.rollback()
    for model, pk in (
        (BusinessRepairOrder, repair_id),
        (BusinessNotification, notification_id),
        (BusinessApplication, application_id),
    ):
        row = (
            await db_session.execute(select(model).where(model.id == pk))
        ).scalar_one_or_none()
        assert row is not None, f"{model.__tablename__} 真实记录被重置删除"
        assert row.is_mock_data is False

    audits = (
        await db_session.execute(select(AuditLog).where(AuditLog.action == "DEMO_RESET"))
    ).scalars().all()
    assert len(audits) == 1
    assert audits[0].actor_id == admin.id
    assert audits[0].target_type == "demo_env"
    assert audits[0].detail["force"] is True
    assert audits[0].detail["counts"]["users"] == 8


async def test_health_503_when_db_down(client, monkeypatch):
    async def _up() -> bool:
        return True

    async def _down() -> bool:
        return False

    monkeypatch.setattr(main_module, "_check_db", _down)
    monkeypatch.setattr(main_module, "_check_redis", _up)

    resp = await client.get("/api/v1/health")

    assert resp.status_code == 503
    assert resp.json() == {"status": "degraded", "db": "down", "redis": "up"}


async def test_health_503_when_redis_down(client, monkeypatch):
    async def _up() -> bool:
        return True

    async def _down() -> bool:
        return False

    monkeypatch.setattr(main_module, "_check_db", _up)
    monkeypatch.setattr(main_module, "_check_redis", _down)

    resp = await client.get("/api/v1/health")

    assert resp.status_code == 503
    assert resp.json() == {"status": "degraded", "db": "up", "redis": "down"}


async def test_health_200_when_dependencies_up(client, monkeypatch):
    async def _up() -> bool:
        return True

    monkeypatch.setattr(main_module, "_check_db", _up)
    monkeypatch.setattr(main_module, "_check_redis", _up)

    resp = await client.get("/api/v1/health")

    assert resp.status_code == 200
    assert resp.json() == {"status": "healthy", "db": "up", "redis": "up"}