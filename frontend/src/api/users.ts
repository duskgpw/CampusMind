import { request } from '@/api/client';
import type { User } from '@/types';

// 个人资料接口（API_SPECIFICATION.md §3.2）。GET /users/me 由 useAuthStore.fetchMe 承载。

export interface UpdateMePayload {
  display_name: string;
  /** null 表示清空该字段 */
  campus_id_no?: string | null;
  department?: string | null;
}

export interface ChangePasswordPayload {
  old_password: string;
  new_password: string;
}

export function updateMe(payload: UpdateMePayload): Promise<User> {
  return request<User>('/api/v1/users/me', { method: 'PATCH', body: payload });
}

export function changePassword(payload: ChangePasswordPayload): Promise<void> {
  return request<void>('/api/v1/users/me/password', { method: 'POST', body: payload });
}