"""V1.1 确认执行器契约测试（C-UOW@1 / C-CONFIRM-EXEC@1 / REQ-TX-01~05 / CF-01~04 / ID-01~02 / AU-01）。

覆盖：
- 真实落行：repair 写工具经执行器在独立事务内写入 ``business_repair_orders``，执行记录
  ``verification_passed=true`` 且 ``input_summary`` 仅存摘要（不存明文）。
- 事务内失败：业务表 0 增长 + 任务 ``failed``。
- 提交后回查失败（monkeypatch）：任务 ``failed`` + ``needs_reconciliation=true`` +
  记录 ``verification_passed=false`` + ``409 VERIFICATION_FAILED``。
- 幂等：同 task 重复 confirm → 409 ``DUPLICATE_SUBMISSION``；跨 task 同业务键 → 200
  ``duplicate=true`` + 首次单号。
- overrides 顺序：原始 hash 409 → 身份字段 400 → 白名单外 422 → 重算幂等键并落行。
- 第④步角色校验：403 ``TOOL_PERMISSION_DENIED`` + DENIED 记录，任务保持待确认。
"""

import uuid

import pytest
from sqlalchemy import func, select, update

from app.common.exceptions import BadRequestError
from app.models import (
    AgentExecutionRecord,
    BusinessRepairOrder,
    PersonalTask,
    User,
)
from app.modules.chat.tools.executor import (
    OverrideValidationError,
    ToolTransactionExecutor,
    VerificationFailedError,
    build_executor,
)
from app.modules.personal.task_service import (
    ConfirmationRequiredError,
    DuplicateSubmissionError,
    PersonalTaskService,
    ToolPermissionDeniedError,
    build_canonical_payload_hash,
)
from tests.conftest import login_headers, register_user

pytestmark = pytest.mark.anyio


async def _student(client, db_session, email: str) -> tuple[User, dict]:
    await register_user(client, email)
    headers = await login_headers(client, email)
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    return user, headers


def _repair_payload(tenant_id: uuid.UUID, user_id: uuid.UUID, *, description: str) -> dict:
    return {
        "building": "1 栋",
        "room": "101",
        "category": "水电",
        "description": description,
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
    }


async def _create_draft(
    client,
    headers,
    *,
    action_type: str,
    payload: dict,
    task_category: str,
    title: str,
) -> dict:
    resp = await client.post(
        "/api/v1/personal/tasks",
        json={
            "mode": "draft",
            "title": title,
            "source_type": "AGENT",
            "task_category": task_category,
            "pending_action_type": action_type,
            "pending_action_payload": payload,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _confirm(client, headers, task: dict, *, overrides: dict | None = None):
    body = {"confirmation_nonce": task["confirmation"]["nonce"]}
    if overrides is not None:
        body["overrides"] = overrides
    return await client.post(
        f"/api/v1/personal/tasks/{task['id']}/confirm", json=body, headers=headers
    )


async def _load_task(db_session, task_id: str) -> PersonalTask:
    await db_session.rollback()
    return (
        await db_session.execute(
            select(PersonalTask)
            .where(PersonalTask.id == uuid.UUID(task_id))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _load_records(db_session, task_id: str) -> list[AgentExecutionRecord]:
    await db_session.rollback()
    return list(
        (
            await db_session.execute(
                select(AgentExecutionRecord).where(
                    AgentExecutionRecord.task_id == uuid.UUID(task_id)
                )
            )
        ).scalars().all()
    )


async def _service(db_session, user_id: uuid.UUID) -> PersonalTaskService:
    """服务层构造：rollback 后 ORM user 已过期，按主键取干净对象。"""
    await db_session.rollback()
    user = await db_session.get(User, user_id)
    return PersonalTaskService(db_session, user, confirm_executor=build_executor())


async def test_confirm_writes_real_row_audits_and_rejects_repeat(client, db_session):
    user, headers = await _student(client, db_session, "v11-confirm@test.edu")
    user_id, tenant_id = user.id, user.tenant_id
    draft = await _create_draft(
        client,
        headers,
        action_type="create_repair_request",
        payload=_repair_payload(tenant_id, user_id, description="卫生间水管漏水"),
        task_category="REPAIR",
        title="宿舍报修：水管漏水",
    )

    confirmed = await _confirm(client, headers, draft)
    assert confirmed.status_code == 200, confirmed.text
    data = confirmed.json()["data"]
    assert data["status"] == "completed"
    assert data["duplicate"] is False
    payload = data["result_payload"]
    assert payload["business_table"] == "business_repair_orders"
    order_no = payload["order_no"]
    assert order_no and order_no.startswith("RP-")

    await db_session.rollback()
    rows = (
        await db_session.execute(
            select(BusinessRepairOrder).where(BusinessRepairOrder.student_id == user_id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].order_no == order_no
    assert rows[0].status == "submitted"
    assert rows[0].task_id == uuid.UUID(draft["id"])

    task = await _load_task(db_session, draft["id"])
    assert task.status == "completed"
    assert task.confirmation_nonce is None

    records = await _load_records(db_session, draft["id"])
    assert len(records) == 1
    record = records[0]
    assert record.status == "completed"
    assert record.verification_passed is True
    assert record.permission_passed is True
    assert record.tool_name == "submit_repair_order"
    # AU-01：只存摘要与字段名，不含明文入参
    assert "payload_digest" in record.input_summary
    assert "description" in record.input_summary["fields"]
    assert "漏水" not in str(record.input_summary)

    repeated = await _confirm(client, headers, draft)
    assert repeated.status_code == 409, repeated.text
    assert repeated.json()["code"] == "DUPLICATE_SUBMISSION"


async def test_cross_task_same_business_key_returns_duplicate_with_first_order_no(
    client, db_session
):
    user, headers = await _student(client, db_session, "v11-confirm-idem@test.edu")
    user_id, tenant_id = user.id, user.tenant_id
    payload = _repair_payload(tenant_id, user_id, description="电源插座损坏")
    first = await _create_draft(
        client,
        headers,
        action_type="create_repair_request",
        payload=payload,
        task_category="REPAIR",
        title="报修：插座",
    )
    first_done = await _confirm(client, headers, first)
    assert first_done.status_code == 200, first_done.text
    first_order_no = first_done.json()["data"]["result_payload"]["order_no"]

    # 模拟「首次任务完成后重新发起同一业务申请」：释放已完成任务的幂等键占用
    await db_session.execute(
        update(PersonalTask)
        .where(PersonalTask.id == uuid.UUID(first["id"]))
        .values(idempotency_key=None)
    )
    await db_session.commit()

    second = await _create_draft(
        client,
        headers,
        action_type="create_repair_request",
        payload=payload,
        task_category="REPAIR",
        title="报修：插座（再次）",
    )
    assert second["id"] != first["id"]

    second_done = await _confirm(client, headers, second)
    assert second_done.status_code == 200, second_done.text
    second_data = second_done.json()["data"]
    assert second_data["duplicate"] is True
    assert second_data["result_payload"]["order_no"] == first_order_no

    await db_session.rollback()
    count = (
        await db_session.execute(
            select(func.count(BusinessRepairOrder.id)).where(
                BusinessRepairOrder.student_id == user_id
            )
        )
    ).scalar_one()
    assert count == 1


async def test_in_tx_failure_rolls_back_business_rows_and_marks_task_failed(
    client, db_session, monkeypatch
):
    user, headers = await _student(client, db_session, "v11-confirm-fail@test.edu")
    user_id, tenant_id = user.id, user.tenant_id
    draft = await _create_draft(
        client,
        headers,
        action_type="create_repair_request",
        payload=_repair_payload(tenant_id, user_id, description="空调不制冷"),
        task_category="REPAIR",
        title="报修：空调",
    )

    async def _boom_in_tx(session, payload):
        raise RuntimeError("boom_in_tx")

    monkeypatch.setattr(
        "app.modules.chat.tools.personal_tools.submit_repair_order_in_tx", _boom_in_tx
    )

    service = await _service(db_session, user_id)
    with pytest.raises(RuntimeError):
        await service.confirm_task(
            uuid.UUID(draft["id"]), confirmation_nonce=draft["confirmation"]["nonce"]
        )

    await db_session.rollback()
    count = (
        await db_session.execute(
            select(func.count(BusinessRepairOrder.id)).where(
                BusinessRepairOrder.student_id == user_id
            )
        )
    ).scalar_one()
    assert count == 0

    task = await _load_task(db_session, draft["id"])
    assert task.status == "failed"
    assert task.error_message == "boom_in_tx"

    records = await _load_records(db_session, draft["id"])
    assert len(records) == 1
    assert records[0].status == "failed"
    assert records[0].verification_passed is None


async def test_post_commit_verification_failure_marks_reconciliation(
    client, db_session, monkeypatch
):
    user, headers = await _student(client, db_session, "v11-confirm-verify@test.edu")
    user_id, tenant_id = user.id, user.tenant_id
    draft = await _create_draft(
        client,
        headers,
        action_type="create_repair_request",
        payload=_repair_payload(tenant_id, user_id, description="门锁损坏"),
        task_category="REPAIR",
        title="报修：门锁",
    )

    original_verify = ToolTransactionExecutor._verify_rows
    calls = {"count": 0}

    async def _verify_once_then_fail(self, session, state):
        calls["count"] += 1
        if calls["count"] == 1:
            return await original_verify(self, session, state)
        return False

    monkeypatch.setattr(ToolTransactionExecutor, "_verify_rows", _verify_once_then_fail)

    service = await _service(db_session, user_id)
    with pytest.raises(VerificationFailedError) as exc_info:
        await service.confirm_task(
            uuid.UUID(draft["id"]), confirmation_nonce=draft["confirmation"]["nonce"]
        )
    assert exc_info.value.http_status == 409
    assert exc_info.value.code == "VERIFICATION_FAILED"
    assert calls["count"] >= 2

    task = await _load_task(db_session, draft["id"])
    assert task.status == "failed"
    assert task.result_payload["needs_reconciliation"] is True

    records = await _load_records(db_session, draft["id"])
    verified_failed = [
        record
        for record in records
        if record.verification_passed is False and record.status == "failed"
    ]
    assert verified_failed, [(r.status, r.verification_passed) for r in records]
    assert any(record.error_code == "verification_failed" for record in verified_failed)


async def test_overrides_validation_order_then_recompute(client, db_session):
    user, headers = await _student(client, db_session, "v11-confirm-overrides@test.edu")
    user_id, tenant_id = user.id, user.tenant_id
    original_payload = _repair_payload(tenant_id, user_id, description="洗手台漏水")
    draft = await _create_draft(
        client,
        headers,
        action_type="create_repair_request",
        payload=original_payload,
        task_category="REPAIR",
        title="报修：洗手台",
    )
    task_id = uuid.UUID(draft["id"])
    nonce = draft["confirmation"]["nonce"]
    service = await _service(db_session, user_id)

    # ① 原始载荷 canonical hash 不符 → 409
    tampered = {**original_payload, "description": "被篡改后的内容"}
    await db_session.execute(
        update(PersonalTask)
        .where(PersonalTask.id == task_id)
        .values(pending_action_payload=tampered)
    )
    await db_session.commit()
    with pytest.raises(ConfirmationRequiredError) as hash_error:
        await service.confirm_task(task_id, confirmation_nonce=nonce)
    assert hash_error.value.http_status == 409

    await db_session.execute(
        update(PersonalTask)
        .where(PersonalTask.id == task_id)
        .values(pending_action_payload=original_payload)
    )
    await db_session.commit()

    # ② 身份字段 → 400，不进入执行
    with pytest.raises(BadRequestError) as identity_error:
        await service.confirm_task(
            task_id, confirmation_nonce=nonce, overrides={"user_id": str(uuid.uuid4())}
        )
    assert identity_error.value.http_status == 400

    # ③ 白名单外字段 → 422
    with pytest.raises(OverrideValidationError) as unknown_error:
        await service.confirm_task(
            task_id, confirmation_nonce=nonce, overrides={"not_a_field": "x"}
        )
    assert unknown_error.value.http_status == 422

    task = await _load_task(db_session, draft["id"])
    assert task.status == "awaiting_confirmation"
    assert task.confirmation_nonce == nonce
    original_key = task.idempotency_key

    # ④ 合法 overrides 应用并重算 canonical hash
    service = await _service(db_session, user_id)
    result = await service.confirm_task(
        task_id, confirmation_nonce=nonce, overrides={"category": "家具门窗"}
    )
    assert result.status == "completed"

    merged = {**original_payload, "category": "家具门窗"}
    task = await _load_task(db_session, draft["id"])
    assert task.idempotency_key != original_key
    expected_key = build_canonical_payload_hash(
        "create_repair_request",
        tenant_id=tenant_id,
        user_id=user_id,
        business_fields=merged,
    )
    assert task.idempotency_key == expected_key

    await db_session.rollback()
    row = (
        await db_session.execute(
            select(BusinessRepairOrder).where(BusinessRepairOrder.student_id == user_id)
        )
    ).scalar_one()
    assert row.category == "家具门窗"


async def test_role_check_denies_with_403_and_denied_record(client, db_session):
    user, headers = await _student(client, db_session, "v11-confirm-role@test.edu")
    user_id, tenant_id = user.id, user.tenant_id
    payload = {
        "notice_type": "CLASS_NOTICE",
        "target_class_id": None,
        "assignment_id": None,
        "title": "关于期末考试安排的通知",
        "notice_content": "请同学们按时参加考试。",
        "publish_time": None,
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
    }
    draft = await _create_draft(
        client,
        headers,
        action_type="publish_class_notice",
        payload=payload,
        task_category="NOTICE",
        title="发布班级通知",
    )

    service = await _service(db_session, user_id)
    with pytest.raises(ToolPermissionDeniedError) as exc_info:
        await service.confirm_task(
            uuid.UUID(draft["id"]), confirmation_nonce=draft["confirmation"]["nonce"]
        )
    assert exc_info.value.http_status == 403
    assert exc_info.value.code == "TOOL_PERMISSION_DENIED"

    task = await _load_task(db_session, draft["id"])
    assert task.status == "awaiting_confirmation"
    assert task.confirmation_nonce == draft["confirmation"]["nonce"]

    records = await _load_records(db_session, draft["id"])
    assert len(records) == 1
    assert records[0].status == "DENIED"
    assert records[0].permission_passed is False
    assert records[0].error_code == "TOOL_PERMISSION_DENIED"

    await db_session.rollback()
    assert (
        await db_session.execute(select(func.count()).select_from(BusinessRepairOrder))
    ).scalar_one() == 0