"""认证模块（T5）：注册 / 登录 / 登出。

模块级 router（prefix=/api/v1/auth，C-ROUTER-WIRING@1）。
注意：包初始化不得导入子模块（避免 app.models 循环导入）；
装配统一使用具体模块路径：from app.modules.auth.router import router。
"""