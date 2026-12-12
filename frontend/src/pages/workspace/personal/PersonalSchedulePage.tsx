import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Pencil, Plus, Trash2 } from 'lucide-react';
import { ApiError, getErrorMessage } from '@/api/client';
import {
  createSchedule,
  deleteSchedule,
  listSchedules,
  updateSchedule,
  type CourseBlockOut,
  type ScheduleConflictOut,
  type ScheduleCreatePayload,
  type ScheduleOut,
  type ScheduleType,
} from '@/api/personal';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { useToast } from '@/components/ui/toast';

const SCHEDULE_TYPE_OPTIONS: { value: ScheduleType; label: string }[] = [
  { value: 'STUDY', label: '学习' },
  { value: 'TEACHING', label: '教学' },
  { value: 'MEETING', label: '会议' },
  { value: 'REMINDER', label: '提醒' },
  { value: 'OTHER', label: '其他' },
];

const SCHEDULE_TYPE_LABEL: Record<string, string> = Object.fromEntries(
  SCHEDULE_TYPE_OPTIONS.map((o) => [o.value, o.label]),
);

const WEEKDAY_LABEL = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

const STATUS_META: Record<string, { label: string; variant: 'default' | 'secondary' | 'outline' }> = {
  active: { label: '进行中', variant: 'default' },
  completed: { label: '已完成', variant: 'secondary' },
  cancelled: { label: '已取消', variant: 'outline' },
};

function formatDateTime(value: string): string {
  return new Date(value).toLocaleString('zh-CN', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatTimeRange(start: string, end: string): string {
  const s = new Date(start);
  const e = new Date(end);
  const time = (d: Date) =>
    d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false });
  return `${time(s)}–${time(e)}`;
}

/** ISO → datetime-local 输入值（按浏览器本地时区） */
function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** datetime-local → UTC ISO：输入值无时区信息，按本地时间解析后统一转换 */
function fromLocalInput(value: string): string {
  return new Date(value).toISOString();
}

function defaultFormSlot(): { start_at: string; end_at: string } {
  const start = new Date();
  start.setMinutes(0, 0, 0);
  start.setHours(start.getHours() + 1);
  const end = new Date(start.getTime() + 60 * 60 * 1000);
  return { start_at: toLocalInput(start.toISOString()), end_at: toLocalInput(end.toISOString()) };
}

function isScheduleConflict(err: unknown): boolean {
  return err instanceof ApiError && err.status === 409 && err.code === 'SCHEDULE_CONFLICT';
}

/** 本地冲突明细：仅覆盖与本人日程的重叠（课程冲突以服务端 message 为准） */
function localConflicts(
  schedules: ScheduleOut[],
  startAt: string,
  endAt: string,
  excludeId?: string,
): ScheduleConflictOut[] {
  const start = new Date(startAt).getTime();
  const end = new Date(endAt).getTime();
  if (Number.isNaN(start) || Number.isNaN(end)) return [];
  return schedules
    .filter((item) => {
      if (item.status !== 'active' || item.id === excludeId) return false;
      const itemStart = new Date(item.start_at).getTime();
      const itemEnd = new Date(item.end_at).getTime();
      return itemStart < end && itemEnd > start;
    })
    .map((item) => ({
      kind: 'schedule' as const,
      ref_id: item.id,
      title: item.title,
      start_at: item.start_at,
      end_at: item.end_at,
      detail: item.location,
    }));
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

interface ScheduleFormState {
  id: string | null;
  schedule_type: ScheduleType;
  title: string;
  start_at: string;
  end_at: string;
  location: string;
  notes: string;
}

function emptyForm(): ScheduleFormState {
  return {
    id: null,
    schedule_type: 'STUDY',
    title: '',
    start_at: defaultFormSlot().start_at,
    end_at: defaultFormSlot().end_at,
    location: '',
    notes: '',
  };
}

function formFromSchedule(schedule: ScheduleOut): ScheduleFormState {
  return {
    id: schedule.id,
    schedule_type: schedule.schedule_type as ScheduleType,
    title: schedule.title,
    start_at: toLocalInput(schedule.start_at),
    end_at: toLocalInput(schedule.end_at),
    location: schedule.location ?? '',
    notes: schedule.notes ?? '',
  };
}

function CourseTable({ courses }: { courses: CourseBlockOut[] }) {
  if (courses.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">本学期暂无课表数据</p>;
  }
  const grouped = new Map<number, CourseBlockOut[]>();
  for (const course of courses) {
    const list = grouped.get(course.weekday) ?? [];
    list.push(course);
    grouped.set(course.weekday, list);
  }
  const weekdays = Array.from(grouped.keys()).sort((a, b) => a - b);

  return (
    <div className="space-y-4">
      {weekdays.map((weekday) => {
        const list = (grouped.get(weekday) ?? []).slice().sort((a, b) => a.start_time.localeCompare(b.start_time));
        return (
          <div key={weekday} className="space-y-2">
            <p className="text-sm font-medium">{WEEKDAY_LABEL[weekday - 1] ?? `第 ${weekday} 天`}</p>
            <div className="space-y-1.5">
              {list.map((course) => (
                <div
                  key={`${course.course_id}-${course.start_time}`}
                  className="flex flex-wrap items-center gap-2 rounded-md border p-2 text-sm"
                >
                  <Badge variant="secondary">
                    {course.start_time}–{course.end_time}
                  </Badge>
                  <span className="font-medium">{course.course_name}</span>
                  <span className="text-xs text-muted-foreground">{course.course_code}</span>
                  {course.location && (
                    <span className="ml-auto text-xs text-muted-foreground">{course.location}</span>
                  )}
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function PersonalSchedulePage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const calendarQuery = useQuery({
    queryKey: ['personal', 'schedules'],
    queryFn: () => listSchedules({ include_courses: true }),
  });

  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState<ScheduleFormState>(emptyForm);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ScheduleOut | null>(null);

  const [pendingPayload, setPendingPayload] = useState<{ id: string | null; payload: ScheduleCreatePayload } | null>(
    null,
  );
  const [conflictDialog, setConflictDialog] = useState<{
    message: string;
    conflicts: ScheduleConflictOut[];
    saved: boolean;
  } | null>(null);

  const saveMutation = useMutation({
    mutationFn: (vars: { id: string | null; payload: ScheduleCreatePayload }) =>
      vars.id ? updateSchedule(vars.id, vars.payload) : createSchedule(vars.payload),
    onSuccess: (saved) => {
      toast({ title: '日程已保存' });
      setFormOpen(false);
      setPendingPayload(null);
      if (saved.conflicts.length > 0) {
        setConflictDialog({
          message: `日程已保存，但与 ${saved.conflicts.length} 项既有安排时间冲突`,
          conflicts: saved.conflicts,
          saved: true,
        });
      } else {
        setConflictDialog(null);
      }
      void queryClient.invalidateQueries({ queryKey: ['personal', 'schedules'] });
    },
    onError: (err, vars) => {
      if (isScheduleConflict(err)) {
        // 409 不落库：展示服务端 message + 本地重叠明细，由用户决定是否容忍冲突再提交
        setPendingPayload(vars);
        setConflictDialog({
          message: getErrorMessage(err),
          conflicts: localConflicts(
            calendarQuery.data?.schedules ?? [],
            vars.payload.start_at,
            vars.payload.end_at,
            vars.id ?? undefined,
          ),
          saved: false,
        });
        return;
      }
      const message = getErrorMessage(err);
      setFormError(message);
      toast({ title: '保存失败', description: message, variant: 'destructive' });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (scheduleId: string) => deleteSchedule(scheduleId),
    onSuccess: () => {
      toast({ title: '日程已取消', description: '该日程已从进行中列表移除' });
      setDeleteTarget(null);
      void queryClient.invalidateQueries({ queryKey: ['personal', 'schedules'] });
    },
    onError: (err) => {
      toast({ title: '取消失败', description: getErrorMessage(err), variant: 'destructive' });
      setDeleteTarget(null);
    },
  });

  // 表单默认时间只在打开新建时刷新，避免编辑过程中被重建
  useEffect(() => {
    if (formOpen && form.id === null && !form.title) {
      const slot = defaultFormSlot();
      setForm((f) => ({ ...f, start_at: slot.start_at, end_at: slot.end_at }));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formOpen]);

  const openCreate = () => {
    setFormError(null);
    setForm(emptyForm());
    setFormOpen(true);
  };

  const openEdit = (schedule: ScheduleOut) => {
    setFormError(null);
    setForm(formFromSchedule(schedule));
    setFormOpen(true);
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const title = form.title.trim();
    if (!title) {
      setFormError('请填写日程标题');
      return;
    }
    if (!form.start_at || !form.end_at) {
      setFormError('请填写开始与结束时间');
      return;
    }
    const start = new Date(form.start_at).getTime();
    const end = new Date(form.end_at).getTime();
    if (Number.isNaN(start) || Number.isNaN(end) || end <= start) {
      setFormError('结束时间必须晚于开始时间');
      return;
    }
    saveMutation.mutate({
      id: form.id,
      payload: {
        schedule_type: form.schedule_type,
        title,
        start_at: fromLocalInput(form.start_at),
        end_at: fromLocalInput(form.end_at),
        location: form.location.trim() || null,
        notes: form.notes.trim() || null,
      },
    });
  };

  const calendar = calendarQuery.data;
  const schedules = (calendar?.schedules ?? []).slice().sort((a, b) => a.start_at.localeCompare(b.start_at));
  const courses = calendar?.courses ?? [];

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">我的日程</h1>
        <Button onClick={openCreate}>
          <Plus className="h-4 w-4 shrink-0" />
          新建日程
        </Button>
      </div>

      {calendarQuery.isPending ? (
        <Card>
          <CardContent className="space-y-3 p-6">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </CardContent>
        </Card>
      ) : calendarQuery.isError ? (
        <Card>
          <CardContent>
            <ErrorState
              message={getErrorMessage(calendarQuery.error)}
              onRetry={() => void calendarQuery.refetch()}
            />
          </CardContent>
        </Card>
      ) : (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">课表</CardTitle>
              <CardDescription>
                {calendar
                  ? `${new Date(calendar.start_at).toLocaleDateString('zh-CN')} 至 ${new Date(
                      calendar.end_at,
                    ).toLocaleDateString('zh-CN')}`
                  : '本学期课程安排'}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <CourseTable courses={courses} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">日程</CardTitle>
              <CardDescription>新建日程时会检测与课程、既有日程的时间冲突</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {schedules.length === 0 ? (
                <p className="py-10 text-center text-sm text-muted-foreground">
                  暂无日程，点击「新建日程」开始安排
                </p>
              ) : (
                <div className="divide-y divide-border">
                  {schedules.map((schedule) => {
                    const meta = STATUS_META[schedule.status] ?? {
                      label: schedule.status,
                      variant: 'outline' as const,
                    };
                    return (
                      <div key={schedule.id} className="flex flex-wrap items-start gap-2 py-3">
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge variant="outline">
                              {SCHEDULE_TYPE_LABEL[schedule.schedule_type] ?? schedule.schedule_type}
                            </Badge>
                            <Badge variant={meta.variant}>{meta.label}</Badge>
                            <span className="text-xs text-muted-foreground">
                              {formatDateTime(schedule.start_at)}
                            </span>
                          </div>
                          <p className="font-medium">{schedule.title}</p>
                          <p className="text-xs text-muted-foreground">
                            {formatTimeRange(schedule.start_at, schedule.end_at)}
                            {schedule.location ? ` · ${schedule.location}` : ''}
                          </p>
                          {schedule.notes && (
                            <p className="whitespace-pre-wrap text-sm text-muted-foreground">
                              {schedule.notes}
                            </p>
                          )}
                          {schedule.conflicts.length > 0 && (
                            <div className="rounded-md border border-amber-500/60 bg-amber-500/10 p-2 text-xs">
                              <p className="font-medium text-amber-700 dark:text-amber-200">
                                与 {schedule.conflicts.length} 项安排冲突
                              </p>
                              <ul className="mt-1 space-y-0.5">
                                {schedule.conflicts.map((conflict) => (
                                  <li key={`${conflict.kind}-${conflict.ref_id}`}>
                                    {conflict.title}（{formatTimeRange(conflict.start_at, conflict.end_at)}）
                                    {conflict.kind === 'course' ? ' · 课程' : ''}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                        {schedule.status === 'active' && (
                          <div className="flex shrink-0 gap-1">
                            <Button variant="outline" size="sm" onClick={() => openEdit(schedule)}>
                              <Pencil className="h-4 w-4 shrink-0" />
                              编辑
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              className="text-destructive"
                              onClick={() => setDeleteTarget(schedule)}
                            >
                              <Trash2 className="h-4 w-4 shrink-0" />
                              取消
                            </Button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </CardContent>
          </Card>
        </>
      )}

      <Dialog open={formOpen} onOpenChange={(o) => !saveMutation.isPending && setFormOpen(o)}>
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
          <form className="space-y-4" onSubmit={handleSubmit}>
            <DialogHeader>
              <DialogTitle>{form.id ? '编辑日程' : '新建日程'}</DialogTitle>
              <DialogDescription>时间按浏览器本地时区填写，保存后统一按北京时间展示</DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label>类型</Label>
                <Select
                  value={form.schedule_type}
                  onValueChange={(v) => setForm((f) => ({ ...f, schedule_type: v as ScheduleType }))}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {SCHEDULE_TYPE_OPTIONS.map((o) => (
                      <SelectItem key={o.value} value={o.value}>
                        {o.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="schedule-title">标题 *</Label>
                <Input
                  id="schedule-title"
                  value={form.title}
                  onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
                  placeholder="如：图书馆自习"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="schedule-start">开始时间 *</Label>
                <Input
                  id="schedule-start"
                  type="datetime-local"
                  value={form.start_at}
                  onChange={(e) => setForm((f) => ({ ...f, start_at: e.target.value }))}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="schedule-end">结束时间 *</Label>
                <Input
                  id="schedule-end"
                  type="datetime-local"
                  value={form.end_at}
                  onChange={(e) => setForm((f) => ({ ...f, end_at: e.target.value }))}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="schedule-location">地点（可选）</Label>
              <Input
                id="schedule-location"
                value={form.location}
                onChange={(e) => setForm((f) => ({ ...f, location: e.target.value }))}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="schedule-notes">备注（可选）</Label>
              <Textarea
                id="schedule-notes"
                rows={3}
                value={form.notes}
                onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))}
              />
            </div>
            {formError && <p className="text-sm text-destructive">{formError}</p>}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={saveMutation.isPending}
                onClick={() => setFormOpen(false)}
              >
                取消
              </Button>
              <Button type="submit" disabled={saveMutation.isPending}>
                {saveMutation.isPending ? '保存中…' : '保存'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={conflictDialog !== null}
        onOpenChange={(o) => {
          if (o) return;
          setConflictDialog(null);
          if (!saveMutation.isPending) setPendingPayload(null);
        }}
      >
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>
              {conflictDialog?.saved ? '日程已保存（存在冲突）' : '时间冲突'}
            </DialogTitle>
            <DialogDescription>{conflictDialog?.message}</DialogDescription>
          </DialogHeader>
          {conflictDialog && conflictDialog.conflicts.length > 0 ? (
            <ul className="space-y-1 rounded-md border border-amber-500/60 bg-amber-500/10 p-3 text-sm">
              {conflictDialog.conflicts.map((conflict) => (
                <li key={`${conflict.kind}-${conflict.ref_id}`} className="flex flex-wrap gap-2">
                  <Badge variant="outline">{conflict.kind === 'course' ? '课程' : '日程'}</Badge>
                  <span>{conflict.title}</span>
                  <span className="text-xs text-muted-foreground">
                    {formatTimeRange(conflict.start_at, conflict.end_at)}
                  </span>
                  {conflict.detail && (
                    <span className="text-xs text-muted-foreground">{conflict.detail}</span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <div className="flex gap-2 rounded-md bg-muted p-3 text-xs text-muted-foreground">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>冲突对象可能是课程安排，具体明细见上方服务端提示。</span>
            </div>
          )}
          <DialogFooter>
            {conflictDialog?.saved ? (
              <Button onClick={() => setConflictDialog(null)}>知道了</Button>
            ) : (
              <>
                <Button
                  variant="outline"
                  disabled={saveMutation.isPending}
                  onClick={() => {
                    setConflictDialog(null);
                    setPendingPayload(null);
                  }}
                >
                  返回修改
                </Button>
                <Button
                  variant="destructive"
                  disabled={saveMutation.isPending || !pendingPayload}
                  onClick={() => {
                    if (!pendingPayload) return;
                    saveMutation.mutate({
                      id: pendingPayload.id,
                      payload: { ...pendingPayload.payload, allow_conflict: true },
                    });
                  }}
                >
                  仍然保存（记录冲突）
                </Button>
              </>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog
        open={deleteTarget !== null}
        onOpenChange={(o) => !o && !deleteMutation.isPending && setDeleteTarget(null)}
      >
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>取消日程</DialogTitle>
            <DialogDescription>
              确认取消「{deleteTarget?.title}」？取消后不再参与冲突检测。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={deleteMutation.isPending}
              onClick={() => setDeleteTarget(null)}
            >
              返回
            </Button>
            <Button
              variant="destructive"
              disabled={deleteMutation.isPending}
              onClick={() => {
                if (deleteTarget) deleteMutation.mutate(deleteTarget.id);
              }}
            >
              确认取消
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}