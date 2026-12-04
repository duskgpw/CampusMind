// 管理后台内容治理 API：通知管控 + FAQ / 办事指南管理。
// 端点契约：API_SPECIFICATION.md §5.1（通知写操作）与 §7.3（管理端列表）。
import { request } from '@/api/client';
import type { Faq, Notice, NoticeStatus, PageData, ServiceGuide } from '@/types';

// §7.3 中 admin/faqs、admin/guides、admin/notices 约定为"查询全部"而非分页；
// 对数组与分页两种 data 形态做归一化，请求侧附带大 page_size 以尽量拉取全量。
function asList<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  const page = data as Partial<PageData<T>> | null;
  return Array.isArray(page?.items) ? (page.items as T[]) : [];
}

function listAll<T>(path: string): Promise<T[]> {
  return request<unknown>(path, { params: { page: 1, page_size: 1000 } }).then((data) =>
    asList<T>(data),
  );
}

// ---------- 通知（§7.3 全量列表 / §5.1 写操作） ----------

export interface NoticeWritePayload {
  title: string;
  content: string;
  category: string;
  expires_at?: string | null;
}

export interface NoticePatchPayload extends Partial<NoticeWritePayload> {
  is_pinned?: boolean;
  status?: NoticeStatus;
}

/** 全校所有通知（含已下架 OFFLINE） */
export function listAdminNotices(): Promise<Notice[]> {
  return listAll<Notice>('/api/v1/admin/notices');
}

export function createNotice(payload: NoticeWritePayload): Promise<Notice> {
  return request<Notice>('/api/v1/notices', { method: 'POST', body: payload });
}

export function updateNotice(id: string, payload: NoticePatchPayload): Promise<Notice> {
  return request<Notice>(`/api/v1/notices/${id}`, { method: 'PATCH', body: payload });
}

export function deleteNotice(id: string): Promise<null> {
  return request<null>(`/api/v1/notices/${id}`, { method: 'DELETE' });
}

// ---------- FAQ（§7.3） ----------

export interface FaqPayload {
  category: string;
  question: string;
  answer: string;
  sort_order?: number;
}

export function listAdminFaqs(): Promise<Faq[]> {
  return listAll<Faq>('/api/v1/admin/faqs');
}

export function createFaq(payload: FaqPayload): Promise<Faq> {
  return request<Faq>('/api/v1/admin/faqs', { method: 'POST', body: payload });
}

export function updateFaq(
  id: string,
  payload: Partial<FaqPayload> & { status?: NoticeStatus },
): Promise<Faq> {
  return request<Faq>(`/api/v1/admin/faqs/${id}`, { method: 'PATCH', body: payload });
}

export function deleteFaq(id: string): Promise<null> {
  return request<null>(`/api/v1/admin/faqs/${id}`, { method: 'DELETE' });
}

// ---------- 办事指南（§7.3） ----------

export interface GuidePayload {
  title: string;
  category: string;
  department: string;
  target_roles: string;
  summary?: string | null;
  process_content: string;
  external_link?: string | null;
  sort_order?: number;
}

export function listAdminGuides(): Promise<ServiceGuide[]> {
  return listAll<ServiceGuide>('/api/v1/admin/guides');
}

export function createGuide(payload: GuidePayload): Promise<ServiceGuide> {
  return request<ServiceGuide>('/api/v1/admin/guides', { method: 'POST', body: payload });
}

export function updateGuide(
  id: string,
  payload: Partial<GuidePayload> & { status?: NoticeStatus },
): Promise<ServiceGuide> {
  return request<ServiceGuide>(`/api/v1/admin/guides/${id}`, { method: 'PATCH', body: payload });
}

export function deleteGuide(id: string): Promise<null> {
  return request<null>(`/api/v1/admin/guides/${id}`, { method: 'DELETE' });
}