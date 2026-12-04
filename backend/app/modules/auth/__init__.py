"""认证模块（T5）：注册 / 登录 / 登出。

模块级 router（prefix=/api/v1/auth，C-ROUTER-WIRING@1）。
"""

from app.modules.auth.router import router

__all__ = ["router"]