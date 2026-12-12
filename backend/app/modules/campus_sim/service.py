"""campus_sim 只读教务服务（design.md C-CAMPUS-SIM-SERVICE@1）。

- 学生侧：课表（选课 → 课程）、考试（已选课程的 sim_exams）、成绩（含 is_mock_data）。
- 教师侧：任教课程课表、任教班级（含学生数）、本人已发布通知分页。
- 奖学金资格预检：基于 sim_grades 与 personal_profiles 的确定性阈值规则（P1，只读）。
- 全部方法与返回行强制 ``tenant_id`` 过滤；身份参数由路由层从 current_user 传入，
  本服务不做任何隐式身份读取；只读、不 commit、不写业务表。
- 返回均为 JSON 友好的纯 dict，时间/分数等已转成可序列化类型（无 ORM 对象）。
"""

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.campus_sim.models import (
    BusinessNotification,
    SimClass,
    SimCourse,
    SimCourseEnrollment,
    SimExam,
    SimGrade,
)
from app.modules.personal.models import PersonalProfile

# 奖学金预检阈值（确定性规则，P1 演示口径，不作为正式评定依据）
SCHOLARSHIP_MIN_GPA = Decimal("3.00")
SCHOLARSHIP_MIN_CREDITS = Decimal("12.0")
SCHOLARSHIP_PASS_SCORE = Decimal("60")

NOTIFICATION_PAGE_SIZE_MAX = 100


def _iso(value: date | datetime | time | None) -> str | None:
    return None if value is None else value.isoformat()


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


class CampusSimService:
    """模拟教务只读查询服务；由 student/teacher 路由按需实例化。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---------- 学生侧 ----------

    async def get_student_schedule(
        self, student_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        stmt = (
            select(SimCourse, SimCourseEnrollment.semester)
            .join(SimCourseEnrollment, SimCourseEnrollment.course_id == SimCourse.id)
            .where(
                SimCourse.tenant_id == tenant_id,
                SimCourseEnrollment.tenant_id == tenant_id,
                SimCourseEnrollment.student_id == student_id,
                SimCourseEnrollment.status == "enrolled",
            )
            .order_by(SimCourse.weekday, SimCourse.start_time, SimCourse.course_code)
        )
        rows = (await self.session.execute(stmt)).all()
        return [self._course_row(course, semester) for course, semester in rows]

    async def get_exam_schedule(
        self, student_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        stmt = (
            select(SimExam, SimCourse)
            .join(SimExam, SimExam.course_id == SimCourse.id)
            .join(SimCourseEnrollment, SimCourseEnrollment.course_id == SimCourse.id)
            .where(
                SimExam.tenant_id == tenant_id,
                SimCourse.tenant_id == tenant_id,
                SimCourseEnrollment.tenant_id == tenant_id,
                SimCourseEnrollment.student_id == student_id,
                SimCourseEnrollment.status == "enrolled",
            )
            .order_by(SimExam.exam_date, SimExam.start_time, SimCourse.course_code)
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                "id": str(exam.id),
                "course_id": str(course.id),
                "course_code": course.course_code,
                "course_name": course.course_name,
                "exam_name": exam.exam_name,
                "exam_date": _iso(exam.exam_date),
                "start_time": _iso(exam.start_time),
                "end_time": _iso(exam.end_time),
                "location": exam.location,
                "seat_rule": exam.seat_rule,
                "is_mock_data": exam.is_mock_data,
            }
            for exam, course in rows
        ]

    async def get_grades(
        self, student_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        stmt = (
            select(SimGrade, SimCourse)
            .join(SimGrade, SimGrade.course_id == SimCourse.id)
            .where(
                SimGrade.tenant_id == tenant_id,
                SimCourse.tenant_id == tenant_id,
                SimGrade.student_id == student_id,
            )
            .order_by(SimGrade.semester.desc(), SimCourse.course_code)
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                "id": str(grade.id),
                "course_id": str(course.id),
                "course_code": course.course_code,
                "course_name": course.course_name,
                "semester": grade.semester,
                "credits": _float(course.credits),
                "score": _float(grade.score),
                "gpa_point": _float(grade.gpa_point),
                "credit_earned": _float(grade.credit_earned),
                "is_mock_data": grade.is_mock_data,
            }
            for grade, course in rows
        ]

    # ---------- 教师侧 ----------

    async def get_teacher_schedule(
        self, teacher_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        stmt = (
            select(SimCourse, SimClass.class_code, SimClass.class_name)
            .outerjoin(SimClass, SimClass.id == SimCourse.class_id)
            .where(
                SimCourse.tenant_id == tenant_id,
                SimCourse.teacher_id == teacher_id,
            )
            .order_by(SimCourse.weekday, SimCourse.start_time, SimCourse.course_code)
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                **self._course_row(course, course.semester),
                "class_code": class_code,
                "class_name": class_name,
            }
            for course, class_code, class_name in rows
        ]

    async def get_teacher_classes(
        self, teacher_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        # 学生数以 personal_profiles.class_id 实计；无档案时回落到 sim_classes.student_count
        profile_students = (
            select(func.count(PersonalProfile.id))
            .where(
                PersonalProfile.tenant_id == tenant_id,
                PersonalProfile.class_id == SimClass.id,
                PersonalProfile.profile_type == "STUDENT",
            )
            .scalar_subquery()
        )
        stmt = (
            select(SimClass, profile_students.label("profile_student_count"))
            .where(
                SimClass.tenant_id == tenant_id,
                SimClass.id.in_(
                    select(SimCourse.class_id).where(
                        SimCourse.tenant_id == tenant_id,
                        SimCourse.teacher_id == teacher_id,
                        SimCourse.class_id.is_not(None),
                    )
                ),
            )
            .order_by(SimClass.class_code)
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                "id": str(sim_class.id),
                "class_code": sim_class.class_code,
                "class_name": sim_class.class_name,
                "college": sim_class.college,
                "major": sim_class.major,
                "grade": sim_class.grade,
                "student_count": (
                    profile_count if profile_count else sim_class.student_count
                ),
                "is_mock_data": sim_class.is_mock_data,
            }
            for sim_class, profile_count in rows
        ]

    async def get_teacher_notifications(
        self,
        teacher_id: uuid.UUID,
        tenant_id: uuid.UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        """教师本人已发布通知分页（投影对齐 NotificationOut；教师通知唯一来源）。"""
        page = max(1, page)
        page_size = min(max(1, page_size), NOTIFICATION_PAGE_SIZE_MAX)

        conditions = (
            BusinessNotification.tenant_id == tenant_id,
            BusinessNotification.sender_id == teacher_id,
            BusinessNotification.status == "published",
        )
        stmt = (
            select(BusinessNotification)
            .where(*conditions)
            .order_by(
                BusinessNotification.created_at.desc(),
                BusinessNotification.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).scalars().all()

        total = (
            await self.session.execute(
                select(func.count()).select_from(BusinessNotification).where(*conditions)
            )
        ).scalar_one()

        items = [
            {
                "id": str(row.id),
                "notice_type": row.notice_type,
                "title": row.title,
                "content": row.content,
                "sender_id": str(row.sender_id),
                "sender_name": None,
                "published_at": _iso(row.published_at),
                "created_at": _iso(row.created_at),
                "read_at": None,
            }
            for row in rows
        ]
        return items, total

    # ---------- 奖学金资格预检（P1，只读） ----------

    async def scholarship_eligibility(
        self, student_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> dict[str, Any]:
        profile = (
            await self.session.execute(
                select(PersonalProfile).where(
                    PersonalProfile.tenant_id == tenant_id,
                    PersonalProfile.user_id == student_id,
                )
            )
        ).scalar_one_or_none()

        rows = (
            await self.session.execute(
                select(SimGrade, SimCourse.course_code)
                .join(SimGrade, SimGrade.course_id == SimCourse.id)
                .where(
                    SimGrade.tenant_id == tenant_id,
                    SimCourse.tenant_id == tenant_id,
                    SimGrade.student_id == student_id,
                )
            )
        ).all()

        gpa_points = [g.gpa_point for g, _ in rows if g.gpa_point is not None]
        credits = [g.credit_earned for g, _ in rows if g.credit_earned is not None]
        failed_courses = [
            code for g, code in rows if g.score is not None and g.score < SCHOLARSHIP_PASS_SCORE
        ]
        avg_gpa = (
            Decimal(sum(gpa_points)) / Decimal(len(gpa_points)) if gpa_points else None
        )
        total_credits = sum(credits, Decimal("0")) if credits else Decimal("0")
        has_penalty = bool(profile.has_disciplinary_penalty) if profile is not None else False

        reasons: list[str] = []
        if profile is None:
            reasons.append("profile_missing")
        if not rows:
            reasons.append("no_grade_records")
        if avg_gpa is None:
            reasons.append("gpa_unavailable")
        elif avg_gpa < SCHOLARSHIP_MIN_GPA:
            reasons.append("gpa_below_threshold")
        if failed_courses:
            reasons.append("failed_courses_present")
        if total_credits < SCHOLARSHIP_MIN_CREDITS:
            reasons.append("credits_below_threshold")
        if has_penalty:
            reasons.append("disciplinary_penalty")

        return {
            "student_id": str(student_id),
            "eligible": not reasons,
            "reasons": reasons,
            "mock": True,
            "is_mock_data": True,
            "thresholds": {
                "min_gpa": float(SCHOLARSHIP_MIN_GPA),
                "min_credits": float(SCHOLARSHIP_MIN_CREDITS),
                "pass_score": float(SCHOLARSHIP_PASS_SCORE),
            },
            "metrics": {
                "gpa": _float(avg_gpa),
                "credits_earned": _float(total_credits),
                "graded_courses": len(rows),
                "failed_courses": failed_courses,
                "has_disciplinary_penalty": has_penalty,
            },
        }

    # ---------- 行投影 ----------

    @staticmethod
    def _course_row(course: SimCourse, semester: str) -> dict[str, Any]:
        return {
            "id": str(course.id),
            "course_id": str(course.id),
            "course_code": course.course_code,
            "course_name": course.course_name,
            "teacher_id": None if course.teacher_id is None else str(course.teacher_id),
            "class_id": None if course.class_id is None else str(course.class_id),
            "semester": semester,
            "weekday": course.weekday,
            "start_time": _iso(course.start_time),
            "end_time": _iso(course.end_time),
            "location": course.location,
            "credits": _float(course.credits),
            "is_mock_data": course.is_mock_data,
        }