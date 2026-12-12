import { request } from '@/api/client';
import { buildConfirmPayload } from '@/api/personal';
import type { NotificationOut, TaskResultOut } from '@/api/personal';
import type { PageData } from '@/types';

// ---------------------------------------------------------------------------
// 类型（对齐 backend/app/modules/campus_sim/service.py 的教师侧行投影）
// ---------------------------------------------------------------------------

export interface TeacherScheduleRow {
  id: string;
  course_id: string;
  course_code: string;
  course_name: string;
  teacher_id: string | null;
  class_id: string | null;
  semester: string;
  weekday: number;
  start_time: string;
  end_time: string;
  location: string | null;
  credits: number | null;
  is_mock_data: boolean;
  class_code: string | null;
  class_name: string | null;
}

export interface TeacherClassRow {
  id: string;
  class_code: string;
  class_name: string;
  college: string | null;
  major: string | null;
  grade: string | null;
  student_count: number;
  is_mock_data: boolean;
}

export interface ListTeacherNotificationsParams {
  [key: string]: unknown;
  page?: number;
  page_size?: number;
}

export function getTeacherSchedule(): Promise<TeacherScheduleRow[]> {
  return request<TeacherScheduleRow[]>('/api/v1/teacher/schedule');
}

export function getTeacherClasses(): Promise<TeacherClassRow[]> {
  return request<TeacherClassRow[]>('/api/v1/teacher/classes');
}

/** 教师本人已发布通知分页（唯一数据源，非学生读侧 NotificationService） */
export function listTeacherNotifications(
  params: ListTeacherNotificationsParams = {},
): Promise<PageData<NotificationOut>> {
  return request<PageData<NotificationOut>>('/api/v1/teacher/notifications', { params });
}

/** 班级通知发布确认：薄转发只发 {task_id, confirmation_nonce, overrides?} */
export function confirmTeacherNotification(
  taskId: string,
  confirmationNonce: string,
  overrides?: Record<string, unknown>,
): Promise<TaskResultOut> {
  return request<TaskResultOut>('/api/v1/teacher/notifications', {
    method: 'POST',
    body: buildConfirmPayload(taskId, confirmationNonce, overrides),
  });
}

/** 作业提醒：路径带作业归属，请求体同样只发 {task_id, confirmation_nonce, overrides?} */
export function forwardAssignmentReminder(
  assignmentId: string,
  taskId: string,
  confirmationNonce: string,
  overrides?: Record<string, unknown>,
): Promise<TaskResultOut> {
  return request<TaskResultOut>(
    `/api/v1/teacher/assignments/${assignmentId}/reminders`,
    {
      method: 'POST',
      body: buildConfirmPayload(taskId, confirmationNonce, overrides),
    },
  );
}

export type { PageData } from '@/types';
export type { NotificationOut, TaskResultOut } from '@/api/personal';