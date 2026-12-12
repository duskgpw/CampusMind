import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ClipboardCheck } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  getScholarshipEligibility,
  getStudentExams,
  getStudentGrades,
  getStudentSchedule,
  type StudentExamRow,
  type StudentGradeRow,
  type StudentScheduleRow,
} from '@/api/student';
import { useAuthStore } from '@/stores/authStore';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

const DEMO_BANNER = '虚拟校园演示数据（非正式校务认定）';
const STUDY_PLAN_HREF = `/app/chat?prompt=${encodeURIComponent('帮我制定一份本周学习计划')}`;
const WEEKDAY_LABEL = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

function weekdayLabel(weekday: number): string {
  return WEEKDAY_LABEL[weekday - 1] ?? `第 ${weekday} 天`;
}

function DemoBanner() {
  return (
    <div
      className="rounded-md border border-amber-500/60 bg-amber-500/10 p-3 text-sm font-medium
        text-amber-800 dark:text-amber-200"
    >
      {DEMO_BANNER}
    </div>
  );
}

function MockBadge() {
  return (
    <Badge variant="outline" className="border-amber-500/60 text-amber-700 dark:text-amber-200">
      模拟数据
    </Badge>
  );
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="space-y-2 py-8 text-center text-sm text-muted-foreground">
      <p>{message}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        重试
      </Button>
    </div>
  );
}

function SectionSkeleton() {
  return (
    <div className="space-y-2">
      {Array.from({ length: 4 }).map((_, i) => (
        <Skeleton key={i} className="h-9 w-full" />
      ))}
    </div>
  );
}

function DemoGuard() {
  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <DemoBanner />
      <Card>
        <CardHeader>
          <CardTitle className="text-base">学生演示台</CardTitle>
          <CardDescription>此页面仅对学生角色开放</CardDescription>
        </CardHeader>
        <CardContent>
          <p className="py-8 text-center text-sm text-muted-foreground">请使用演示账号登录查看</p>
        </CardContent>
      </Card>
    </div>
  );
}

function ScheduleCard({ rows }: { rows: StudentScheduleRow[] }) {
  if (rows.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">本学期暂无课表数据</p>;
  }
  const sorted = rows
    .slice()
    .sort((a, b) => a.weekday - b.weekday || a.start_time.localeCompare(b.start_time));
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>星期</TableHead>
          <TableHead>时间</TableHead>
          <TableHead>课程</TableHead>
          <TableHead>地点</TableHead>
          <TableHead>学分</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {sorted.map((row) => (
          <TableRow key={row.id}>
            <TableCell className="text-xs">{weekdayLabel(row.weekday)}</TableCell>
            <TableCell className="text-xs">
              {row.start_time}–{row.end_time}
            </TableCell>
            <TableCell>
              <span className="block">{row.course_name}</span>
              <span className="text-xs text-muted-foreground">{row.course_code}</span>
            </TableCell>
            <TableCell className="text-xs">{row.location ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.credits ?? '—'}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function ExamCard({ rows }: { rows: StudentExamRow[] }) {
  if (rows.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">暂无考试安排</p>;
  }
  const sorted = rows.slice().sort((a, b) => a.exam_date.localeCompare(b.exam_date));
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>考试</TableHead>
          <TableHead>课程</TableHead>
          <TableHead>日期</TableHead>
          <TableHead>时间</TableHead>
          <TableHead>地点</TableHead>
          <TableHead>座位规则</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {sorted.map((row) => (
          <TableRow key={row.id}>
            <TableCell>{row.exam_name}</TableCell>
            <TableCell>
              <span className="block">{row.course_name}</span>
              <span className="text-xs text-muted-foreground">{row.course_code}</span>
            </TableCell>
            <TableCell className="text-xs">{row.exam_date}</TableCell>
            <TableCell className="text-xs">
              {row.start_time}–{row.end_time}
            </TableCell>
            <TableCell className="text-xs">{row.location ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.seat_rule ?? '—'}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function GradeCard({ rows }: { rows: StudentGradeRow[] }) {
  if (rows.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">暂无成绩记录</p>;
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>课程</TableHead>
          <TableHead>学期</TableHead>
          <TableHead>学分</TableHead>
          <TableHead>分数</TableHead>
          <TableHead>绩点</TableHead>
          <TableHead>获得学分</TableHead>
          <TableHead>数据</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.id}>
            <TableCell>
              <span className="block">{row.course_name}</span>
              <span className="text-xs text-muted-foreground">{row.course_code}</span>
            </TableCell>
            <TableCell className="text-xs">{row.semester}</TableCell>
            <TableCell className="text-xs">{row.credits ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.score ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.gpa_point ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.credit_earned ?? '—'}</TableCell>
            <TableCell>{row.is_mock_data ? <MockBadge /> : '—'}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function StudentDemoContent() {
  const scheduleQuery = useQuery({
    queryKey: ['demo', 'student', 'schedule'],
    queryFn: getStudentSchedule,
  });
  const examsQuery = useQuery({ queryKey: ['demo', 'student', 'exams'], queryFn: getStudentExams });
  const gradesQuery = useQuery({ queryKey: ['demo', 'student', 'grades'], queryFn: getStudentGrades });
  const scholarshipQuery = useQuery({
    queryKey: ['demo', 'student', 'scholarship'],
    queryFn: getScholarshipEligibility,
  });

  const scholarship = scholarshipQuery.data;

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <DemoBanner />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">学生演示台</h1>
        <Button asChild>
          <Link to={STUDY_PLAN_HREF}>
            <ClipboardCheck className="h-4 w-4 shrink-0" />
            创建学习计划
          </Link>
        </Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">本学期课表</CardTitle>
          <CardDescription>按星期与上课时间排列的虚拟课程安排</CardDescription>
        </CardHeader>
        <CardContent>
          {scheduleQuery.isPending ? (
            <SectionSkeleton />
          ) : scheduleQuery.isError ? (
            <ErrorState
              message={getErrorMessage(scheduleQuery.error)}
              onRetry={() => void scheduleQuery.refetch()}
            />
          ) : (
            <ScheduleCard rows={scheduleQuery.data ?? []} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">考试安排</CardTitle>
          <CardDescription>考试时间、地点与座位规则</CardDescription>
        </CardHeader>
        <CardContent>
          {examsQuery.isPending ? (
            <SectionSkeleton />
          ) : examsQuery.isError ? (
            <ErrorState
              message={getErrorMessage(examsQuery.error)}
              onRetry={() => void examsQuery.refetch()}
            />
          ) : (
            <ExamCard rows={examsQuery.data ?? []} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="space-y-1.5">
              <CardTitle className="text-base">成绩</CardTitle>
              <CardDescription>分数、绩点与获得学分为虚拟演示数据</CardDescription>
            </div>
            <MockBadge />
          </div>
        </CardHeader>
        <CardContent>
          {gradesQuery.isPending ? (
            <SectionSkeleton />
          ) : gradesQuery.isError ? (
            <ErrorState
              message={getErrorMessage(gradesQuery.error)}
              onRetry={() => void gradesQuery.refetch()}
            />
          ) : (
            <GradeCard rows={gradesQuery.data ?? []} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="space-y-1.5">
              <CardTitle className="text-base">奖学金预检</CardTitle>
              <CardDescription>按固定阈值规则给出的预检结果，非正式校务认定</CardDescription>
            </div>
            {scholarship?.is_mock_data ? <MockBadge /> : null}
          </div>
        </CardHeader>
        <CardContent>
          {scholarshipQuery.isPending ? (
            <SectionSkeleton />
          ) : scholarshipQuery.isError ? (
            <ErrorState
              message={getErrorMessage(scholarshipQuery.error)}
              onRetry={() => void scholarshipQuery.refetch()}
            />
          ) : !scholarship ? (
            <p className="py-8 text-center text-sm text-muted-foreground">暂无预检结果</p>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={scholarship.eligible ? 'default' : 'secondary'}>
                  {scholarship.eligible ? '预检通过' : '未达预检条件'}
                </Badge>
                <span className="text-xs text-muted-foreground">
                  GPA ≥ {scholarship.thresholds.min_gpa} · 学分 ≥{' '}
                  {scholarship.thresholds.min_credits} · 及格线 {scholarship.thresholds.pass_score}
                </span>
              </div>

              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {[
                  { label: '当前 GPA', value: scholarship.metrics.gpa },
                  { label: '已获学分', value: scholarship.metrics.credits_earned },
                  { label: '已评课程', value: scholarship.metrics.graded_courses },
                  {
                    label: '纪律处分',
                    value: scholarship.metrics.has_disciplinary_penalty ? '有' : '无',
                  },
                ].map((item) => (
                  <div key={item.label} className="rounded-md border p-3">
                    <p className="text-xs text-muted-foreground">{item.label}</p>
                    <p className="text-lg font-semibold">{item.value ?? '—'}</p>
                  </div>
                ))}
              </div>

              {scholarship.reasons.length > 0 ? (
                <ul className="space-y-1 rounded-md border border-amber-500/60 bg-amber-500/10 p-3 text-sm">
                  {scholarship.reasons.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted-foreground">未发现不满足条件的原因项。</p>
              )}

              {scholarship.metrics.failed_courses.length > 0 && (
                <p className="text-sm text-muted-foreground">
                  不及格课程：{scholarship.metrics.failed_courses.join('、')}
                </p>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default function StudentDemoPage() {
  const role = useAuthStore((s) => s.user?.role);
  // ADMIN / TEACHER 打开时不挂载查询组件，避免触发 require_roles("STUDENT") 的 403
  if (role !== 'STUDENT') return <DemoGuard />;
  return <StudentDemoContent />;
}