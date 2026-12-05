import { request } from '@/api/client';
import type { PageData } from '@/types';

// 契约：docs/API/01_API接口规范.md §8 Agent 管理增补（冻结）

/** §8.1 AgentOut */
export interface AgentOut {
  id: string;
  agent_key: string;
  display_name: string;
  duty_prompt: string;
  supported_intents: string[];
  tool_whitelist: string[];
  model_type: string;
  enabled: boolean;
  sort_order: number;
  created_at: string;
  updated_at: string;
  is_builtin: boolean;
}

/** §8.1 AgentRunLogOut */
export interface AgentRunLogOut {
  id: string;
  task_id: string;
  conversation_id: string | null;
  user_id: string | null;
  route_decision: string;
  agents_involved: string[];
  execution_mode: string;
  duration_ms: number;
  status: string;
  result_summary: string | null;
  error_code: string | null;
  created_at: string;
}

/** POST /admin/agents 请求体 */
export interface AgentCreatePayload {
  agent_key: string;
  display_name: string;
  duty_prompt: string;
  supported_intents: string[];
  tool_whitelist: string[];
  model_type?: string;
  sort_order?: number;
}

/** PATCH /admin/agents/{id}：同 POST 可选字段（agent_key 不可改） */
export type AgentUpdatePayload = Partial<Omit<AgentCreatePayload, 'agent_key'>>;

/** POST /admin/agents/{id}/test 响应 */
export interface AgentTestResult {
  success: boolean;
  latency_ms: number;
  message: string;
}

export interface AgentListFilters {
  enabled?: boolean;
}

export interface AgentLogFilters {
  page?: number;
  page_size?: number;
  status?: string;
}

export interface AgentRunFilters extends AgentLogFilters {
  agent_key?: string;
  from?: string;
  to?: string;
}

/** GET /admin/agents（按 sort_order 升序） */
export function listAgents(filters: AgentListFilters = {}): Promise<AgentOut[]> {
  return request<AgentOut[]>('/api/v1/admin/agents', {
    params: filters as Record<string, unknown>,
  });
}

export function createAgent(payload: AgentCreatePayload): Promise<AgentOut> {
  return request<AgentOut>('/api/v1/admin/agents', { method: 'POST', body: payload });
}

export function updateAgent(id: string, payload: AgentUpdatePayload): Promise<AgentOut> {
  return request<AgentOut>(`/api/v1/admin/agents/${id}`, { method: 'PATCH', body: payload });
}

export function deleteAgent(id: string): Promise<void> {
  return request<void>(`/api/v1/admin/agents/${id}`, { method: 'DELETE' });
}

export function toggleAgent(id: string, enabled: boolean): Promise<AgentOut> {
  return request<AgentOut>(`/api/v1/admin/agents/${id}/toggle`, {
    method: 'POST',
    body: { enabled },
  });
}

export function testAgent(id: string): Promise<AgentTestResult> {
  return request<AgentTestResult>(`/api/v1/admin/agents/${id}/test`, { method: 'POST' });
}

/** GET /admin/agents/{id}/logs（created_at DESC） */
export function listAgentLogs(
  id: string,
  filters: AgentLogFilters = {},
): Promise<PageData<AgentRunLogOut>> {
  return request<PageData<AgentRunLogOut>>(`/api/v1/admin/agents/${id}/logs`, {
    params: filters as Record<string, unknown>,
  });
}

/** GET /admin/agent-runs（全局执行日志，只读） */
export function listAgentRuns(filters: AgentRunFilters = {}): Promise<PageData<AgentRunLogOut>> {
  return request<PageData<AgentRunLogOut>>('/api/v1/admin/agent-runs', {
    params: filters as Record<string, unknown>,
  });
}