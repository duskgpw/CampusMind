import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Megaphone } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  getTeacherClasses,
  getTeacherSchedule,
  listTeacherNotifications,
  type TeacherClassRow,
  type TeacherScheduleRow,
} from '@/api/teacher';
import type { NotificationOut } from '@/api/personal';
import { useAuthStore } from '@/stores/authStore';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

const DEMO_BANNER = '虚拟校园演示数据（非正式校务认定）';
const PUBLISH_NOTICE_HREF = `/app/chat?prompt=${encodeURIComponent('帮我给班级发布一则通知')}`;
const WEEKDAY_LABEL = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const PAGE_SIZE = 10;

function weekdayLabel(weekday: number): string {
  return WEEKDAY_LABEL[weekday - 1] ?? `第 ${weekday} 天`;
}

function formatDateTime(value: string | null): string {
  if (!value) return '—';
  return new Date(value).toLocaleString('zh-CN', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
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
          <CardTitle className="text-base">教师演示台</CardTitle>
          <CardDescription>此页面仅对教师角色开放</CardDescription>
        </CardHeader>
        <CardContent>
          <p className="py-8 text-center text-sm text-muted-foreground">请使用演示账号登录查看</p>
        </CardContent>
      </Card>
    </div>
  );
}

function TeacherScheduleTable({ rows }: { rows: TeacherScheduleRow[] }) {
  if (rows.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">本学期暂无授课安排</p>;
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
          <TableHead>班级</TableHead>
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
            <TableCell className="text-xs">{row.class_name ?? row.class_code ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.location ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.credits ?? '—'}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function TeacherClassTable({ rows }: { rows: TeacherClassRow[] }) {
  if (rows.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">暂无负责班级</p>;
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>班号</TableHead>
          <TableHead>班级名称</TableHead>
          <TableHead>学院</TableHead>
          <TableHead>专业</TableHead>
          <TableHead>年级</TableHead>
          <TableHead>在册人数</TableHead>
          <TableHead>数据</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.id}>
            <TableCell className="text-xs">{row.class_code}</TableCell>
            <TableCell>{row.class_name}</TableCell>
            <TableCell className="text-xs">{row.college ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.major ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.grade ?? '—'}</TableCell>
            <TableCell className="text-xs">{row.student_count}</TableCell>
            <TableCell>{row.is_mock_data ? <MockBadge /> : '—'}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function TeacherNotificationsTable({ items }: { items: NotificationOut[] }) {
  if (items.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">尚未发布通知</p>;
  }
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>标题</TableHead>
          <TableHead>类型</TableHead>
          <TableHead>发布时间</TableHead>
          <TableHead>内容</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((item) => (
          <TableRow key={item.id}>
            <TableCell className="max-w-48">{item.title}</TableCell>
            <TableCell>
              <Badge variant="outline">{item.notice_type}</Badge>
            </TableCell>
            <TableCell className="text-xs text-muted-foreground">
              {formatDateTime(item.published_at ?? item.created_at)}
            </TableCell>
            <TableCell className="text-xs text-muted-foreground">{item.content}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function TeacherDemoContent() {
  const [page, setPage] = useState(1);

  const scheduleQuery = useQuery({
    queryKey: ['demo', 'teacher', 'schedule'],
    queryFn: getTeacherSchedule,
  });
  const classesQuery = useQuery({
    queryKey: ['demo', 'teacher', 'classes'],
    queryFn: getTeacherClasses,
  });
  const notificationsQuery = useQuery({
    queryKey: ['demo', 'teacher', 'notifications', page],
    queryFn: () => listTeacherNotifications({ page, page_size: PAGE_SIZE }),
  });

  const notifications = notificationsQuery.data;
  const items = notifications?.items ?? [];
  const total = notifications?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <DemoBanner />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">教师演示台</h1>
        <Button asChild>
          <Link to={PUBLISH_NOTICE_HREF}>
            <Megaphone className="h-4 w-4 shrink-0" />
            发布班级通知
          </Link>
        </Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">本学期授课安排</CardTitle>
          <CardDescription>按星期与上课时间排列的虚拟授课安排</CardDescription>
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
            <TeacherScheduleTable rows={scheduleQuery.data ?? []} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">负责班级</CardTitle>
          <CardDescription>学生名单为只读视图，此处仅展示班级在册人数</CardDescription>
        </CardHeader>
        <CardContent>
          {classesQuery.isPending ? (
            <SectionSkeleton />
          ) : classesQuery.isError ? (
            <ErrorState
              message={getErrorMessage(classesQuery.error)}
              onRetry={() => void classesQuery.refetch()}
            />
          ) : (
            <TeacherClassTable rows={classesQuery.data ?? []} />
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">已发布通知</CardTitle>
          <CardDescription>
            {total > 0 ? `共 ${total} 条 · 第 ${page}/${totalPages} 页` : '发布班级通知后将在此展示'}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {notificationsQuery.isPending ? (
            <SectionSkeleton />
          ) : notificationsQuery.isError ? (
            <ErrorState
              message={getErrorMessage(notificationsQuery.error)}
              onRetry={() => void notificationsQuery.refetch()}
            />
          ) : (
            <TeacherNotificationsTable items={items} />
          )}

          {totalPages > 1 && (
            <div className="flex items-center justify-end gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1 || notificationsQuery.isFetching}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                上一页
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages || notificationsQuery.isFetching}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                下一页
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default function TeacherDemoPage() {
  const role = useAuthStore((s) => s.user?.role);
  // ADMIN / STUDENT 打开时不挂载查询组件，避免触发 require_roles("TEACHER") 的 403
  if (role !== 'TEACHER') return <DemoGuard />;
  return <TeacherDemoContent />;
}