import { request } from '@/api/client';
import type { Faq, PageData, ServiceGuide } from '@/types';

export interface GuideListParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  category?: string;
  keyword?: string;
}

/** 分页查询已发布的办事指南列表（API_SPECIFICATION.md §5.2） */
export function listGuides(params: GuideListParams = {}): Promise<PageData<ServiceGuide>> {
  return request<PageData<ServiceGuide>>('/api/v1/guides', { params });
}

export interface FaqListParams {
  [key: string]: unknown;
  category?: string;
  keyword?: string;
}

/** 查询已发布的常见问题列表（无分页，API_SPECIFICATION.md §5.2） */
export function listFaqs(params: FaqListParams = {}): Promise<Faq[]> {
  return request<Faq[]>('/api/v1/faqs', { params });
}