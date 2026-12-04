import { request } from '@/api/client';
import type { Notice, PageData } from '@/types';

export interface NoticeListParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  category?: string;
  keyword?: string;
}

/** 分页查询已发布（PUBLISHED 且未过期）的通知列表，置顶优先（API_SPECIFICATION.md §5.1） */
export function listNotices(params: NoticeListParams = {}): Promise<PageData<Notice>> {
  return request<PageData<Notice>>('/api/v1/notices', { params });
}

export interface NoticePublishPayload {
  title: string;
  content: string;
  category: string;
  /** ISO 日期时间；缺省表示长期有效 */
  expires_at?: string;
}

/** 发布校园通知（TEACHER / ADMIN，API_SPECIFICATION.md §5.1） */
export function publishNotice(payload: NoticePublishPayload): Promise<Notice> {
  return request<Notice>('/api/v1/notices', { method: 'POST', body: payload });
}