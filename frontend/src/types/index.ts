// 全局共享类型（C-FRONT-BASE@1 精确导出 + 前端页面所需的辅助类型）。
// 字段名与 API_SPECIFICATION.md / DATABASE_DESIGN.md 冻结基线对齐。

export type UserRole = 'STUDENT' | 'TEACHER' | 'ADMIN';

export type IntentType =
  | 'CAMPUS_RAG'
  | 'SERVICE_GUIDE'
  | 'HYBRID'
  | 'GENERAL'
  | 'OUT_OF_SCOPE_PRIVATE'
  | 'ACADEMIC'
  | 'CAMPUS_LIFE'
  | 'GENERAL_CAMPUS';

export type NoticeStatus = 'PUBLISHED' | 'OFFLINE';

export type RequestStatus = 'PENDING' | 'IN_PROGRESS' | 'COMPLETED' | 'REJECTED';

/** GET /users/me 内嵌的当日额度摘要（不限额度时 limit/remaining 为 null） */
export interface MeQuota {
  limit: number | null;
  used: number;
  remaining: number | null;
  is_unlimited: boolean;
}

export interface User {
  id: string;
  email: string;
  display_name: string;
  campus_id_no: string | null;
  department: string | null;
  role: UserRole;
  must_change_password: boolean;
  quota?: MeQuota;
}

/** 统一响应包络（API_SPECIFICATION.md §1.2） */
export interface Envelope<T> {
  code: string;
  message: string;
  data: T;
  request_id: string;
}

/** 分页数据（API_SPECIFICATION.md §1.2） */
export interface PageData<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** AI 回答引用来源（API_SPECIFICATION.md §4.2 citations 帧） */
export interface Citation {
  index?: number;
  document_id: string;
  title: string;
  publisher: string | null;
  published_at: string | null;
  source_url: string | null;
  snippet: string | null;
  /** 引用域：PUBLIC=公共知识库，PERSONAL=我的知识库（C-UI-CITATION-SCOPE@1） */
  scope?: "PUBLIC" | "PERSONAL";
}

/** GET /quotas/me 响应（C-QUOTA-SVC@1 quota_summary） */
export interface QuotaSummary {
  role: string;
  daily_limit: number | null;
  used_today: number;
  remaining_today: number | null;
  is_unlimited: boolean;
  reset_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  message_count: number;
  last_message_at: string;
  created_at: string;
  updated_at: string;
  /** GET /conversations/{id} 详情时返回按时间正序的消息列表 */
  messages?: Message[];
}

export interface Message {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant';
  content: string;
  intent_type?: IntentType | null;
  citations: Citation[];
  model_name?: string | null;
  is_fallback?: boolean;
  created_at: string;
}

export interface Notice {
  id: string;
  title: string;
  content: string;
  category: string;
  status: NoticeStatus;
  is_pinned: boolean;
  expires_at: string | null;
  author_name?: string | null;
  published_at: string;
  created_at: string;
  updated_at: string;
}

export interface Faq {
  id: string;
  category: string;
  question: string;
  answer: string;
  sort_order: number;
  status: NoticeStatus;
  created_at: string;
  updated_at: string;
}

export interface ServiceGuide {
  id: string;
  title: string;
  category: string;
  department: string;
  target_roles: string;
  summary: string | null;
  process_content: string;
  external_link: string | null;
  sort_order: number;
  status: NoticeStatus;
  created_at: string;
  updated_at: string;
}

export interface ServiceRequest {
  id: string;
  request_no: string;
  category: string;
  title: string;
  description: string;
  contact_info: string | null;
  status: RequestStatus;
  requester_name?: string | null;
  assignee_name?: string | null;
  resolution_note: string | null;
  assigned_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

/** GET /api/v1/public/tenant 响应（API_SPECIFICATION.md §2.1） */
export interface TenantConfig {
  name: string;
  welcome_title: string;
  welcome_message: string | null;
  suggested_questions: string[];
  ticket_disclaimer: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface RegisterPayload {
  email: string;
  password: string;
  display_name: string;
  campus_id_no?: string;
  department?: string;
}

/** POST /auth/login、/auth/register 响应 data */
export interface AuthData {
  access_token: string;
  token_type: string;
  user: User;
}