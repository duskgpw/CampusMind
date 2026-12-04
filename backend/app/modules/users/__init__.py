"""用户模块（T5）：个人资料与管理端用户管控。

模块级 router（prefix=/api/v1/users）与管理端 admin_users_router
（prefix=/api/v1/admin/users，C-ROUTER-WIRING@1）。
注意：包初始化不得导入子模块（避免 app.models 循环导入）；
装配统一使用具体模块路径：from app.modules.users.router import router。
"""