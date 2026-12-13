"""LLM 网关（design.md C-LLM-GATEWAY@1）。

统一封装 OpenAI 兼容协议的模型调用与主备容灾：
- Chat：首包（建立连接到收到响应头）8s 超时；HTTP 429/5xx、连接错误、超时且尚未向
  调用方吐出任何正文时，写一条 FAILED 流水后切 BACKUP 重试一次；流中途断开或卡死
  抛 AiProviderUnavailableError（不自动重试，避免正文拼接错乱）。主备均失败抛
  AiProviderUnavailableError。
- 每次上游尝试（成功/切换/失败）在调用方事务内写一条 ai_usage_logs（INSERT+flush、
  不自行 commit，由 T9/T10 调用方统一提交）；上游未返回用量时以 tiktoken 本地兜底
  测算；error_detail 仅含异常分类摘要，严禁写入任何对话正文。
- Embedding：按 settings.EMBEDDING_BATCH_SIZE 分批调用，请求体显式携带
  dimensions=settings.EMBEDDING_DIM 与 encoding_format="float"，返回顺序与输入一一
  对应，多次分批合计写一条 EMBEDDING 流水（Embedding 不做主备切换，由 T9 的 ARQ
  失败重试兜底）。
- 工具调用（C-GATEWAY-TOOLS@1）：chat 接口按 OpenAI 兼容格式透传可选 tools/tool_choice
  （缺省时请求体不出现这两个键，保持原 5 键不变）；响应 message.tool_calls 规范化为
  [{id, type:"function", function:{name, arguments}}]，流式 delta.tool_calls 按 index 拼接
  （id/type/name 取首片、arguments 累加）。上游未返回 tool_calls 或条目无函数名时返回
  None 而不抛异常，供上层回退；tools 请求的失败处理仍沿用原有主备容灾与计费逻辑。
"""

import asyncio
import json
import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import AsyncIterator
from zoneinfo import ZoneInfo

import httpx
import tiktoken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AiProviderUnavailableError
from app.core import net_guard
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.net_guard import UnsafeUrlError
from app.core.security import decrypt_api_key
from app.models import AiModelConfig, AiUsageLog

logger = logging.getLogger("app.ai_gateway")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
# 契约（R7）：主模型"首个非空正文 delta"超时上限
FIRST_PACKET_TIMEOUT_SECONDS = 8.0
# 契约（R7）：单次请求（PRIMARY + BACKUP 重试共享）的总预算，切换不重置计时
TOTAL_BUDGET_SECONDS = 30.0
# 每次调用最多尝试 PRIMARY + BACKUP 各一次
_MAX_ATTEMPTS = 2
# Embedding 为非流式批量请求，不受"首包 8s"约束；高并发下 TLS 握手偶发排队，
# 单独放宽连接/写入/池等待超时，避免 worker 批量向量化时 ConnectTimeout 误判失败
EMBEDDING_CONNECT_TIMEOUT_SECONDS = 20.0
# S-M3：上游响应体/单行字节硬上限，防止异常上游返回超大响应或超长行导致 OOM
MAX_RESPONSE_BYTES = 8 * 1024 * 1024   # 非流式响应体累计上限：8MiB
MAX_LINE_BYTES = 1 * 1024 * 1024       # 流式 SSE 单行上限：1MiB


class _StreamInterruptedError(Exception):
    """内部标记：流式响应已开始后中断/卡死，不可自动重试。"""


class _FirstPacketTimeout(Exception):
    """内部标记：尚未吐出任何正文即超时/无正文，允许切 BACKUP。"""


class _StreamPrematureEnd(Exception):
    """内部标记：上游流在未见完成标志（[DONE]/finish_reason）即 EOF，属提前结束。"""


@dataclass
class LLMResult:
    content: str
    model_name: str
    is_fallback: bool
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    config_id: str
    # C-GATEWAY-TOOLS@1：规范化的工具调用；上游未返回时为 None（含未启用 tools 的调用）
    tool_calls: list[dict] | None = None
    # A5：上游 finish_reason（stop/length/...），供 done 帧与验收扫描透传
    finish_reason: str | None = None


@dataclass
class StreamChunk:
    delta: str | None = None        # 增量文本
    finished: bool = False          # True 时 result 必非 None
    result: LLMResult | None = None


class LLMGateway:
    def __init__(
        self,
        session: AsyncSession,
        tenant_id: str,
        *,
        user_id: str | None = None,
        conversation_id: str | None = None,
    ) -> None:
        # user_id/conversation_id 为契约签名的可选扩展，仅用于 ai_usage_logs 记账归属：
        # C-QUOTA-SVC@1 配额计数按 user_id 统计，缺省 None（后台 Embedding 任务可不传）
        self._session = session
        self._tenant_id = tenant_id
        self._user_id = user_id
        self._conversation_id = conversation_id
        self._encoder = None

    # ---------- 公开接口 ----------

    async def chat_completion(
        self,
        *,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
        model_type: str = "CHAT",
        usage_type: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> LLMResult:
        configs = await self._load_configs(model_type)
        if not configs:
            raise AiProviderUnavailableError("当前租户尚未配置可用的 AI 模型，请联系管理员")
        log_type = usage_type or model_type
        # 主备共享同一总预算，切换不重置计时
        deadline = time.monotonic() + TOTAL_BUDGET_SECONDS
        for attempt, config in enumerate(configs[:_MAX_ATTEMPTS]):
            is_fallback = attempt > 0
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            start = time.perf_counter()
            try:
                content, tool_calls, usage = await asyncio.wait_for(
                    self._request_chat(
                        config,
                        messages,
                        temperature,
                        max_tokens,
                        tools=tools,
                        tool_choice=tool_choice,
                    ),
                    timeout=remaining,
                )
            except Exception as exc:
                await self._log_usage(
                    config=config,
                    usage_type=log_type,
                    status="FAILED",
                    is_fallback=is_fallback,
                    error_code=self._classify_error(exc),
                    error_detail=self._safe_detail(exc),
                    latency_ms=self._elapsed_ms(start),
                )
                continue
            prompt_tokens, completion_tokens = self._tokens_from(usage, messages, content)
            latency_ms = self._elapsed_ms(start)
            await self._log_usage(
                config=config,
                usage_type=log_type,
                status="SUCCESS",
                is_fallback=is_fallback,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
            return LLMResult(
                content=content,
                model_name=config.model_name,
                is_fallback=is_fallback,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency_ms,
                config_id=str(config.id),
                tool_calls=tool_calls,
                finish_reason=(usage or {}).get("finish_reason"),
            )
        raise AiProviderUnavailableError("AI 服务暂时不可用（主备模型均调用失败），请稍后再试")

    def chat_completion_stream(
        self,
        *,
        messages: list[dict],
        temperature: float | None = None,
        max_tokens: int | None = None,
        model_type: str = "CHAT",
        usage_type: str | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> AsyncIterator[StreamChunk]:
        return self._chat_stream(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            model_type=model_type,
            usage_type=usage_type or model_type,
            tools=tools,
            tool_choice=tool_choice,
        )

    async def create_embeddings(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        configs = await self._load_configs("EMBEDDING")
        if not configs:
            raise AiProviderUnavailableError("当前租户尚未配置可用的 Embedding 模型，请联系管理员")
        config = configs[0]
        start = time.perf_counter()
        batch_size = max(1, settings.EMBEDDING_BATCH_SIZE)
        batches = [texts[i : i + batch_size] for i in range(0, len(texts), batch_size)]
        vectors: list[list[float]] = []
        upstream_tokens = 0
        try:
            for batch in batches:
                batch_vectors, prompt_tokens = await self._request_embeddings(config, batch)
                if len(batch_vectors) != len(batch):
                    raise AiProviderUnavailableError("Embedding 服务返回向量数量与输入不一致")
                vectors.extend(batch_vectors)
                upstream_tokens += prompt_tokens
            total_prompt = upstream_tokens or sum(self._count_tokens(t) for t in texts)
            await self._log_usage(
                config=config,
                usage_type="EMBEDDING",
                status="SUCCESS",
                latency_ms=self._elapsed_ms(start),
                prompt_tokens=total_prompt,
            )
            return vectors
        except Exception as exc:
            # 多批合计一条流水：任一批失败即整体失败，仅记一条 FAILED
            await self._log_usage(
                config=config,
                usage_type="EMBEDDING",
                status="FAILED",
                error_code=self._classify_error(exc),
                error_detail=self._safe_detail(exc),
                latency_ms=self._elapsed_ms(start),
            )
            raise AiProviderUnavailableError("Embedding 服务调用失败，请稍后重试") from exc

    # ---------- 流式内部实现 ----------

    async def _chat_stream(
        self,
        *,
        messages: list[dict],
        temperature: float | None,
        max_tokens: int | None,
        model_type: str,
        usage_type: str,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> AsyncIterator[StreamChunk]:
        configs = await self._load_configs(model_type)
        if not configs:
            raise AiProviderUnavailableError("当前租户尚未配置可用的 AI 模型，请联系管理员")
        # 主备共享同一总预算：切换不重置计时（默认 30s）
        deadline = time.monotonic() + TOTAL_BUDGET_SECONDS

        for attempt, config in enumerate(configs[:_MAX_ATTEMPTS]):
            is_fallback = attempt > 0
            start = time.perf_counter()
            attempt_start = time.monotonic()
            # M03-P1-02：每次尝试一次性固定"首正文"截止点 = min(尝试开始+8s, 全局30s 截止)；
            # 仅含 usage 而无正文的帧不得重置该窗口。
            first_body_deadline = min(attempt_start + FIRST_PACKET_TIMEOUT_SECONDS, deadline)
            chunks: list[str] = []
            upstream_usage: dict | None = None
            yielded_any = False
            tool_calls_acc: dict[int, dict] = {}
            # 启用 tools 时走支持 delta.tool_calls 的生成器；未启用保持原生成器不变
            aiter = (
                self._iter_stream_events(
                    config, messages, temperature, max_tokens, tools, tool_choice
                )
                if tools
                else self._iter_stream_deltas(config, messages, temperature, max_tokens)
            ).__aiter__()
            try:
                # 首包阶段：以"首个非空正文 delta"为达标标志（响应头不算）
                while True:
                    wait_for_first = first_body_deadline - time.monotonic()
                    if wait_for_first <= 0:
                        raise _FirstPacketTimeout("first body deadline exceeded")
                    try:
                        frame = await asyncio.wait_for(
                            aiter.__anext__(),
                            timeout=wait_for_first,
                        )
                    except StopAsyncIteration:
                        raise _FirstPacketTimeout("stream ended before first content") from None
                    except TimeoutError as exc:
                        raise _FirstPacketTimeout("first packet timeout") from exc
                    delta, tool_deltas, usage = self._split_stream_frame(frame)
                    if usage:
                        upstream_usage = usage
                    if tool_deltas:
                        self._merge_tool_call_deltas(tool_calls_acc, tool_deltas)
                    if delta:
                        chunks.append(delta)
                        yielded_any = True
                        yield StreamChunk(delta=delta)
                        break
                    if tool_deltas:
                        # 纯工具调用帧无正文：视为上游已开始产出，结束首包窗口（不下发正文帧）
                        break
                # 后续阶段：受共享总预算约束；已吐正文时不再允许切换
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise _StreamInterruptedError("total budget exhausted mid-stream")
                    try:
                        frame = await asyncio.wait_for(
                            aiter.__anext__(), timeout=remaining
                        )
                    except StopAsyncIteration:
                        break
                    except TimeoutError as exc:
                        raise _StreamInterruptedError("stream chunk wait timeout") from exc
                    delta, tool_deltas, usage = self._split_stream_frame(frame)
                    if usage:
                        upstream_usage = usage
                    if tool_deltas:
                        self._merge_tool_call_deltas(tool_calls_acc, tool_deltas)
                    if delta:
                        chunks.append(delta)
                        yielded_any = True
                        yield StreamChunk(delta=delta)
            except (asyncio.CancelledError, GeneratorExit):
                # S-M5：客户端断连/生成器被关闭（BaseException）时关闭上游流并补写 FAILED 流水，
                # 保证不泄漏上游连接、计费可见，随后向外传播原始退出信号
                await self._close_stream(aiter)
                try:
                    # P1-02：断连流水带上已实际产生的 token（上游已消耗 prompt + 已下发正文），
                    # 供配额口径识别"部分输出断连"计入用量
                    abort_prompt, abort_completion = self._tokens_from(
                        upstream_usage, messages, "".join(chunks)
                    )
                    await self._log_usage(
                        config=config,
                        usage_type=usage_type,
                        status="FAILED",
                        is_fallback=is_fallback,
                        error_code="CLIENT_ABORTED",
                        error_detail="客户端已断开",
                        latency_ms=self._elapsed_ms(start),
                        prompt_tokens=abort_prompt,
                        completion_tokens=abort_completion,
                    )
                except BaseException:
                    # 断连清理阶段：补写流水失败不得阻断后续关闭/传播
                    pass
                raise
            except Exception as exc:
                if yielded_any:
                    # 已向调用方吐出正文：只能报错（SSE error 帧），绝不切换备用
                    await self._log_usage(
                        config=config,
                        usage_type=usage_type,
                        status="FAILED",
                        is_fallback=is_fallback,
                        error_code="STREAM_BROKEN",
                        error_detail=self._safe_detail(exc),
                        latency_ms=self._elapsed_ms(start),
                    )
                    raise AiProviderUnavailableError("AI 流式响应中断，请重新发送消息") from exc
                # 尚未吐出正文：首包失败/超时，写 FAILED 流水后允许切 BACKUP 重试一次
                timed_out = isinstance(exc, _FirstPacketTimeout)
                await self._log_usage(
                    config=config,
                    usage_type=usage_type,
                    status="FAILED",
                    is_fallback=is_fallback,
                    error_code="FIRST_PACKET_TIMEOUT" if timed_out else self._classify_error(exc),
                    error_detail=self._safe_detail(exc),
                    latency_ms=self._elapsed_ms(start),
                )

                continue
            finally:
                await self._close_stream(aiter)
            content = "".join(chunks)
            tool_calls = self._finalize_tool_calls(tool_calls_acc)
            prompt_tokens, completion_tokens = self._tokens_from(upstream_usage, messages, content)
            latency_ms = self._elapsed_ms(start)
            await self._log_usage(
                config=config,
                usage_type=usage_type,
                status="SUCCESS",
                is_fallback=is_fallback,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
            yield StreamChunk(
                finished=True,
                result=LLMResult(
                    content=content,
                    model_name=config.model_name,
                    is_fallback=is_fallback,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    config_id=str(config.id),
                    tool_calls=tool_calls,
                    finish_reason=(upstream_usage or {}).get("finish_reason"),
                ),
            )
            return
        raise AiProviderUnavailableError("AI 服务暂时不可用（主备模型均调用失败），请稍后再试")

    async def _iter_stream_deltas(
        self,
        config: AiModelConfig,
        messages: list[dict],
        temperature: float | None,
        max_tokens: int | None,
    ) -> AsyncIterator[tuple[str, dict | None]]:
        async for delta, _tool_deltas, usage in self._iter_stream_events(
            config, messages, temperature, max_tokens, None, None
        ):
            yield delta, usage

    async def _iter_stream_events(
        self,
        config: AiModelConfig,
        messages: list[dict],
        temperature: float | None,
        max_tokens: int | None,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> AsyncIterator[tuple[str, list[dict] | None, dict | None]]:
        url = config.base_url.rstrip("/") + "/chat/completions"
        payload = self._chat_payload(
            config,
            messages,
            temperature,
            max_tokens,
            stream=True,
            tools=tools,
            tool_choice=tool_choice,
        )
        client, request = await net_guard.prepare_safe_request(
            "POST",
            url,
            headers=self._headers(config),
            json=payload,
            timeout=httpx.Timeout(
                connect=FIRST_PACKET_TIMEOUT_SECONDS,
                read=TOTAL_BUDGET_SECONDS,
                write=FIRST_PACKET_TIMEOUT_SECONDS,
                pool=FIRST_PACKET_TIMEOUT_SECONDS,
            ),
        )
        async with client:
            response = await client.send(request, stream=True)
            try:
                response.raise_for_status()
                completed = False
                async for raw_line in self._iter_limited_lines(response):
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:") :].strip()
                    if data == "[DONE]":
                        completed = True
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    usage = obj.get("usage")
                    # S-M4：上游 usage 非 dict（字符串/数字/数组）时规整为 None，避免后续取值抛错
                    if not isinstance(usage, dict):
                        usage = None
                    delta_content = ""
                    tool_deltas = None
                    choices = obj.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        delta_content = delta.get("content") or ""
                        tool_deltas = self._parse_tool_call_deltas(delta.get("tool_calls"))
                        # M03-P1-03：finish_reason 非 null 视为兼容供应商的显式完成标志
                        if choices[0].get("finish_reason") is not None:
                            completed = True
                            usage = dict(usage or {})
                            usage["finish_reason"] = choices[0].get("finish_reason")
                    if delta_content or tool_deltas or usage:
                        yield delta_content, tool_deltas, usage
                if not completed:
                    # 未见 [DONE]/finish_reason 即 EOF → 提前结束（由外层按是否已出正文分流）
                    raise _StreamPrematureEnd("upstream stream ended without completion marker")
            finally:
                await response.aclose()

    # ---------- 非流式内部实现 ----------

    async def _request_chat(
        self,
        config: AiModelConfig,
        messages: list[dict],
        temperature: float | None,
        max_tokens: int | None,
        *,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> tuple[str, list[dict] | None, dict | None]:
        url = config.base_url.rstrip("/") + "/chat/completions"
        payload = self._chat_payload(
            config,
            messages,
            temperature,
            max_tokens,
            stream=False,
            tools=tools,
            tool_choice=tool_choice,
        )
        client, request = await net_guard.prepare_safe_request(
            "POST",
            url,
            headers=self._headers(config),
            json=payload,
            timeout=httpx.Timeout(
                connect=FIRST_PACKET_TIMEOUT_SECONDS,
                read=self._upstream_read_timeout(config),
                write=FIRST_PACKET_TIMEOUT_SECONDS,
                pool=FIRST_PACKET_TIMEOUT_SECONDS,
            ),
        )
        async with client:
            response = await client.send(request, stream=True)
            try:
                response.raise_for_status()
                # 首包（响应头）8s；响应头到达后按配置的总超时放宽读取；累计字节受上限约束
                body = await asyncio.wait_for(
                    self._read_limited_body(response),
                    timeout=self._upstream_read_timeout(config),
                )
            finally:
                await response.aclose()
        data = json.loads(body)
        choices = data.get("choices") or []
        content = ""
        tool_calls: list[dict] | None = None
        raw_usage = data.get("usage")
        usage: dict = dict(raw_usage) if isinstance(raw_usage, dict) else {}
        if choices:
            message = choices[0].get("message") or {}
            content = message.get("content") or ""
            tool_calls = self._parse_tool_calls(message)
            usage["finish_reason"] = choices[0].get("finish_reason")
        return content, tool_calls, usage

    async def _request_embeddings(
        self, config: AiModelConfig, batch: list[str]
    ) -> tuple[list[list[float]], int]:
        url = config.base_url.rstrip("/") + "/embeddings"
        payload = {
            "model": config.model_name,
            "input": batch,
            "dimensions": settings.EMBEDDING_DIM,
            "encoding_format": "float",
        }
        client, request = await net_guard.prepare_safe_request(
            "POST",
            url,
            headers=self._headers(config),
            json=payload,
            timeout=httpx.Timeout(
                connect=EMBEDDING_CONNECT_TIMEOUT_SECONDS,
                read=self._upstream_read_timeout(config),
                write=EMBEDDING_CONNECT_TIMEOUT_SECONDS,
                pool=EMBEDDING_CONNECT_TIMEOUT_SECONDS,
            ),
        )
        async with client:
            response = await client.send(request, stream=True)
            try:
                response.raise_for_status()
                body = await asyncio.wait_for(
                    self._read_limited_body(response),
                    timeout=self._upstream_read_timeout(config),
                )
            finally:
                await response.aclose()
        data = json.loads(body)
        items = sorted(data.get("data") or [], key=lambda item: item.get("index", 0))
        vectors = [list(item["embedding"]) for item in items]
        usage = data.get("usage")
        prompt_tokens = int(usage.get("prompt_tokens") or 0) if isinstance(usage, dict) else 0
        return vectors, prompt_tokens

    # ---------- 公共辅助 ----------

    @staticmethod
    async def _close_stream(aiter) -> None:
        close = getattr(aiter, "aclose", None)
        if close is None:
            return
        try:
            await close()
        except BaseException:
            # 关闭清理阶段吞掉所有异常（含取消断连），避免覆盖原始退出信号
            pass

    @staticmethod
    async def _read_limited_body(response: httpx.Response) -> bytes:
        """累计读取非流式响应体，超过 MAX_RESPONSE_BYTES 即中断并抛错（防 OOM）。"""
        total = 0
        parts: list[bytes] = []
        async for chunk in response.aiter_bytes():
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                raise AiProviderUnavailableError(
                    f"上游响应体超过上限 {MAX_RESPONSE_BYTES} 字节"
                )
            parts.append(chunk)
        return b"".join(parts)

    @staticmethod
    async def _iter_limited_lines(response: httpx.Response) -> AsyncIterator[str]:
        """按行解码流式响应，单行超过 MAX_LINE_BYTES 即抛 _StreamInterruptedError（防超长行 OOM）。"""
        buffer = b""
        async for chunk in response.aiter_bytes():
            buffer += chunk
            while True:
                newline = buffer.find(b"\n")
                if newline == -1:
                    break
                line = buffer[:newline]
                buffer = buffer[newline + 1 :]
                if line.endswith(b"\r"):
                    line = line[:-1]
                if len(line) > MAX_LINE_BYTES:
                    raise _StreamInterruptedError("上游流式响应单行超过 MAX_LINE_BYTES 上限")
                yield line.decode("utf-8", errors="replace")
            if len(buffer) > MAX_LINE_BYTES:
                raise _StreamInterruptedError("上游流式响应单行超过 MAX_LINE_BYTES 上限")
        if buffer:
            if len(buffer) > MAX_LINE_BYTES:
                raise _StreamInterruptedError("上游流式响应单行超过 MAX_LINE_BYTES 上限")
            yield buffer.decode("utf-8", errors="replace")

    def _headers(self, config: AiModelConfig) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {decrypt_api_key(config.encrypted_api_key)}",
            "Content-Type": "application/json",
        }

    def _chat_payload(
        self,
        config: AiModelConfig,
        messages: list[dict],
        temperature: float | None,
        max_tokens: int | None,
        *,
        stream: bool,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
    ) -> dict:
        payload: dict = {"model": config.model_name, "messages": messages, "stream": stream}
        temp = temperature if temperature is not None else config.temperature
        if temp is not None:
            payload["temperature"] = float(temp)
        max_out = max_tokens if max_tokens is not None else config.max_tokens
        if max_out:
            payload["max_tokens"] = int(max_out)
        # 未启用/空列表时不写工具字段，保持原请求体形态；tool_choice 仅随 tools 一起出现
        normalized_tools = self._normalize_tools(tools)
        if normalized_tools:
            payload["tools"] = normalized_tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        return payload

    # ---------- 工具调用（C-GATEWAY-TOOLS@1） ----------

    @staticmethod
    def _normalize_tools(tools: list[dict] | None) -> list[dict] | None:
        if not tools:
            return None
        normalized = [dict(item) for item in tools if isinstance(item, dict)]
        return normalized or None

    @staticmethod
    def _parse_tool_calls(message: dict) -> list[dict] | None:
        """规范化非流式 message.tool_calls；无有效条目返回 None（不抛异常）。"""
        raw = (message or {}).get("tool_calls")
        if not isinstance(raw, list):
            return None
        calls: list[dict] = []
        for pos, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            function = item.get("function") or {}
            name = function.get("name")
            if not isinstance(name, str) or not name:
                continue
            arguments = function.get("arguments")
            if isinstance(arguments, (dict, list)):
                arguments = json.dumps(arguments, ensure_ascii=False)
            elif arguments is None:
                arguments = ""
            elif not isinstance(arguments, str):
                arguments = str(arguments)
            calls.append(
                {
                    "id": item.get("id") or f"call_{pos}",
                    "type": item.get("type") or "function",
                    "function": {"name": name, "arguments": arguments},
                }
            )
        return calls or None

    @staticmethod
    def _parse_tool_call_deltas(raw) -> list[dict] | None:
        """规范化流式 delta.tool_calls 分片；index 缺省时按分片位置补位。"""
        if not isinstance(raw, list) or not raw:
            return None
        deltas: list[dict] = []
        for pos, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            index = item.get("index")
            if not isinstance(index, int):
                index = pos
            function = item.get("function") or {}
            deltas.append(
                {
                    "index": index,
                    "id": item.get("id"),
                    "type": item.get("type"),
                    "function": {
                        "name": function.get("name"),
                        "arguments": function.get("arguments"),
                    },
                }
            )
        return deltas or None

    @staticmethod
    def _merge_tool_call_deltas(acc: dict[int, dict], deltas: list[dict]) -> None:
        """按 index 拼接：id/type/name 取首个非空值，arguments 逐片累加。"""
        for item in deltas:
            try:
                index = int(item.get("index") or 0)
            except (TypeError, ValueError):
                index = 0
            entry = acc.setdefault(
                index,
                {"id": None, "type": None, "function": {"name": None, "arguments": ""}},
            )
            if not entry["id"] and item.get("id"):
                entry["id"] = item["id"]
            if not entry["type"] and item.get("type"):
                entry["type"] = item["type"]
            function = item.get("function") or {}
            if not entry["function"]["name"] and function.get("name"):
                entry["function"]["name"] = function["name"]
            args_delta = function.get("arguments")
            if isinstance(args_delta, str):
                entry["function"]["arguments"] += args_delta
            elif isinstance(args_delta, (dict, list)):
                entry["function"]["arguments"] += json.dumps(args_delta, ensure_ascii=False)

    @staticmethod
    def _finalize_tool_calls(acc: dict[int, dict]) -> list[dict] | None:
        if not acc:
            return None
        calls: list[dict] = []
        for pos, index in enumerate(sorted(acc)):
            entry = acc[index]
            name = entry["function"]["name"]
            if not name:
                continue
            calls.append(
                {
                    "id": entry["id"] or f"call_{pos}",
                    "type": entry["type"] or "function",
                    "function": {"name": name, "arguments": entry["function"]["arguments"] or ""},
                }
            )
        return calls or None

    @staticmethod
    def _split_stream_frame(frame) -> tuple[str, list[dict] | None, dict | None]:
        """兼容 (content, tool_deltas, usage) 与可替换生成器的旧 (content, usage) 帧。"""
        if len(frame) == 2:
            content, usage = frame
            return content or "", None, usage
        content, tool_deltas, usage = frame
        return content or "", tool_deltas, usage

    def _upstream_read_timeout(self, config: AiModelConfig) -> float:
        return float(config.timeout_seconds or 30)

    async def _load_configs(self, model_type: str) -> list[AiModelConfig]:
        rows = (
            (
                await self._session.execute(
                    select(AiModelConfig).where(
                        AiModelConfig.tenant_id == self._tenant_id,
                        AiModelConfig.model_type == model_type,
                        AiModelConfig.priority_role.in_(("PRIMARY", "BACKUP")),
                    )
                )
            )
            .scalars()
            .all()
        )
        return sorted(rows, key=lambda c: 0 if c.priority_role == "PRIMARY" else 1)

    def _tokens_from(
        self, usage: dict | None, messages: list[dict], completion_text: str
    ) -> tuple[int, int]:
        # S-M4：usage 非 dict（字符串/数字/数组）时不得抛 AttributeError，回退本地估算仍计费
        # P1-02：上游 token 为 0/负数视为缺失，同样走 tiktoken 回退，避免"零 token"绕过计费
        prompt = sum(self._count_tokens(str(m.get("content") or "")) for m in messages)
        completion = self._count_tokens(completion_text) if completion_text else 0
        if isinstance(usage, dict):
            try:
                upstream_prompt = int(usage.get("prompt_tokens") or 0)
                upstream_completion = int(usage.get("completion_tokens") or 0)
            except (TypeError, ValueError):
                upstream_prompt = upstream_completion = 0
            return (
                upstream_prompt if upstream_prompt > 0 else prompt,
                upstream_completion if upstream_completion > 0 else completion,
            )
        return prompt, completion

    def _count_tokens(self, text: str) -> int:
        if self._encoder is None:
            try:
                self._encoder = tiktoken.get_encoding("cl100k_base")
            except Exception:
                self._encoder = False  # 编码表不可用时退化为字符数估算
        if self._encoder:
            try:
                return len(self._encoder.encode(text))
            except Exception:
                pass
        return max(1, math.ceil(len(text) / 2))

    async def _log_usage(
        self,
        *,
        config: AiModelConfig,
        usage_type: str,
        status: str,
        is_fallback: bool = False,
        error_code: str | None = None,
        error_detail: str | None = None,
        latency_ms: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> None:
        cost = (
            Decimal(str(config.input_price_per_1k or 0)) * Decimal(prompt_tokens)
            + Decimal(str(config.output_price_per_1k or 0)) * Decimal(completion_tokens)
        ) / Decimal(1000)
        log = AiUsageLog(
            tenant_id=self._tenant_id,
            user_id=self._user_id,
            conversation_id=self._conversation_id,
            usage_date=datetime.now(SHANGHAI_TZ).date(),
            usage_type=usage_type,
            provider=config.provider,
            model_name=config.model_name,
            is_fallback=is_fallback,
            status=status,
            error_code=error_code,
            error_detail=error_detail,
            latency_ms=int(latency_ms),
            prompt_tokens=int(prompt_tokens),
            completion_tokens=int(completion_tokens),
            total_tokens=int(prompt_tokens) + int(completion_tokens),
            estimated_cost=cost.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP),
        )
        # P1-02：流水走独立短事务提交，不随调用方事务回滚（断连/失败流水必须可见）；
        # shield 保证断连取消时不中断在途写入
        await asyncio.shield(self._write_usage_log(log))

    async def _write_usage_log(self, log: AiUsageLog) -> None:
        try:
            async with SessionLocal() as session:
                session.add(log)
                await session.commit()
        except Exception:
            # 记账失败不得影响主链路（回答已产出/已断连），记录后降级
            logger.warning("写入 ai_usage_logs 流水失败", exc_info=True)

    @staticmethod
    def _classify_error(exc: Exception) -> str:
        if isinstance(exc, _FirstPacketTimeout):
            return "FIRST_PACKET_TIMEOUT"
        if isinstance(exc, _StreamPrematureEnd):
            return "PREMATURE_EOF"
        if isinstance(exc, _StreamInterruptedError):
            return "STREAM_BROKEN"
        if isinstance(exc, UnsafeUrlError):
            return "UNSAFE_OUTBOUND_URL"
        if isinstance(exc, json.JSONDecodeError):
            return "UPSTREAM_ERROR"
        if isinstance(exc, httpx.HTTPStatusError):
            status_code = exc.response.status_code
            if status_code == 429:
                return "RATE_LIMIT_429"
            if status_code in (401, 403):
                return "AUTH_ERROR"
            if status_code >= 500:
                return "SERVER_ERROR_5XX"
            return f"HTTP_{status_code}"
        if isinstance(exc, httpx.ConnectTimeout):
            return "CONNECT_TIMEOUT"
        if isinstance(exc, httpx.ConnectError):
            return "CONNECT_ERROR"
        if isinstance(exc, httpx.TimeoutException):
            return "TIMEOUT"
        if isinstance(exc, httpx.HTTPError):
            return "NETWORK_ERROR"
        if isinstance(exc, ValueError):
            return "KEY_DECRYPT_ERROR"
        return "UPSTREAM_ERROR"

    @staticmethod
    def _safe_detail(exc: Exception) -> str:
        # 脱敏摘要：仅异常类型与状态码，不含请求/响应体（严禁写入对话正文）
        if isinstance(exc, httpx.HTTPStatusError):
            text = f"{type(exc).__name__} HTTP {exc.response.status_code}"
        else:
            text = f"{type(exc).__name__}: {exc}"
        return text[:500]

    @staticmethod
    def _elapsed_ms(start: float) -> int:
        return int((time.perf_counter() - start) * 1000)