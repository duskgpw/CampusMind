"""AI 模型网关模块（T8）。

公开面（design.md C-LLM-GATEWAY@1）：LLMGateway / LLMResult / StreamChunk。
注意：包初始化不得导入子模块（app.models → ai_gateway.models 链路下会触发循环导入）；
消费方统一使用具体模块路径：from app.modules.ai_gateway.gateway import LLMGateway。
"""