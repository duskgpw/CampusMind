"""阶段3自测辅助：探测后端 Python 依赖安装情况。"""
import importlib

MODULES = [
    "fastapi",
    "uvicorn",
    "pydantic",
    "pydantic_settings",
    "sqlalchemy",
    "alembic",
    "asyncpg",
    "redis",
    "arq",
    "argon2",
    "cryptography",
    "jwt",
    "httpx",
    "anyio",
    "pytest",
    "pytest_asyncio",
    "tiktoken",
    "multipart",
    "fitz",
    "docx",
    "pgvector",
]

if __name__ == "__main__":
    ok = 0
    miss = 0
    for name in MODULES:
        try:
            mod = importlib.import_module(name)
            version = getattr(mod, "__version__", "?")
            print(f"OK    {name:18s} {version}")
            ok += 1
        except Exception as exc:  # noqa: BLE001
            print(f"MISS  {name:18s} {type(exc).__name__}: {exc}")
            miss += 1
    print("=" * 50)
    print(f"已安装 {ok} 个 / 缺失 {miss} 个（共 {len(MODULES)}）")