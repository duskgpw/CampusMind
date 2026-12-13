"""全局配置（design.md C-ENV-CONFIG@1）。

消费方只 import settings，不得二次实例化。
JWT_SECRET 缺失或 APP_MASTER_KEY 解码长度 != 32 时，实例化即抛 RuntimeError（fail-fast）。
"""

import base64

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # 兼顾在 backend/ 目录直跑与在仓库根目录直跑两种开发方式；后者优先级更低
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        # compose 会注入 POSTGRES_* 等非本配置键，忽略即可
        extra="ignore",
    )

    APP_NAME: str = "CampusMind"
    ENV: str = "dev"  # dev | prod
    DEFAULT_TENANT_CODE: str = "ynufe"
    DATABASE_URL: str = "postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind"
    REDIS_URL: str = "redis://redis:6379/0"
    # 必填：缺失或为空时实例化立即失败
    JWT_SECRET: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_HOURS: int = 24
    # 必填：base64 解码后必须为 32 字节（AES-256 主密钥）
    APP_MASTER_KEY: str = ""
    EMBEDDING_DIM: int = 1024
    EMBEDDING_BATCH_SIZE: int = 10
    RETRIEVAL_TOP_K: int = 6
    RETRIEVAL_MIN_SCORE: float = 0.45
    # 分类优先检索的质量门：低于此值视为弱命中，需合并全库检索（中文跨句相似度常落 0.46~0.55）
    RETRIEVAL_STRONG_SCORE: float = 0.58
    # V1.1 编排入口（AgentOrchestrator.execute_v11）的整任务预算：显式传参覆盖，
    # 不写回 orchestrator.TASK_TIMEOUT_SECONDS=30 / AGENT_TIMEOUT_SECONDS=20 基线常量
    V11_TASK_TIMEOUT_SECONDS: int = 45
    # V1.1 演示账号（student1..5/teacher1..3@ynufe.edu.cn）的统一初始密码，供
    # seed-v11-demo 与演示环境重置使用；仅作用于演示数据，生产环境应覆盖
    V11_DEMO_PASSWORD: str = "Demo@12345"
    # 演示环境重置端点开关（P0-03）：默认关闭；ENV=prod 时无论取值一律禁用
    ENABLE_DEMO_RESET: bool = False
    UPLOAD_DIR: str = "/storage/uploads"
    MAX_UPLOAD_MB: int = 20
    # 可信反向代理网段（逗号分隔的 CIDR）：仅当直连对端在此网段内才采信
    # X-Forwarded-For / X-Real-IP，避免客户端伪造转发头绕过 IP 限流或污染审计 IP。
    # 默认覆盖环回与 RFC1918 内网（容器网桥、本机反代）。
    TRUSTED_PROXY_CIDRS: str = (
        "127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
    )
    INITIAL_ADMIN_EMAIL: str | None = None
    INITIAL_ADMIN_PASSWORD: str | None = None

    @field_validator("INITIAL_ADMIN_EMAIL", "INITIAL_ADMIN_PASSWORD", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        # .env 中留空（""）应等价于未设置（None），避免 CLI 误用空串创建管理员
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _validate_required_secrets(self) -> "Settings":
        if not self.JWT_SECRET:
            raise RuntimeError("JWT_SECRET 缺失或为空：请在环境变量或 .env 中配置后再启动")
        try:
            decoded = base64.b64decode(self.APP_MASTER_KEY, validate=True)
        except Exception as exc:
            raise RuntimeError(
                "APP_MASTER_KEY 不是合法的 base64 字符串（应为 `openssl rand -base64 32` 的产物）"
            ) from exc
        if len(decoded) != 32:
            raise RuntimeError(
                f"APP_MASTER_KEY 解码后必须为 32 字节，实际为 {len(decoded)} 字节"
            )
        return self


settings = Settings()