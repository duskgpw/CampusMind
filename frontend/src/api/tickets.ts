import { request } from '@/api/client';
import type { PageData, RequestStatus, ServiceRequest } from '@/types';

export interface TicketSubmitPayload {
  category: string;
  title: string;
  description: string;
  /** 选填联系方式；后端自动生成唯一 request_no，初始状态 PENDING */
  contact_info?: string;
}

/** 提交服务请求（API_SPECIFICATION.md §6） */
export function submitRequest(payload: TicketSubmitPayload): Promise<ServiceRequest> {
  return request<ServiceRequest>('/api/v1/service-requests', { method: 'POST', body: payload });
}

export interface TicketListParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  status?: RequestStatus;
}

/** 分页查询本人提交的服务请求列表（API_SPECIFICATION.md §6） */
export function listMyRequests(params: TicketListParams = {}): Promise<PageData<ServiceRequest>> {
  return request<PageData<ServiceRequest>>('/api/v1/service-requests/my', { params });
}

/** 分页查询指派给本人处理的请求列表（仅 TEACHER / ADMIN，API_SPECIFICATION.md §6） */
export function listAssignedRequests(params: TicketListParams = {}): Promise<PageData<ServiceRequest>> {
  return request<PageData<ServiceRequest>>('/api/v1/service-requests/assigned', { params });
}

export type TicketProcessStatus = Extract<RequestStatus, 'IN_PROGRESS' | 'COMPLETED' | 'REJECTED'>;

export interface TicketProcessPayload {
  status: TicketProcessStatus;
  /** 标记为 COMPLETED / REJECTED 时必填（后端校验） */
  resolution_note: string;
}

/** 被指派人更新请求状态与处理反馈（API_SPECIFICATION.md §6） */
export function processRequest(requestId: string, payload: TicketProcessPayload): Promise<ServiceRequest> {
  return request<ServiceRequest>(`/api/v1/service-requests/${requestId}/process`, {
    method: 'PATCH',
    body: payload,
  });
}