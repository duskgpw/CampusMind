import { create } from 'zustand';
import { request } from '@/api/client';
import type { AuthData, RegisterPayload, User } from '@/types';

export const TOKEN_KEY = 'cm_token';

interface AuthState {
  token: string | null;
  user: User | null;
  login: (email: string, password: string) => Promise<User>;
  register: (payload: RegisterPayload) => Promise<User>;
  logout: () => Promise<void>;
  fetchMe: () => Promise<User>;
}

function readStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function persistToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* localStorage 不可用时忽略 */
  }
}

export const useAuthStore = create<AuthState>()((set) => ({
  token: readStoredToken(),
  user: null,

  login: async (email, password) => {
    const data = await request<AuthData>('/api/v1/auth/login', {
      method: 'POST',
      body: { email, password },
    });
    persistToken(data.access_token);
    set({ token: data.access_token, user: data.user });
    return data.user;
  },

  register: async (payload) => {
    const data = await request<AuthData>('/api/v1/auth/register', {
      method: 'POST',
      body: payload,
    });
    persistToken(data.access_token);
    set({ token: data.access_token, user: data.user });
    return data.user;
  },

  // 后端登出失败（如 token 已失效）不影响本地登出；401 时 client 侧已清理并跳转
  logout: async () => {
    try {
      await request<void>('/api/v1/auth/logout', { method: 'POST' });
    } catch {
      /* ignore */
    }
    persistToken(null);
    set({ token: null, user: null });
  },

  fetchMe: async () => {
    const user = await request<User>('/api/v1/users/me');
    set({ user });
    return user;
  },
}));