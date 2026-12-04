// 管理后台内容治理 API：通知管控 + FAQ / 办事指南管理。
// 端点契约：API_SPECIFICATION.md §5.1（通知写操作）与 §7.3（管理端列表）。
import { request } from '@/api/client';
import type { Faq, Notice, NoticeStatus, PageData, ServiceGuide } from '@/types';

// §7.3 中 admin/faqs、admin/guides、admin/notices 约定为"查询全部"而非分页；
// 后端 page_size 上限为 100（Query le=100），故按 page_size=100 循环翻页合并，兼容数组与分页两种 data 形态。
interface ListPage<T> {
  items: T[];
  total: number | null;
}

function toListPage<T>(data: unknown): ListPage<T> {
  if (Array.isArray(data)) return { items: data as T[], total: null };
  const page = data as Partial<PageData<T>> | null;
  return {
    items: Array.isArray(page?.items) ? (page.items as T[]) : [],
    total: typeof page?.total === 'number' ? page.total : null,
  };
}

async function listAll<T>(path: string): Promise<T[]> {
  const items: T[] = [];
  // 50 页 × 100 条上限，避免后端 total 异常时陷入长循环
  for (let page = 1; page <= 50; page += 1) {
    const { items: pageItems, total } = toListPage<T>(
      await request<unknown>(path, { params: { page, page_size: 100 } }),
    );
    items.push(...pageItems);
    if (pageItems.length === 0 || total === null || items.length >= total) break;
  }
  return items;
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