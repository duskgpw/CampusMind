import { request } from '@/api/client';
import type { PageData } from '@/types';

// ---------------------------------------------------------------------------
// 类型（对齐 backend/app/modules/quotas/schemas.py 与 C-API-USAGE-STATS@1）
// ---------------------------------------------------------------------------

export interface UsageLogOut {
  id: string;
  user_id: string | null;
  conversation_id: string | null;
  usage_date: string;
  usage_type: string;
  provider: string;
  model_name: string;
  is_fallback: boolean;
  status: string;
  error_code: string | null;
  error_detail: string | null;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  estimated_cost: number;
  created_at: string;
}

/** 统计桶：totals 与 by_* 分组行共用同一口径（UsageStatsBucketOut） */
export interface UsageTotals {
  requests: number;
  success: number;
  failed: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_cents: number;
}

export interface UsageBreakdownRow extends UsageTotals {}

export interface UsageByModel extends UsageBreakdownRow {
  model_name: string;
}

export interface UsageByDay extends UsageBreakdownRow {
  /** Asia/Shanghai 自然日（YYYY-MM-DD）；缺失日不补零 */
  usage_date: string;
}

export interface UsageByUsageType extends UsageBreakdownRow {
  usage_type: string;
}

export interface UsageStatsRange {
  start: string;
  end: string;
  days: number;
}

export interface UsageStatsOut {
  range: UsageStatsRange;
  totals: UsageTotals;
  by_model: UsageByModel[];
  by_day: UsageByDay[];
  by_usage_type: UsageByUsageType[];
}

export interface ListUsageLogsParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  status?: string;
  usage_type?: string;
  model_name?: string;
  user_id?: string;
}

/** GET /admin/ai-usage/logs：本人租户 AI 调用流水分页（不含正文） */
export function listUsageLogs(params: ListUsageLogsParams = {}): Promise<PageData<UsageLogOut>> {
  return request<PageData<UsageLogOut>>('/api/v1/admin/ai-usage/logs', { params });
}

/** GET /admin/ai-usage/stats：days 1..90（越界 400），仅 ADMIN */
export function getUsageStats(days = 7): Promise<UsageStatsOut> {
  return request<UsageStatsOut>('/api/v1/admin/ai-usage/stats', { params: { days } });
}