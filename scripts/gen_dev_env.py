"""生成开发用 .env（读取 .env.example 模板，替换密钥占位；文件已被 .gitignore 忽略）。"""
import base64
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, ".env.example")
TARGET = os.path.join(ROOT, ".env")

with open(EXAMPLE, encoding="utf-8") as fh:
    lines = fh.read().splitlines()

jwt_secret = base64.urlsafe_b64encode(os.urandom(32)).decode()
master_key = base64.b64encode(os.urandom(32)).decode()

out = []
for line in lines:
    if line.startswith("JWT_SECRET="):
        line = "JWT_SECRET=" + jwt_secret
    elif line.startswith("APP_MASTER_KEY="):
        line = "APP_MASTER_KEY=" + master_key
    out.append(line)

with open(TARGET, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out) + "\n")
print("ENV_WRITTEN", TARGET)