import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  cancelTask,
  confirmTask,
  getTask,
  listExecutionRecords,
  listTasks,
  type ExecutionRecordOut,
  type TaskOut,
  type TaskStatus,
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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useToast } from '@/components/ui/toast';

const PAGE_SIZE = 10;

const STATUS_META: Record<
  string,
  { label: string; variant: 'default' | 'secondary' | 'destructive' | 'outline'; className?: string }
> = {
  pending: { label: '待处理', variant: 'secondary' },
  awaiting_confirmation: {
    label: '待确认',
    variant: 'outline',
    className: 'border-amber-500 text-amber-600 dark:text-amber-400',
  },
  running: { label: '执行中', variant: 'default' },
  completed: {
    label: '已完成',
    variant: 'default',
    className: 'bg-emerald-600 text-white hover:bg-emerald-600',
  },
  failed: { label: '失败', variant: 'destructive' },
  cancelled: { label: '已取消', variant: 'outline' },
};

const STATUS_FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: 'ALL', label: '全部状态' },
  { value: 'pending', label: '待处理' },
  { value: 'awaiting_confirmation', label: '待确认' },
  { value: 'running', label: '执行中' },
  { value: 'completed', label: '已完成' },
  { value: 'failed', label: '失败' },
  { value: 'cancelled', label: '已取消' },
];

function StatusBadge({ status }: { status: string }) {
  const meta = STATUS_META[status] ?? { label: status, variant: 'outline' as const };
  return (
    <Badge variant={meta.variant} className={meta.className}>
      {meta.label}
    </Badge>
  );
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

function Pagination({
  page,
  total,
  totalPages,
  onPageChange,
}: {
  page: number;
  total: number;
  totalPages: number;
  onPageChange: (page: number) => void;
}) {
  if (total === 0) return null;
  return (
    <div className="flex items-center justify-between pt-2">
      <span className="text-sm text-muted-foreground">
        共 {total} 条 · 第 {page}/{totalPages} 页
      </span>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
          上一页
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          下一页
        </Button>
      </div>
    </div>
  );
}

/** 执行记录：验证结果三态（true/false/null）单独标注，避免 false 被当成缺失 */
function VerificationBadge({ value }: { value: boolean | null }) {
  if (value === true) return <Badge variant="secondary">通过</Badge>;
  if (value === false) return <Badge variant="destructive">未通过</Badge>;
  return <span className="text-xs text-muted-foreground">—</span>;
}

function ExecutionRecordsCard() {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ['personal', 'execution-records', page],
    queryFn: () => listExecutionRecords({ page, page_size: PAGE_SIZE }),
  });

  const items: ExecutionRecordOut[] = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">执行记录</CardTitle>
        <CardDescription>按时间倒序展示 Agent 工具调用轨迹</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {query.isPending ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)
        ) : query.isError ? (
          <ErrorState message={getErrorMessage(query.error)} onRetry={() => void query.refetch()} />
        ) : items.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">暂无执行记录</p>
        ) : (
          <>
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>步骤</TableHead>
                    <TableHead>Agent</TableHead>
                    <TableHead>工具 / 动作</TableHead>
                    <TableHead>状态</TableHead>
                    <TableHead>验证</TableHead>
                    <TableHead>耗时</TableHead>
                    <TableHead>时间</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((record) => (
                    <TableRow key={record.id}>
                      <TableCell className="text-xs">#{record.step_index}</TableCell>
                      <TableCell className="text-xs">{record.agent_key}</TableCell>
                      <TableCell className="text-xs">
                        <span className="block">{record.tool_name ?? '—'}</span>
                        <span className="text-muted-foreground">{record.action_type}</span>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline">{record.status}</Badge>
                      </TableCell>
                      <TableCell>
                        <VerificationBadge value={record.verification_passed} />
                      </TableCell>
                      <TableCell className="text-xs">{record.duration_ms} ms</TableCell>
                      <TableCell className="text-xs text-muted-foreground">
                        {formatDateTime(record.created_at)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
            <Pagination
              page={page}
              total={total}
              totalPages={totalPages}
              onPageChange={setPage}
            />
          </>
        )}
      </CardContent>
    </Card>
  );
}

export default function PersonalTasksPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const [statusFilter, setStatusFilter] = useState('ALL');
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<TaskOut | null>(null);

  const listQuery = useQuery({
    queryKey: ['personal', 'tasks', page, statusFilter],
    queryFn: () =>
      listTasks({
        page,
        page_size: PAGE_SIZE,
        status: statusFilter === 'ALL' ? undefined : (statusFilter as TaskStatus),
      }),
  });

  const detailQuery = useQuery({
    queryKey: ['personal', 'task', selectedId],
    queryFn: () => getTask(selectedId as string),
    enabled: selectedId !== null,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['personal', 'tasks'] });
    void queryClient.invalidateQueries({ queryKey: ['personal', 'task'] });
    void queryClient.invalidateQueries({ queryKey: ['personal', 'execution-records'] });
  };

  const confirmMutation = useMutation({
    mutationFn: (vars: { taskId: string; nonce: string }) => confirmTask(vars.taskId, vars.nonce),
    onSuccess: (result) => {
      toast({
        title: '任务已确认',
        description: result.message ?? `当前状态：${result.status}`,
      });
      invalidate();
    },
    onError: (err) => {
      toast({ title: '确认失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const cancelMutation = useMutation({
    mutationFn: (taskId: string) => cancelTask(taskId),
    onSuccess: () => {
      toast({ title: '任务已取消' });
      setCancelTarget(null);
      invalidate();
    },
    onError: (err) => {
      toast({ title: '取消失败', description: getErrorMessage(err), variant: 'destructive' });
      setCancelTarget(null);
    },
  });

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const detail = detailQuery.data;
  const nonce = detail?.confirmation?.nonce ?? null;
  const canConfirm = detail?.status === 'awaiting_confirmation' && nonce !== null;
  // 后端取消旁路只覆盖 pending / awaiting_confirmation，终态不可逆
  const canCancel = detail !== undefined && ['pending', 'awaiting_confirmation'].includes(detail.status);

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <h1 className="text-xl font-semibold">我的任务</h1>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <div className="space-y-1.5">
            <CardTitle className="text-base">任务列表</CardTitle>
            <CardDescription>需要你确认的动作会在详情中提供确认入口</CardDescription>
          </div>
          <Select
            value={statusFilter}
            onValueChange={(v) => {
              setStatusFilter(v);
              setPage(1);
            }}
          >
            <SelectTrigger className="w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {STATUS_FILTER_OPTIONS.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardHeader>
        <CardContent className="space-y-3">
          {listQuery.isPending ? (
            Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)
          ) : listQuery.isError ? (
            <ErrorState
              message={getErrorMessage(listQuery.error)}
              onRetry={() => void listQuery.refetch()}
            />
          ) : items.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">暂无任务</p>
          ) : (
            <>
              <div className="divide-y divide-border">
                {items.map((task) => (
                  <button
                    key={task.id}
                    type="button"
                    className="flex w-full flex-col gap-1 p-4 text-left transition-colors hover:bg-accent/50"
                    onClick={() => setSelectedId(task.id)}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge status={task.status} />
                      <Badge variant="outline">{task.task_category}</Badge>
                      {task.pending_action_type && (
                        <span className="text-xs text-muted-foreground">
                          待执行动作：{task.pending_action_type}
                        </span>
                      )}
                      <span className="ml-auto text-xs text-muted-foreground">
                        {formatDateTime(task.created_at)}
                      </span>
                    </div>
                    <span className="font-medium">{task.title}</span>
                    {task.description && (
                      <span className="line-clamp-2 text-sm text-muted-foreground">
                        {task.description}
                      </span>
                    )}
                    <span className="text-xs text-muted-foreground">
                      优先级 {task.priority} · 截止 {formatDateTime(task.due_at)}
                    </span>
                  </button>
                ))}
              </div>
              <Pagination page={page} total={total} totalPages={totalPages} onPageChange={setPage} />
            </>
          )}
        </CardContent>
      </Card>

      <ExecutionRecordsCard />

      <Dialog open={selectedId !== null} onOpenChange={(o) => !o && setSelectedId(null)}>
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>任务详情</DialogTitle>
            <DialogDescription>确认动作需要服务端下发的一次性 nonce</DialogDescription>
          </DialogHeader>

          {detailQuery.isPending ? (
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-6 w-full" />
              ))}
            </div>
          ) : detailQuery.isError ? (
            <ErrorState
              message={getErrorMessage(detailQuery.error)}
              onRetry={() => void detailQuery.refetch()}
            />
          ) : detail ? (
            <div className="space-y-4">
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={detail.status} />
                  <Badge variant="outline">{detail.task_category}</Badge>
                  <Badge variant="secondary">优先级 {detail.priority}</Badge>
                </div>
                <h3 className="text-base font-semibold">{detail.title}</h3>
                <p className="whitespace-pre-wrap text-sm text-muted-foreground">
                  {detail.description ?? '（无描述）'}
                </p>
              </div>

              <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <dt className="text-xs text-muted-foreground">计划开始</dt>
                  <dd className="text-sm">{formatDateTime(detail.planned_start_at)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">计划结束</dt>
                  <dd className="text-sm">{formatDateTime(detail.planned_end_at)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">截止时间</dt>
                  <dd className="text-sm">{formatDateTime(detail.due_at)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">执行时间</dt>
                  <dd className="text-sm">{formatDateTime(detail.executed_at)}</dd>
                </div>
              </dl>

              {detail.pending_action_type && (
                <div className="rounded-md border border-amber-500/60 bg-amber-500/10 p-3 text-sm">
                  <p className="font-medium">待确认动作：{detail.pending_action_type}</p>
                  <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words text-xs
                    text-muted-foreground">
                    {JSON.stringify(detail.pending_action_payload ?? {}, null, 2)}
                  </pre>
                  {!nonce && (
                    <p className="mt-1 text-xs text-amber-700 dark:text-amber-200">
                      服务端未下发确认 nonce，当前无法确认，请刷新任务详情后重试。
                    </p>
                  )}
                </div>
              )}

              {detail.error_message && (
                <div className="flex gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm
                  text-destructive">
                  <AlertTriangle className="h-4 w-4 shrink-0 translate-y-0.5" />
                  <span>{detail.error_message}</span>
                </div>
              )}

              {detail.result_payload && (
                <div className="rounded-md bg-muted p-3 text-sm">
                  <p className="mb-1 text-xs font-medium text-muted-foreground">执行结果</p>
                  <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words text-xs">
                    {JSON.stringify(detail.result_payload, null, 2)}
                  </pre>
                </div>
              )}

              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <p className="text-sm font-medium">执行轨迹</p>
                  <span className="text-xs text-muted-foreground">
                    共 {detail.total_steps} 步，展示 {detail.trajectory.length} 步
                  </span>
                </div>
                {detail.trajectory_truncated && (
                  <div className="flex gap-2 rounded-md border border-amber-500/60 bg-amber-500/10 p-2 text-xs
                    text-amber-700 dark:text-amber-200">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span>
                      轨迹已截断，仅展示最近 {detail.trajectory.length} 步（共 {detail.total_steps} 步）
                    </span>
                  </div>
                )}
                {detail.trajectory.length === 0 ? (
                  <p className="py-4 text-center text-sm text-muted-foreground">暂无轨迹</p>
                ) : (
                  <ol className="space-y-2">
                    {detail.trajectory.map((step) => (
                      <li key={step.id} className="rounded-md border p-3 text-xs">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-muted-foreground">#{step.step_index}</span>
                          <Badge variant="outline">{step.agent_key}</Badge>
                          <span>{step.tool_name ?? step.action_type}</span>
                          <Badge variant="secondary">{step.status}</Badge>
                          <VerificationBadge value={step.verification_passed} />
                          <span className="ml-auto text-muted-foreground">{step.duration_ms} ms</span>
                        </div>
                        {step.error_code && (
                          <p className="mt-1 text-destructive">错误码：{step.error_code}</p>
                        )}
                        <p className="mt-1 text-muted-foreground">
                          {formatDateTime(step.created_at)}
                        </p>
                      </li>
                    ))}
                  </ol>
                )}
              </div>

              <div className="flex flex-wrap justify-end gap-2 border-t pt-3">
                <Button
                  variant="outline"
                  disabled={!canCancel || cancelMutation.isPending}
                  onClick={() => setCancelTarget(detail)}
                >
                  取消任务
                </Button>
                <Button
                  disabled={!canConfirm || confirmMutation.isPending}
                  onClick={() => {
                    if (!nonce) return;
                    confirmMutation.mutate({ taskId: detail.id, nonce });
                  }}
                >
                  <RefreshCw className="h-4 w-4 shrink-0" />
                  {confirmMutation.isPending ? '确认中…' : '确认执行'}
                </Button>
              </div>
            </div>
          ) : (
            <p className="py-8 text-center text-sm text-muted-foreground">任务不存在</p>
          )}
        </DialogContent>
      </Dialog>

      <Dialog
        open={cancelTarget !== null}
        onOpenChange={(o) => !o && !cancelMutation.isPending && setCancelTarget(null)}
      >
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>取消任务</DialogTitle>
            <DialogDescription>
              确认取消「{cancelTarget?.title}」？已产生的执行记录会保留。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={cancelMutation.isPending}
              onClick={() => setCancelTarget(null)}
            >
              返回
            </Button>
            <Button
              variant="destructive"
              disabled={cancelMutation.isPending}
              onClick={() => {
                if (cancelTarget) cancelMutation.mutate(cancelTarget.id);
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