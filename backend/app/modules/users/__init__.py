"""用户模块（T5）：个人资料与管理端用户管控。

模块级 router（prefix=/api/v1/users）与管理端 admin_users_router
（prefix=/api/v1/admin/users，C-ROUTER-WIRING@1）。
"""

from app.modules.users.admin_router import admin_users_router
from app.modules.users.router import router

__all__ = ["admin_users_router", "router"]