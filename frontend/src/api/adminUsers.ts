import { request } from '@/api/client';
import type { PageData, UserRole } from '@/types';

// 管理端用户管理接口（API_SPECIFICATION.md §7.1）

export type UserStatus = 'ACTIVE' | 'DISABLED';

/** 管理列表条目：在 User 基础字段上额外返回 status 与最近登录时间 */
export interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  campus_id_no: string | null;
  department: string | null;
  role: UserRole;
  status: UserStatus;
  must_change_password: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface AdminUserListParams {
  [key: string]: unknown;
  page: number;
  page_size: number;
  role?: string;
  status?: string;
  keyword?: string;
}

/** 管理员受控新增：仅允许创建 STUDENT / TEACHER */
export interface CreateAdminUserPayload {
  email: string;
  password: string;
  display_name: string;
  role: 'STUDENT' | 'TEACHER';
  campus_id_no?: string;
  department?: string;
}

/** 重置密码响应（T5 ResetPasswordResponse 冻结字段） */
export interface ResetPasswordResult {
  temp_password: string;
}

export function fetchAdminUsers(params: AdminUserListParams): Promise<PageData<AdminUser>> {
  return request<PageData<AdminUser>>('/api/v1/admin/users', { params });
}

export function createAdminUser(payload: CreateAdminUserPayload): Promise<AdminUser> {
  return request<AdminUser>('/api/v1/admin/users', { method: 'POST', body: payload });
}

export function updateUserStatus(userId: string, status: UserStatus): Promise<AdminUser> {
  return request<AdminUser>(`/api/v1/admin/users/${userId}/status`, {
    method: 'PATCH',
    body: { status },
  });
}

export function updateUserRole(userId: string, role: UserRole): Promise<AdminUser> {
  return request<AdminUser>(`/api/v1/admin/users/${userId}/role`, {
    method: 'PATCH',
    body: { role },
  });
}

export function resetUserPassword(userId: string): Promise<ResetPasswordResult> {
  return request<ResetPasswordResult>(`/api/v1/admin/users/${userId}/reset-password`, {
    method: 'POST',
  });
}