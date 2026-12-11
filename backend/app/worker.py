"""ARQ Worker 入口（C-DOCKER@1：worker 服务 command = python -m app.worker）。

消费 Redis 队列任务 process_document(ctx, document_id)——知识库文档解析与向量化。
"""

from arq.connections import RedisSettings
from arq.cron import cron
from arq.worker import run_worker

from app.core.config import settings
from app.core.logging import setup_logging
from app.modules.knowledge.tasks import process_document
from app.modules.personal.knowledge_tasks import process_personal_document
from app.modules.personal.task_service import reap_stale_personal_tasks

setup_logging(settings.ENV)


class WorkerSettings:
    functions = [process_document, process_personal_document]
    # 个人任务看门狗：每 5 分钟扫描 running 超时任务并置 failed（条件更新幂等）
    cron_jobs = [
        cron(reap_stale_personal_tasks, minute=set(range(0, 60, 5))),
    ]
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    # 批量向量化对上游 QPS 敏感，并发过高会触发连接排队超时；2 路并发即可稳定吞吐
    max_jobs = 2
    # 大文档多批 embedding 耗时较长，放宽默认 300s 任务超时
    job_timeout = 600
    max_tries = 3


if __name__ == "__main__":
    run_worker(WorkerSettings)
