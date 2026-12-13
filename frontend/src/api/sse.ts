import { ApiError, buildUrl, getToken, handleUnauthorized } from '@/api/client';
import type { Citation } from '@/types';

const FRAME_SEPARATOR = /\r?\n\r?\n/;

/** 单个 SSE 帧的字节上限（1 MiB），超限即中止，防止异常上游撑爆内存 */
export const MAX_FRAME_BYTES = 1024 * 1024;
/** 未成帧缓冲区的字节上限（4 MiB），超限即中止（如对端持续输出无分隔符数据） */
export const MAX_BUFFER_BYTES = 4 * 1024 * 1024;

/** SSE 帧/缓冲超限的可识别错误，code 便于上层区分于普通网络错误 */
export class SSEStreamLimitError extends Error {
  constructor(
    public readonly code: 'SSE_FRAME_TOO_LARGE' | 'SSE_BUFFER_TOO_LARGE',
    message: string,
  ) {
    super(message);
    this.name = 'SSEStreamLimitError';
  }
}

/** meta 帧（API_SPECIFICATION.md §4.2；stage/agents 为 api-contract 约定的向后兼容可选字段） */
export interface SSEMeta {
  user_message_id: string;
  intent_type: string;
  stage?: string;
  agents?: string[];
}

/** done 帧（agents_involved 为 api-contract 约定的向后兼容可选字段） */
export interface SSEDone {
  assistant_message_id: string;
  conversation_title: string;
  model_name: string;
  is_fallback: boolean;
  usage?: { prompt_tokens: number; completion_tokens: number };
  remaining_quota: number | null;
  agents_involved?: string[];
}

/** error 帧 */
export interface SSEError {
  code: string;
  message: string;
}

/** tool_call 帧（V1.1 可选帧，C-SSE-FRAMES@1；start 帧可能不含 ok/summary） */
export interface SSEToolCall {
  phase: 'start' | 'end';
  tool_name: string;
  ok?: boolean;
  summary?: string;
}

/** confirmation_required 帧：nonce 仅用于前端展示与回传，不构成服务端授权依据（REQ-SSE-03） */
export interface SSEConfirmationRequired {
  task_id: string;
  action_type: string;
  nonce: string;
  title?: string;
  preview?: string;
}

export interface SSEHandlers {
  onMeta?: (data: SSEMeta) => void;
  onCitations?: (citations: Citation[]) => void;
  onDelta?: (content: string) => void;
  onToolCall?: (data: SSEToolCall) => void;
  onConfirmationRequired?: (data: SSEConfirmationRequired) => void;
  onDone?: (data: SSEDone) => void;
  onError?: (data: SSEError) => void;
}

export interface StreamOptions {
  /** 传入以支持用户主动中断（后端会持久化已生成的部分内容） */
  signal?: AbortSignal;
}

/**
 * SSE 流式解析器：fetch + ReadableStream 解析 text/event-stream，
 * 按事件帧分发给 handlers；HTTP 非 200 时解析包络并抛 ApiError。
 * path 传完整接口路径（如 '/api/v1/conversations/{id}/messages'）。
 */
export async function streamSSE(
  path: string,
  body: unknown,
  handlers: SSEHandlers,
  options: StreamOptions = {},
): Promise<void> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(buildUrl(path), {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    signal: options.signal,
  });

  if (!res.ok || !res.body) {
    if (res.status === 401) {
      handleUnauthorized();
    }
    let code = `HTTP_${res.status}`;
    let message = `请求失败（HTTP ${res.status}）`;
    try {
      const envelope = (await res.json()) as { code?: string; message?: string };
      if (envelope?.code) code = envelope.code;
      if (envelope?.message) message = envelope.message;
    } catch {
      /* 非 JSON 错误体按默认文案 */
    }
    throw new ApiError(message, code, res.status);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  const encoder = new TextEncoder();
  const byteLength = (s: string) => encoder.encode(s).byteLength;
  let buffer = '';

  const dispatch = (rawFrame: string) => {
    const frame = rawFrame.replace(/\r/g, '');
    let event = 'message';
    const dataLines: string[] = [];
    for (const line of frame.split('\n')) {
      if (line.startsWith('event:')) {
        event = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    let data: unknown;
    try {
      data = JSON.parse(dataLines.join('\n'));
    } catch {
      return;
    }
    switch (event) {
      case 'meta':
        handlers.onMeta?.(data as SSEMeta);
        break;
      case 'citations':
        handlers.onCitations?.((data as { citations?: Citation[] }).citations ?? []);
        break;
      case 'delta':
        handlers.onDelta?.((data as { content?: string }).content ?? '');
        break;
      // V1.1 可选帧：未传 handler 时静默忽略，连接与后续 done 不受影响（REQ-SSE-02）
      case 'tool_call':
        handlers.onToolCall?.(data as SSEToolCall);
        break;
      case 'confirmation_required':
        handlers.onConfirmationRequired?.(data as SSEConfirmationRequired);
        break;
      case 'done':
        handlers.onDone?.(data as SSEDone);
        break;
      case 'error':
        handlers.onError?.(data as SSEError);
        break;
      default:
        break;
    }
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // 帧分隔符兼容 LF 与 CRLF（sse-starlette 默认输出 \r\n）
      let sep: RegExpExecArray | null;
      while ((sep = FRAME_SEPARATOR.exec(buffer)) !== null) {
        const frame = buffer.slice(0, sep.index);
        buffer = buffer.slice(sep.index + sep[0].length);
        if (byteLength(frame) > MAX_FRAME_BYTES) {
          throw new SSEStreamLimitError(
            'SSE_FRAME_TOO_LARGE',
            `SSE 单帧超过上限（${MAX_FRAME_BYTES} 字节）`,
          );
        }
        if (frame.trim()) dispatch(frame);
      }
      if (byteLength(buffer) > MAX_BUFFER_BYTES) {
        throw new SSEStreamLimitError(
          'SSE_BUFFER_TOO_LARGE',
          `SSE 缓冲区超过上限（${MAX_BUFFER_BYTES} 字节）`,
        );
      }
    }
    if (buffer.trim()) {
      if (byteLength(buffer) > MAX_FRAME_BYTES) {
        throw new SSEStreamLimitError(
          'SSE_FRAME_TOO_LARGE',
          `SSE 单帧超过上限（${MAX_FRAME_BYTES} 字节）`,
        );
      }
      dispatch(buffer);
    }
  } catch (err) {
    // 超限或读取中断时主动取消底层流，避免继续占用连接与内存
    await reader.cancel().catch(() => undefined);
    throw err;
  } finally {
    reader.releaseLock();
  }
}