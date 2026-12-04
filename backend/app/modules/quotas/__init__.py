"""配额模块（T8）。

公开面（design.md C-QUOTA-SVC@1）：QuotaService（分钟限流 + Asia/Shanghai 日配额）。
注意：包初始化不得导入子模块（避免 app.models 循环导入）；
消费方统一使用具体模块路径：from app.modules.quotas.service import QuotaService。
"""