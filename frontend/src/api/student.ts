import { request } from '@/api/client';
import { buildConfirmPayload } from '@/api/personal';
import type { TaskResultOut } from '@/api/personal';


// ---------------------------------------------------------------------------
// 类型（对齐 backend/app/modules/campus_sim/service.py 的学生侧行投影）
// ---------------------------------------------------------------------------

export interface StudentScheduleRow {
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
}

export interface StudentExamRow {
  id: string;
  course_id: string;
  course_code: string;
  course_name: string;
  exam_name: string;
  exam_date: string;
  start_time: string;
  end_time: string;
  location: string | null;
  seat_rule: string | null;
  is_mock_data: boolean;
}

export interface StudentGradeRow {
  id: string;
  course_id: string;
  course_code: string;
  course_name: string;
  semester: string;
  credits: number | null;
  score: number | null;
  gpa_point: number | null;
  credit_earned: number | null;
  is_mock_data: boolean;
}

export interface ScholarshipThresholds {
  min_gpa: number;
  min_credits: number;
  pass_score: number;
}

export interface ScholarshipMetrics {
  gpa: number | null;
  credits_earned: number | null;
  graded_courses: number;
  failed_courses: string[];
  has_disciplinary_penalty: boolean;
}

export interface ScholarshipEligibility {
  student_id: string;
  eligible: boolean;
  reasons: string[];
  mock: boolean;
  is_mock_data: boolean;
  thresholds: ScholarshipThresholds;
  metrics: ScholarshipMetrics;
}

/** 学生只读教务数据一律取本人身份，不接受 user_id 参数（后端 require_roles("STUDENT")） */
export function getStudentSchedule(): Promise<StudentScheduleRow[]> {
  return request<StudentScheduleRow[]>('/api/v1/student/schedule');
}

export function getStudentExams(): Promise<StudentExamRow[]> {
  return request<StudentExamRow[]>('/api/v1/student/exams');
}

export function getStudentGrades(): Promise<StudentGradeRow[]> {
  return request<StudentGradeRow[]>('/api/v1/student/grades');
}

export function getScholarshipEligibility(): Promise<ScholarshipEligibility> {
  return request<ScholarshipEligibility>('/api/v1/student/scholarships/eligibility');
}

/** 学习计划确认：薄转发只发 {task_id, confirmation_nonce, overrides?} */
export function confirmStudyPlan(
  taskId: string,
  confirmationNonce: string,
  overrides?: Record<string, unknown>,
): Promise<TaskResultOut> {
  return request<TaskResultOut>('/api/v1/student/study-plans/confirm', {
    method: 'POST',
    body: buildConfirmPayload(taskId, confirmationNonce, overrides),
  });
}

/** 报修单转发：薄转发只发 {task_id, confirmation_nonce, overrides?} */
export function forwardRepairOrder(
  taskId: string,
  confirmationNonce: string,
  overrides?: Record<string, unknown>,
): Promise<TaskResultOut> {
  return request<TaskResultOut>('/api/v1/student/repair-orders', {
    method: 'POST',
    body: buildConfirmPayload(taskId, confirmationNonce, overrides),
  });
}

export type { PageData } from '@/types';
export type { NotificationOut, TaskResultOut } from '@/api/personal';