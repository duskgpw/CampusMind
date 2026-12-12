import { request } from '@/api/client';
import type { ProfileOut } from '@/api/personal';

/** 管理端可写关键档案字段（白名单由 profile_service 判定；不存在班级 → 422） */
export interface AdminProfilePatchPayload {
  [key: string]: unknown;
  full_name?: string;
  student_or_staff_no?: string | null;
  college?: string | null;
  major?: string | null;
  grade?: string | null;
  class_id?: string | null;
  dorm_building?: string | null;
  dorm_room?: string | null;
  title?: string | null;
  office_location?: string | null;
  has_disciplinary_penalty?: boolean;
}

export interface ReconcileResult {
  reaped: number;
  threshold_seconds: number;
}

/** PATCH /admin/personal-profiles/{user_id}：404 = 用户/档案不存在且不隐式建档 */
export function adminPatchProfile(
  userId: string,
  payload: AdminProfilePatchPayload,
): Promise<ProfileOut> {
  return request<ProfileOut>(`/api/v1/admin/personal-profiles/${userId}`, {
    method: 'PATCH',
    body: payload,
  });
}

/** POST /admin/personal-tasks/reconcile：超时 running → failed，重复调用 reaped=0 即幂等 */
export function reconcileTasks(thresholdSeconds?: number): Promise<ReconcileResult> {
  return request<ReconcileResult>('/api/v1/admin/personal-tasks/reconcile', {
    method: 'POST',
    body: thresholdSeconds === undefined ? {} : { threshold_seconds: thresholdSeconds },
  });
}

/** 演示环境重置结果：counts 为各演示表重建行数，reset_at 为 Asia/Shanghai ISO 时间 */
export interface DemoResetResult {
  counts: Record<string, number>;
  reset_at: string;
}

/** POST /admin/demo-env/reset：ADMIN 清空并重建演示数据（force 恒 true）；重复调用 counts 不翻倍 */
export function resetDemoEnv(): Promise<DemoResetResult> {
  return request<DemoResetResult>('/api/v1/admin/demo-env/reset', {
    method: 'POST',
    body: { force: true },
  });
}

export type { ProfileOut } from '@/api/personal';