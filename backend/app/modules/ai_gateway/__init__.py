"""AI 模型网关模块（T8）。

公开面（design.md C-LLM-GATEWAY@1）：LLMGateway / LLMResult / StreamChunk；
T9（create_embeddings）与 T10（chat）经本模块消费网关能力。
"""

from app.modules.ai_gateway.gateway import LLMGateway, LLMResult, StreamChunk

__all__ = ["LLMGateway", "LLMResult", "StreamChunk"]