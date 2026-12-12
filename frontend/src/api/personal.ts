import { request } from '@/api/client';
import type { PageData } from '@/types';

// ---------------------------------------------------------------------------
// 类型（对齐 backend/app/modules/personal 下 schemas.py / task_service.py /
// schedule_service.py / notification_schemas.py / knowledge_router.py）
// ---------------------------------------------------------------------------

export type TaskStatus =
  | 'pending'
  | 'awaiting_confirmation'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type TaskPriority = 'LOW' | 'MEDIUM' | 'HIGH';
export type TaskSourceType = 'MANUAL' | 'AGENT' | 'BUSINESS';

export interface ConfirmationOut {
  nonce: string;
  action_type: string;
}

export interface TaskOut {
  id: string;
  source_type: string;
  task_category: string;
  title: string;
  description: string | null;
  status: string;
  priority: string;
  planned_start_at: string | null;
  planned_end_at: string | null;
  due_at: string | null;
  executed_at: string | null;
  pending_action_type: string | null;
  pending_action_payload: Record<string, unknown> | null;
  conversation_id: string | null;
  result_payload: Record<string, unknown> | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskCreateOut extends TaskOut {
  confirmation: ConfirmationOut | null;
  duplicate: boolean;
}

export interface TrajectoryStep {
  id: string;
  step_index: number;
  agent_key: string;
  tool_name: string | null;
  action_type: string;
  status: string;
  input_summary: Record<string, unknown>;
  output_summary: Record<string, unknown>;
  verification_passed: boolean | null;
  error_code: string | null;
  duration_ms: number;
  created_at: string;
}

export interface TaskDetailOut extends TaskOut {
  trajectory: TrajectoryStep[];
  trajectory_truncated: boolean;
  total_steps: number;
  confirmation: ConfirmationOut | null;
}

export interface ExecutionRecordOut extends TrajectoryStep {
  task_id: string | null;
}

export interface TaskResultOut {
  task_id: string;
  status: string;
  result_payload: Record<string, unknown> | null;
  duplicate: boolean;
  message: string | null;
  verification: Record<string, unknown> | null;
  needs_reconciliation: boolean | null;
}

/** 确认类请求体：只允许 task_id + confirmation_nonce + overrides（C-UI-API@1） */
export interface ConfirmPayload {
  task_id: string;
  confirmation_nonce: string;
  overrides?: Record<string, unknown>;
}

/** 确认类方法共用：缺省 overrides 时不发送该键，避免后端把显式 null 当业务参数 */
export function buildConfirmPayload(
  taskId: string,
  confirmationNonce: string,
  overrides?: Record<string, unknown>,
): ConfirmPayload {
  const payload: ConfirmPayload = {
    task_id: taskId,
    confirmation_nonce: confirmationNonce,
  };
  if (overrides !== undefined) payload.overrides = overrides;
  return payload;
}

export interface TaskCreatePayload {
  mode?: 'manual' | 'draft';
  title: string;
  description?: string | null;
  source_type?: TaskSourceType;
  task_category?: string;
  pending_action_type?: string;
  pending_action_payload?: Record<string, unknown>;
  priority?: TaskPriority;
  planned_start_at?: string | null;
  planned_end_at?: string | null;
  due_at?: string | null;
  conversation_id?: string | null;
}

export interface TaskUpdatePayload {
  title?: string;
  description?: string | null;
  priority?: TaskPriority;
  planned_start_at?: string | null;
  planned_end_at?: string | null;
  due_at?: string | null;
  status?: 'completed';
}

export type VerificationPassedFilter = 'true' | 'false' | 'null';

export interface ListTasksParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  status?: TaskStatus;
  task_category?: string;
}

export interface ListExecutionRecordsParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  task_id?: string;
  status?: string;
  tool_name?: string;
  verification_passed?: VerificationPassedFilter;
}

export type ScheduleType = 'STUDY' | 'TEACHING' | 'MEETING' | 'REMINDER' | 'OTHER';
export type ScheduleStatus = 'active' | 'completed' | 'cancelled';

export interface ScheduleConflictOut {
  kind: 'schedule' | 'course';
  ref_id: string;
  title: string;
  start_at: string;
  end_at: string;
  detail: string | null;
}

export interface ScheduleOut {
  id: string;
  task_id: string | null;
  schedule_type: string;
  title: string;
  location: string | null;
  start_at: string;
  end_at: string;
  status: string;
  notes: string | null;
  created_at: string;
  updated_at: string;
  conflicts: ScheduleConflictOut[];
}

export interface CourseBlockOut {
  course_id: string;
  course_code: string;
  course_name: string;
  semester: string;
  weekday: number;
  start_time: string;
  end_time: string;
  location: string | null;
  teacher_id: string | null;
  class_id: string | null;
}

export interface ScheduleCalendarOut {
  schedules: ScheduleOut[];
  courses: CourseBlockOut[];
  start_at: string;
  end_at: string;
}

export interface ListSchedulesParams {
  [key: string]: unknown;
  start_at?: string;
  end_at?: string;
  include_courses?: boolean;
}

export interface ScheduleCreatePayload {
  schedule_type: ScheduleType;
  title: string;
  start_at: string;
  end_at: string;
  location?: string | null;
  notes?: string | null;
  task_id?: string | null;
  /** false 时冲突直接 409；true 表示容忍冲突并回传 conflicts */
  allow_conflict?: boolean;
}

export interface ScheduleUpdatePayload {
  schedule_type?: ScheduleType;
  title?: string;
  start_at?: string;
  end_at?: string;
  location?: string | null;
  notes?: string | null;
  status?: ScheduleStatus;
  allow_conflict?: boolean;
}

export interface ProfileOut {
  id: string;
  user_id: string;
  tenant_id: string;
  profile_type: string;
  full_name: string;
  student_or_staff_no: string | null;
  college: string | null;
  major: string | null;
  grade: string | null;
  class_name: string | null;
  class_id: string | null;
  dorm_building: string | null;
  dorm_room: string | null;
  title: string | null;
  office_location: string | null;
  teaching_courses: unknown[];
  has_disciplinary_penalty: boolean;
  phone_mock: string | null;
  bio: string | null;
  is_mock_data: boolean;
  email: string;
  display_name: string;
  role: string;
  status: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

/** 本人档案可写白名单：仅 phone_mock / bio（G-10） */
export interface ProfileSelfUpdatePayload {
  phone_mock?: string | null;
  bio?: string | null;
}

export interface PreferenceOut {
  id: string;
  user_id: string;
  pref_category: string;
  pref_key: string;
  pref_value: unknown;
  description: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface PreferenceUpsertPayload {
  pref_category: string;
  pref_key: string;
  pref_value: unknown;
  description?: string | null;
  is_active?: boolean;
}

export type MemoryType = 'FACT' | 'PREFERENCE' | 'TASK_SUMMARY' | 'INFERENCE';

export interface MemoryOut {
  id: string;
  user_id: string;
  memory_type: string;
  memory_source: string;
  content: string;
  is_confirmed: boolean;
  source_conversation_id: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface MemoryCreatePayload {
  memory_type: MemoryType;
  content: string;
  expires_at?: string | null;
}

export interface ListMemoriesParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
  memory_type?: MemoryType;
  is_confirmed?: boolean;
}

export interface NotificationOut {
  id: string;
  notice_type: string;
  title: string;
  content: string;
  sender_id: string;
  sender_name: string | null;
  published_at: string | null;
  created_at: string;
  read_at: string | null;
}

export interface NotificationReadAllResult {
  updated_count: number;
}

export interface ListNotificationsParams {
  [key: string]: unknown;
  unread_only?: boolean;
  page?: number;
  page_size?: number;
}

export interface DocumentOut {
  id: string;
  document_name: string;
  file_name: string;
  file_ext: string;
  file_size_bytes: number;
  knowledge_scope: string;
  permission: string;
  processing_status: string;
  chunk_count: number;
  error_message: string | null;
  indexed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ChunkPreviewOut {
  id: string;
  chunk_index: number;
  page_number: number | null;
  content: string;
}

export interface DocumentDetailOut extends DocumentOut {
  chunk_previews: ChunkPreviewOut[];
}

export interface ListDocumentsParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
}

// ---------------------------------------------------------------------------
// 任务
// ---------------------------------------------------------------------------

export function listTasks(params: ListTasksParams = {}): Promise<PageData<TaskOut>> {
  return request<PageData<TaskOut>>('/api/v1/personal/tasks', { params });
}

export function getTask(taskId: string, trajectoryLimit?: number): Promise<TaskDetailOut> {
  return request<TaskDetailOut>(`/api/v1/personal/tasks/${taskId}`, {
    params: { trajectory_limit: trajectoryLimit },
  });
}

export function createTask(payload: TaskCreatePayload): Promise<TaskCreateOut> {
  return request<TaskCreateOut>('/api/v1/personal/tasks', {
    method: 'POST',
    body: payload,
  });
}

/** 确认草案：只发送 {task_id, confirmation_nonce, overrides?}，业务写入由后端执行器完成 */
export function confirmTask(
  taskId: string,
  confirmationNonce: string,
  overrides?: Record<string, unknown>,
): Promise<TaskResultOut> {
  return request<TaskResultOut>(`/api/v1/personal/tasks/${taskId}/confirm`, {
    method: 'POST',
    body: buildConfirmPayload(taskId, confirmationNonce, overrides),
  });
}

export function cancelTask(taskId: string): Promise<TaskOut> {
  return request<TaskOut>(`/api/v1/personal/tasks/${taskId}/cancel`, { method: 'POST' });
}

export function listExecutionRecords(
  params: ListExecutionRecordsParams = {},
): Promise<PageData<ExecutionRecordOut>> {
  return request<PageData<ExecutionRecordOut>>('/api/v1/personal/execution-records', { params });
}

// ---------------------------------------------------------------------------
// 日程
// ---------------------------------------------------------------------------

export function listSchedules(params: ListSchedulesParams = {}): Promise<ScheduleCalendarOut> {
  return request<ScheduleCalendarOut>('/api/v1/personal/schedules', { params });
}

export function createSchedule(payload: ScheduleCreatePayload): Promise<ScheduleOut> {
  return request<ScheduleOut>('/api/v1/personal/schedules', {
    method: 'POST',
    body: payload,
  });
}

export function updateSchedule(
  scheduleId: string,
  payload: ScheduleUpdatePayload,
): Promise<ScheduleOut> {
  return request<ScheduleOut>(`/api/v1/personal/schedules/${scheduleId}`, {
    method: 'PATCH',
    body: payload,
  });
}

/** 删除即取消日程（软取消），响应为取消后的日程 */
export function deleteSchedule(scheduleId: string): Promise<ScheduleOut> {
  return request<ScheduleOut>(`/api/v1/personal/schedules/${scheduleId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// 档案 / 偏好 / 记忆
// ---------------------------------------------------------------------------

export function getProfile(): Promise<ProfileOut> {
  return request<ProfileOut>('/api/v1/personal/profile');
}

export function updateProfile(payload: ProfileSelfUpdatePayload): Promise<ProfileOut> {
  return request<ProfileOut>('/api/v1/personal/profile', {
    method: 'PATCH',
    body: payload,
  });
}

export function listPreferences(prefCategory?: string): Promise<PreferenceOut[]> {
  return request<PreferenceOut[]>('/api/v1/personal/preferences', {
    params: { pref_category: prefCategory },
  });
}

export function upsertPreference(payload: PreferenceUpsertPayload): Promise<PreferenceOut> {
  return request<PreferenceOut>('/api/v1/personal/preferences', {
    method: 'PUT',
    body: payload,
  });
}

export function deletePreference(prefId: string): Promise<void> {
  return request<void>(`/api/v1/personal/preferences/${prefId}`, { method: 'DELETE' });
}

export function listMemories(params: ListMemoriesParams = {}): Promise<PageData<MemoryOut>> {
  return request<PageData<MemoryOut>>('/api/v1/personal/memories', { params });
}

export function createMemory(payload: MemoryCreatePayload): Promise<MemoryOut> {
  return request<MemoryOut>('/api/v1/personal/memories', {
    method: 'POST',
    body: payload,
  });
}

export function confirmMemory(memoryId: string): Promise<MemoryOut> {
  return request<MemoryOut>(`/api/v1/personal/memories/${memoryId}/confirm`, { method: 'POST' });
}

export function deleteMemory(memoryId: string): Promise<void> {
  return request<void>(`/api/v1/personal/memories/${memoryId}`, { method: 'DELETE' });
}

// ---------------------------------------------------------------------------
// 通知
// ---------------------------------------------------------------------------

export function listNotifications(
  params: ListNotificationsParams = {},
): Promise<PageData<NotificationOut>> {
  return request<PageData<NotificationOut>>('/api/v1/personal/notifications', { params });
}

export function markNotificationRead(notificationId: string): Promise<NotificationOut> {
  return request<NotificationOut>(`/api/v1/personal/notifications/${notificationId}/read`, {
    method: 'POST',
  });
}

export function markAllNotificationsRead(): Promise<NotificationReadAllResult> {
  return request<NotificationReadAllResult>('/api/v1/personal/notifications/read-all', {
    method: 'POST',
  });
}

// ---------------------------------------------------------------------------
// 个人私有知识库
// ---------------------------------------------------------------------------

export function listDocuments(
  params: ListDocumentsParams = {},
): Promise<PageData<DocumentOut>> {
  return request<PageData<DocumentOut>>('/api/v1/personal/knowledge/documents', { params });
}

export function getDocument(documentId: string): Promise<DocumentDetailOut> {
  return request<DocumentDetailOut>(`/api/v1/personal/knowledge/documents/${documentId}`);
}

/** multipart 上传：字段固定为 file（+可选 title），由 client.ts 跳过 JSON 序列化 */
export function uploadDocument(file: File, title?: string): Promise<DocumentOut> {
  const form = new FormData();
  form.append('file', file);
  if (title) form.append('title', title);
  return request<DocumentOut>('/api/v1/personal/knowledge/documents', {
    method: 'POST',
    body: form,
  });
}

export function reindexDocument(documentId: string): Promise<DocumentOut> {
  return request<DocumentOut>(`/api/v1/personal/knowledge/documents/${documentId}/reindex`, {
    method: 'POST',
  });
}

export function deleteDocument(documentId: string): Promise<void> {
  return request<void>(`/api/v1/personal/knowledge/documents/${documentId}`, {
    method: 'DELETE',
  });
}