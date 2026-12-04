import { request } from '@/api/client';
import type { PageData } from '@/types';

export type AiModelType = 'CHAT' | 'EMBEDDING';
export type PriorityRole = 'PRIMARY' | 'BACKUP' | 'DISABLED';

/** GET /admin/ai-models 响应项:仅返回掩码 api_key_preview,绝不返回明文 Key */
export interface AiModelConfig {
  id: string;
  name: string;
  model_type: AiModelType;
  provider: string;
  base_url: string;
  model_name: string;
  api_key_preview: string;
  priority_role: PriorityRole;
  temperature: number;
  max_tokens: number;
  timeout_seconds: number;
  input_price_per_1k: number;
  output_price_per_1k: number;
  created_at: string;
  updated_at: string;
}

export interface AiModelPayload {
  name: string;
  model_type: AiModelType;
  provider: string;
  base_url: string;
  model_name: string;
  api_key: string;
  priority_role: PriorityRole;
  temperature: number;
  max_tokens: number;
  timeout_seconds: number;
  input_price_per_1k: number;
  output_price_per_1k: number;
}

/** 编辑载荷:api_key 留空(undefined)表示保持原加密 Key 不变 */
export type AiModelUpdatePayload = Partial<Omit<AiModelPayload, 'api_key'>> & {
  api_key?: string;
};

/** POST /admin/ai-models/{id}/test 响应:服务端最小连通性探测 */
export interface ModelTestResult {
  success: boolean;
  latency_ms: number;
  message?: string;
}

// ---------- 配额策略(DATABASE_DESIGN.md §3.14 quota_policies) ----------

export interface QuotaPolicy {
  id: string;
  role: string;
  daily_request_limit: number;
  rate_limit_per_minute: number;
  max_input_chars: number;
  updated_at: string;
}

export interface QuotaPolicyPayload {
  role: string;
  daily_request_limit: number;
  rate_limit_per_minute: number;
  max_input_chars: number;
}

// ---------- 调用流水(§3.15 ai_usage_logs,不含任何聊天正文) ----------

export interface AiUsageLog {
  id: string;
  usage_date: string;
  usage_type: string;
  provider: string;
  model_name: string;
  is_fallback: boolean;
  status: 'SUCCESS' | 'FAILED';
  error_code: string | null;
  error_detail: string | null;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  estimated_cost: number;
  created_at: string;
}

export interface AiUsageLogFilters {
  page?: number;
  page_size?: number;
}

// ---------- AI 模型配置 ----------

export function listAiModels(): Promise<AiModelConfig[]> {
  return request<AiModelConfig[]>('/api/v1/admin/ai-models');
}

export function createAiModel(payload: AiModelPayload): Promise<AiModelConfig> {
  return request<AiModelConfig>('/api/v1/admin/ai-models', { method: 'POST', body: payload });
}

export function updateAiModel(id: string, payload: AiModelUpdatePayload): Promise<AiModelConfig> {
  return request<AiModelConfig>(`/api/v1/admin/ai-models/${id}`, {
    method: 'PATCH',
    body: payload,
  });
}

/** 仅允许删除处于 DISABLED 状态的配置(后端校验) */
export function deleteAiModel(id: string): Promise<void> {
  return request<void>(`/api/v1/admin/ai-models/${id}`, { method: 'DELETE' });
}

export function testAiModel(id: string): Promise<ModelTestResult> {
  return request<ModelTestResult>(`/api/v1/admin/ai-models/${id}/test`, { method: 'POST' });
}

// ---------- 配额策略 ----------

export function getQuotaPolicies(): Promise<QuotaPolicy[]> {
  return request<QuotaPolicy[]>('/api/v1/admin/quota-policies');
}

/** 批量更新角色每日额度与限流阈值,后端立即刷新 Redis 缓存生效 */
export function updateQuotaPolicies(policies: QuotaPolicyPayload[]): Promise<void> {
  // 后端 QuotaPolicyBatchUpdate 契约形状：{ policies: [...] }（quotas/schemas.py）
  return request<void>('/api/v1/admin/quota-policies', { method: 'PUT', body: { policies } });
}

// ---------- 调用流水 ----------

export function listUsageLogs(
  filters: AiUsageLogFilters = {},
): Promise<PageData<AiUsageLog>> {
  return request<PageData<AiUsageLog>>('/api/v1/admin/ai-usage/logs', {
    params: filters as Record<string, unknown>,
  });
}