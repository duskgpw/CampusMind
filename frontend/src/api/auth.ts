import { request } from '@/api/client';
import type { AuthData, LoginPayload, RegisterPayload } from '@/types';

// 认证接口类型化封装（API_SPECIFICATION.md §3.1）。
// 页面常规入口为 useAuthStore.login/register/logout（内部含状态同步），此处提供纯 API 层函数。
export function authLogin(payload: LoginPayload): Promise<AuthData> {
  return request<AuthData>('/api/v1/auth/login', { method: 'POST', body: payload });
}

export function authRegister(payload: RegisterPayload): Promise<AuthData> {
  return request<AuthData>('/api/v1/auth/register', { method: 'POST', body: payload });
}

export function authLogout(): Promise<void> {
  return request<void>('/api/v1/auth/logout', { method: 'POST' });
}