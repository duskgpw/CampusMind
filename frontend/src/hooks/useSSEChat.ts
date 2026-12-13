import { useCallback, useEffect, useRef, useState } from 'react';
import {
  streamSSE,
  type SSEConfirmationRequired,
  type SSEDone,
  type SSEError,
  type SSEMeta,
  type SSEToolCall,
} from '@/api/sse';
import type { Citation } from '@/types';

export type ChatPhase = 'idle' | 'streaming';

/** 流式进行中的助手回复(打字机渲染数据源) */
export interface StreamingAssistant {
  content: string;
  citations: Citation[];
  meta: SSEMeta | null;
}

/**
 * 单轮发送结果(定稿所需数据全部内聚在 outcome 中,页面无需回读 state):
 * - done:正常完成,content/citations 为完整回答
 * - error:后端 SSE error 帧(如主备全失败),不消耗额度
 * - interrupted:流被中断,content 为已生成的部分内容;
 *   interruptedReason 区分 'manual'(用户主动停止)与 'unexpected'(流未收到终态帧即关闭)
 */
export type SendOutcome =
  | { status: 'done'; done: SSEDone; meta: SSEMeta | null; content: string; citations: Citation[] }
  | { status: 'error'; error: SSEError; meta: SSEMeta | null }
  | {
      status: 'interrupted';
      interruptedReason: 'manual' | 'unexpected';
      meta: SSEMeta | null;
      content: string;
      citations: Citation[];
    };

export interface SendOptions {
  conversationId: string;
  content: string;
  guideContextId?: string | null;
}

/**
 * 对话流状态机:基于 api/sse.ts 封装 meta→citations→delta*→done|error 五类事件帧,
 * 管理流式阶段的增量文本、引用与阶段状态;支持用户主动中断(AbortController)。
 */
export function useSSEChat() {
  const [phase, setPhase] = useState<ChatPhase>('idle');
  const [streaming, setStreaming] = useState<StreamingAssistant | null>(null);
  /** V1.1 可选帧状态：不影响 content/citations/phase 既有机理（C-SSE-FRAMES@1） */
  const [toolCalls, setToolCalls] = useState<SSEToolCall[]>([]);
  const [pendingConfirmation, setPendingConfirmation] =
    useState<SSEConfirmationRequired | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  /** 卸载时中止在途流（后端会持久化已生成的部分内容） */
  useEffect(
    () => () => {
      abortRef.current?.abort();
    },
    [],
  );

  /** 中断当前流(后端会持久化已生成的部分内容)；待确认请求随中断失效 */
  const stop = useCallback(() => {
    abortRef.current?.abort();
    setToolCalls([]);
    setPendingConfirmation(null);
  }, []);

  /**
   * 定稿后清理流式过渡态,由页面在消费完 outcome 后调用。
   * 不清除尚未操作的 pendingConfirmation/toolCalls:确认卡片需在流结束后保持可操作,
   * 仅由 clearPendingConfirmation、确认/取消动作或新一轮 send() 清理(REQ-UI-CONFIRM-05)。
   */
  const reset = useCallback(() => {
    setPhase('idle');
    setStreaming(null);
  }, []);

  /**
   * 切换/新建会话时清空全部流式过渡态(含工具调用与待确认卡片)；
   * 与 reset() 区分：reset 仅收尾单轮,这里用于整体会话切换避免串态。
   */
  const clearTransient = useCallback(() => {
    abortRef.current?.abort();
    setPhase('idle');
    setStreaming(null);
    setToolCalls([]);
    setPendingConfirmation(null);
  }, []);

  /** 确认/取消完成后仅清确认态,保留 toolCalls 供结果追溯 */
  const clearPendingConfirmation = useCallback(() => {
    setPendingConfirmation(null);
  }, []);

  const send = useCallback(async (opts: SendOptions): Promise<SendOutcome> => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setPhase('streaming');
    setStreaming({ content: '', citations: [], meta: null });
    setToolCalls([]);
    setPendingConfirmation(null);

    let meta: SSEMeta | null = null;
    let content = '';
    const citations: Citation[] = [];
    let doneData: SSEDone | null = null;
    let errorData: SSEError | null = null;

    try {
      await streamSSE(
        `/api/v1/conversations/${opts.conversationId}/messages`,
        { content: opts.content, stream: true, guide_context_id: opts.guideContextId ?? null },
        {
          onMeta: (m) => {
            meta = m;
            setStreaming((s) => (s ? { ...s, meta: m } : s));
          },
          onCitations: (cs) => {
            citations.push(...cs);
            setStreaming((s) => (s ? { ...s, citations: [...citations] } : s));
          },
          onDelta: (delta) => {
            content += delta;
            setStreaming((s) => (s ? { ...s, content } : s));
          },
          onToolCall: (t) => {
            setToolCalls((prev) => {
              if (t.phase === 'end') {
                const startIdx = prev.findIndex(
                  (item) => item.tool_name === t.tool_name && item.phase === 'start',
                );
                if (startIdx >= 0) {
                  const next = [...prev];
                  next[startIdx] = { ...prev[startIdx], ...t, phase: 'end' };
                  return next;
                }
              }
              return [...prev, t];
            });
          },
          onConfirmationRequired: (c) => {
            setPendingConfirmation(c);
          },
          onDone: (d) => {
            doneData = d;
          },
          onError: (e) => {
            errorData = e;
          },
        },
        { signal: controller.signal },
      );
    } catch (err) {
      if (controller.signal.aborted) {
        return {
          status: 'interrupted',
          interruptedReason: 'manual',
          meta,
          content,
          citations: [...citations],
        };
      }
      // 终止帧(尤其是 error)已到达后连接层再抛异常:以已捕获终态为准,
      // 保证流后 error 帧按失败呈现(done 按成功呈现),不被误判成通用网络错误
      if (errorData) return { status: 'error', error: errorData, meta };
      if (doneData) return { status: 'done', done: doneData, meta, content, citations };
      // HTTP 层异常(429 配额/限流、403 越权等):清空过渡态后向上抛,由页面 toast 处理
      setPhase('idle');
      setStreaming(null);
      throw err;
    } finally {
      abortRef.current = null;
      setPhase('idle');
    }

    if (errorData) return { status: 'error', error: errorData, meta };
    if (doneData) return { status: 'done', done: doneData, meta, content, citations };
    // 流关闭但既无 done 也无 error 帧(如连接提前中断):按非预期中断处理
    return {
      status: 'interrupted',
      interruptedReason: 'unexpected',
      meta,
      content,
      citations: [...citations],
    };
  }, []);

  return {
    phase,
    streaming,
    toolCalls,
    pendingConfirmation,
    send,
    stop,
    reset,
    clearPendingConfirmation,
    clearTransient,
  };
}
