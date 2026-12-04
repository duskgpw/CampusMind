// 管理后台服务请求调度 API。
// 端点契约：API_SPECIFICATION.md §6（process）、§7.3（admin 列表/指派）、§7.1（候选处理人）。
import { request } from '@/api/client';
import type { PageData, ServiceRequest, User } from '@/types';

export interface AdminRequestListParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  status?: 'PENDING' | 'IN_PROGRESS' | 'COMPLETED' | 'REJECTED';
  keyword?: string;
  assignee_id?: string;
}

/** 分页查看全校所有服务请求（支持按状态、处理人、关键词筛选） */
export function listAdminServiceRequests(
  params: AdminRequestListParams = {},
): Promise<PageData<ServiceRequest>> {
  return request<PageData<ServiceRequest>>('/api/v1/admin/service-requests', { params });
}

/** 指派处理人（后端在状态为 PENDING 时自动推进为 IN_PROGRESS） */
export function assignServiceRequest(requestId: string, assigneeId: string): Promise<ServiceRequest> {
  return request<ServiceRequest>(`/api/v1/admin/service-requests/${requestId}/assign`, {
    method: 'PATCH',
    body: { assignee_id: assigneeId },
  });
}

export interface ProcessPayload {
  status: 'IN_PROGRESS' | 'COMPLETED' | 'REJECTED';
  /** 标记为 COMPLETED / REJECTED 时必填（§6） */
  resolution_note?: string;
}

export function processServiceRequest(
  requestId: string,
  payload: ProcessPayload,
): Promise<ServiceRequest> {
  return request<ServiceRequest>(`/api/v1/service-requests/${requestId}/process`, {
    method: 'PATCH',
    body: payload,
  });
}

// 指派候选 = 全部活跃 TEACHER 与 ADMIN（§7.1 支持 role + status 过滤；循环翻页拉全量）
async function listActiveUsersByRole(role: 'TEACHER' | 'ADMIN'): Promise<User[]> {
  const users: User[] = [];
  for (let page = 1; page <= 50; page += 1) {
    const data = await request<PageData<User>>('/api/v1/admin/users', {
      params: { role, status: 'ACTIVE', page, page_size: 100 },
    });
    const items = data?.items ?? [];
    users.push(...items);
    if (items.length === 0 || users.length >= (data?.total ?? 0)) break;
  }
  return users;
}

export async function listAssignableUsers(): Promise<User[]> {
  const [admins, teachers] = await Promise.all([
    listActiveUsersByRole('ADMIN'),
    listActiveUsersByRole('TEACHER'),
  ]);
  return [...admins, ...teachers];
}