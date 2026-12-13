import { request } from '@/api/client';
import type { PageData } from '@/types';

/** 技术处理状态(DATABASE_DESIGN.md §3.7) */
export type ProcessingStatus = 'PENDING' | 'PROCESSING' | 'READY' | 'FAILED';
/** 业务有效状态:ACTIVE(现行有效)/ INACTIVE(停用)/ EXPIRED(已过期废止) */
export type EffectiveStatus = 'ACTIVE' | 'INACTIVE' | 'EXPIRED';

export interface KnowledgeCategory {
  id: string;
  name: string;
  code: string;
  sort_order: number;
  description: string | null;
  created_at: string;
}

export interface KnowledgeCategoryPayload {
  name: string;
  code: string;
  sort_order: number;
  description?: string;
}

export interface KnowledgeDocument {
  id: string;
  category_id: string | null;
  title: string;
  file_name: string;
  file_ext: string;
  file_size_bytes: number;
  source_url: string | null;
  publisher: string | null;
  published_at: string | null;
  expires_at: string | null;
  processing_status: ProcessingStatus;
  effective_status: EffectiveStatus;
  chunk_count: number;
  error_message: string | null;
  indexed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeDocumentFilters {
  page?: number;
  page_size?: number;
  category_id?: string;
  processing_status?: ProcessingStatus;
  effective_status?: EffectiveStatus;
  keyword?: string;
}

/** 文档详情内嵌的切片预览项(支持核验解析质量) */
export interface KnowledgeChunkPreview {
  id: string;
  chunk_index: number;
  content: string;
  token_count: number;
  page_number: number | null;
}

export interface KnowledgeDocumentDetail extends KnowledgeDocument {
  chunk_previews?: KnowledgeChunkPreview[];
}

export interface KnowledgeDocumentMetaPayload {
  title?: string;
  category_id?: string | null;
  source_url?: string | null;
  publisher?: string | null;
  published_at?: string | null;
  effective_status?: EffectiveStatus;
  expires_at?: string | null;
}

export const ALLOWED_UPLOAD_EXT = ['pdf', 'docx', 'txt', 'md'] as const;
export const MAX_UPLOAD_MB = 20;

// ---------- 分类管理 ----------

export function listCategories(): Promise<KnowledgeCategory[]> {
  return request<KnowledgeCategory[]>('/api/v1/admin/knowledge/categories');
}

export function createCategory(payload: KnowledgeCategoryPayload): Promise<KnowledgeCategory> {
  return request<KnowledgeCategory>('/api/v1/admin/knowledge/categories', {
    method: 'POST',
    body: payload,
  });
}

export function updateCategory(
  id: string,
  payload: Partial<KnowledgeCategoryPayload>,
): Promise<KnowledgeCategory> {
  return request<KnowledgeCategory>(`/api/v1/admin/knowledge/categories/${id}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function deleteCategory(id: string): Promise<void> {
  return request<void>(`/api/v1/admin/knowledge/categories/${id}`, { method: 'DELETE' });
}

// ---------- 文档生命周期 ----------

export function listDocuments(
  filters: KnowledgeDocumentFilters = {},
): Promise<PageData<KnowledgeDocument>> {
  return request<PageData<KnowledgeDocument>>('/api/v1/admin/knowledge/documents', {
    params: filters as Record<string, unknown>,
  });
}

/** multipart 上传;字段契约见 API_SPECIFICATION.md §7.2,保存后异步触发解析向量化 */
export function uploadDocument(form: FormData): Promise<KnowledgeDocument> {
  return request<KnowledgeDocument>('/api/v1/admin/knowledge/documents', {
    method: 'POST',
    body: form,
  });
}

export function getDocument(id: string): Promise<KnowledgeDocumentDetail> {
  return request<KnowledgeDocumentDetail>(`/api/v1/admin/knowledge/documents/${id}`);
}

/** 更新元数据及业务有效状态;effective_status 变更无需重跑向量、立即生效 */
export function updateDocument(
  id: string,
  payload: KnowledgeDocumentMetaPayload,
): Promise<KnowledgeDocument> {
  return request<KnowledgeDocument>(`/api/v1/admin/knowledge/documents/${id}`, {
    method: 'PATCH',
    body: payload,
  });
}

/** 重新投递异步解析与向量化任务(失败重试/更换模型后重索引) */
export function reindexDocument(id: string): Promise<void> {
  return request<void>(`/api/v1/admin/knowledge/documents/${id}/reindex`, { method: 'POST' });
}

/** 批量重新索引当前租户所有有效文档 */
export function reindexAll(): Promise<void> {
  return request<void>('/api/v1/admin/knowledge/reindex-all', { method: 'POST' });
}

/** 彻底删除文档、级联清除全部向量切片及原文件 */
export function deleteDocument(id: string): Promise<void> {
  return request<void>(`/api/v1/admin/knowledge/documents/${id}`, { method: 'DELETE' });
}