"""真实模型联通探针：实测 EMBEDDING 维度与 CHAT 回答（容器内运行，读取已配置 Key）。

用法（容器内）：PYTHONPATH=/app python scripts/probe_real_models.py
输出：Embedding 维度是否 1024、CHAT 答案摘要、耗时。严禁打印任何密钥。
"""
import asyncio
import sys

from app.core.database import SessionLocal
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.tenants.service import TenantService  # 若不存在则用直查


async def main() -> int:
    async with SessionLocal() as session:
        # 取默认租户
        from sqlalchemy import select
        from app.modules.tenants.models import Tenant
        tenant = (await session.execute(select(Tenant).limit(1))).scalar_one_or_none()
        if tenant is None:
            print("NO_TENANT")
            return 1
        gw = LLMGateway(session=session, tenant_id=str(tenant.id))
        ok = True
        # 1) Embedding 实测
        try:
            vecs = await gw.create_embeddings(["云南财经大学校训是什么？"])
            dim = len(vecs[0]) if vecs and vecs[0] else 0
            print(f"EMBEDDING_OK dim={dim} expected=1024")
            if dim != 1024:
                print("EMBEDDING_DIM_MISMATCH")
                ok = False
        except Exception as exc:  # noqa: BLE001
            print(f"EMBEDDING_FAIL {type(exc).__name__}: {exc}")
            ok = False
        # 2) CHAT 实测（非流式）
        try:
            res = await gw.chat_completion(
                messages=[
                    {"role": "system", "content": "你是校园助手，只答一句。"},
                    {"role": "user", "content": "用一句话介绍云南财经大学。"},
                ],
                max_tokens=80,
                usage_type="PROBE",
            )
            print(f"CHAT_OK model={res.model_name} fallback={res.is_fallback} "
                  f"latency_ms={res.latency_ms} answer={res.content[:80]!r}")
        except Exception as exc:  # noqa: BLE001
            print(f"CHAT_FAIL {type(exc).__name__}: {exc}")
            ok = False
        # 3) 备用模型存在性
        from sqlalchemy import select as _select
        from app.modules.ai_gateway.models import AiModelConfig
        rows = (await session.execute(
            _select(AiModelConfig.priority_role, AiModelConfig.model_type, AiModelConfig.model_name)
        )).all()
        print("CONFIGS=" + ",".join(f"{r[1]}:{r[0]}:{r[2]}" for r in rows))
        await session.rollback()
        return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))