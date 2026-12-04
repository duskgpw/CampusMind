import { request } from '@/api/client';
import type { Conversation, Message, PageData, QuotaSummary } from '@/types';

export interface SendMessagePayload {
  content: string;
  stream: boolean;
  /** 办事指南上下文 ID(从指南详情页"向 AI 追问"跳转时传入) */
  guide_context_id?: string | null;
}

/** stream=false 响应 data(C-CHAT-SSE@1 补充决策 3) */
export interface NonStreamMessageResult {
  user_message: Message;
  assistant_message: Message;
  remaining_quota: number | null;
}

/** 分页获取本人会话列表(按 last_message_at DESC) */
export function listConversations(page = 1, pageSize = 50): Promise<PageData<Conversation>> {
  return request<PageData<Conversation>>('/api/v1/conversations', {
    params: { page, page_size: pageSize },
  });
}

export function createConversation(title?: string): Promise<Conversation> {
  return request<Conversation>('/api/v1/conversations', {
    method: 'POST',
    body: title ? { title } : {},
  });
}

/** 返回会话详情,含按时间正序的全部 messages(含助手回复 citations) */
export function getConversation(id: string): Promise<Conversation> {
  return request<Conversation>(`/api/v1/conversations/${id}`);
}

export function renameConversation(id: string, title: string): Promise<Conversation> {
  return request<Conversation>(`/api/v1/conversations/${id}`, {
    method: 'PATCH',
    body: { title },
  });
}

export function deleteConversation(id: string): Promise<void> {
  return request<void>(`/api/v1/conversations/${id}`, { method: 'DELETE' });
}

/** 查询本人今日 AI 额度详情(GET /quotas/me) */
export function getMyQuota(): Promise<QuotaSummary> {
  return request<QuotaSummary>('/api/v1/quotas/me');
}

/** stream=false 非流式发送(降级/自动化集成场景) */
export function sendMessageNonStream(
  conversationId: string,
  payload: SendMessagePayload,
): Promise<NonStreamMessageResult> {
  return request<NonStreamMessageResult>(`/api/v1/conversations/${conversationId}/messages`, {
    method: 'POST',
    body: payload,
  });
}