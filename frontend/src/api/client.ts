import type { Envelope } from '@/types';

const RAW_BASE_URL = ((import.meta as unknown as { env?: Record<string, string | undefined> }).env
  ?.VITE_API_BASE_URL ?? '') as string;
const BASE_URL = RAW_BASE_URL.replace(/\/+$/, '');

/** SSE 等模块复用的对外导出名（= BASE_URL，语义一致） */
export const API_BASE_URL = BASE_URL;

export const TOKEN_KEY = 'cm_token';

export class ApiError extends Error {
  code: string;
  status: number;
  requestId?: string;

  constructor(message: string, code: string, status: number, requestId?: string) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.requestId = requestId;
  }
}

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function clearToken(): void {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* ignore */
  }
}

// 401 时清理登录态；登录/注册页自身不跳转（避免打断错误提示 toast）
export function handleUnauthorized(): void {
  clearToken();
  const path = window.location.pathname;
  if (!path.startsWith('/login') && !path.startsWith('/register')) {
    window.location.assign('/login');
  }
}

export function buildUrl(path: string, params?: Record<string, unknown>): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  // 防重保护：若 VITE_API_BASE_URL 被误配为 '/api' 而 path 已带 '/api/' 前缀，避免拼出 '/api/api/v1/...'
  const effectiveBase =
    BASE_URL.endsWith('/api') && normalizedPath.startsWith('/api/')
      ? BASE_URL.slice(0, -4)
      : BASE_URL;
  let url = `${effectiveBase}${normalizedPath}`;
  if (params) {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== '') {
        search.append(key, String(value));
      }
    }
    const qs = search.toString();
    if (qs) url += (url.includes('?') ? '&' : '?') + qs;
  }
  return url;
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  params?: Record<string, unknown>;
}

/**
 * 统一 API 客户端：自动注入 Bearer、解包 Envelope 取 data、401 清 token 跳 /login、非 2xx 抛 ApiError。
 * path 传完整接口路径（如 '/api/v1/public/tenant'）；body 为 FormData 时不序列化、不设 Content-Type。
 */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, params } = options;

  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let payload: BodyInit | undefined;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }

  let res: Response;
  try {
    res = await fetch(buildUrl(path, params), { method, headers, body: payload });
  } catch {
    throw new ApiError('网络连接失败，请检查网络后重试', 'NETWORK_ERROR', 0);
  }

  let envelope: Envelope<unknown> | null = null;
  try {
    envelope = (await res.json()) as Envelope<unknown>;
  } catch {
    /* 非 JSON 响应体按空包络处理 */
  }

  if (!res.ok) {
    if (res.status === 401) handleUnauthorized();
    throw new ApiError(
      envelope?.message ?? `请求失败（HTTP ${res.status}）`,
      envelope?.code ?? `HTTP_${res.status}`,
      res.status,
      envelope?.request_id,
    );
  }

  return (envelope?.data ?? null) as T;
}

/** 从任意抛出的错误中提取用户可读文案（供页面 toast 使用） */
export function getErrorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return '操作失败，请稍后重试';
}