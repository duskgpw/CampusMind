import { useEffect, useState, type ChangeEvent, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  listAssignedRequests,
  listMyRequests,
  processRequest,
  submitRequest,
  type TicketProcessPayload,
  type TicketProcessStatus,
  type TicketSubmitPayload,
} from '@/api/tickets';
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
import { Textarea } from '@/components/ui/textarea';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useToast } from '@/components/ui/toast';
import { useTenantConfig } from '@/hooks/useTenantConfig';
import { useAuthStore } from '@/stores/authStore';
import type { RequestStatus, ServiceRequest } from '@/types';

const PAGE_SIZE = 10;

const STATUS_META: Record<
  RequestStatus,
  { label: string; variant: 'default' | 'secondary' | 'destructive'; className?: string }
> = {
  PENDING: { label: '待处理', variant: 'secondary' },
  IN_PROGRESS: { label: '处理中', variant: 'default' },
  COMPLETED: {
    label: '已完成',
    variant: 'default',
    className: 'bg-emerald-600 text-white hover:bg-emerald-600',
  },
  REJECTED: { label: '已驳回', variant: 'destructive' },
};

function StatusBadge({ status }: { status: RequestStatus }) {
  const meta = STATUS_META[status];
  return (
    <Badge variant={meta.variant} className={meta.className}>
      {meta.label}
    </Badge>
  );
}

function formatDateTime(value: string): string {
  return new Date(value).toLocaleString('zh-CN', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const STATUS_FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: 'ALL', label: '全部状态' },
  { value: 'PENDING', label: '待处理' },
  { value: 'IN_PROGRESS', label: '处理中' },
  { value: 'COMPLETED', label: '已完成' },
  { value: 'REJECTED', label: '已驳回' },
];

function StatusFilter({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <Select
      value={value}
      onValueChange={(v) => {
        onChange(v);
      }}
    >
      <SelectTrigger className="w-32">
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

function SubmitFormCard() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [form, setForm] = useState({ category: '', title: '', description: '', contact_info: '' });

  const setField =
    (key: keyof typeof form) => (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setForm((f) => ({ ...f, [key]: e.target.value }));

  const submitMutation = useMutation({
    mutationFn: (payload: TicketSubmitPayload) => submitRequest(payload),
    onSuccess: () => {
      toast({ title: '提交成功', description: '请求已提交，请耐心等待处理' });
      setForm({ category: '', title: '', description: '', contact_info: '' });
      void queryClient.invalidateQueries({ queryKey: ['service-requests'] });
    },
    onError: (err) => {
      toast({ title: '提交失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const canSubmit =
    form.category.trim() !== '' && form.title.trim() !== '' && form.description.trim() !== '';

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    submitMutation.mutate({
      category: form.category.trim(),
      title: form.title.trim(),
      description: form.description.trim(),
      ...(form.contact_info.trim() ? { contact_info: form.contact_info.trim() } : {}),
    });
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">提交新请求</CardTitle>
        <CardDescription>提交后由相关部门指派专人跟进处理</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={handleSubmit}>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="ticket-category">事项分类 *</Label>
              <Input
                id="ticket-category"
                value={form.category}
                onChange={setField('category')}
                placeholder="如：后勤维修 / 财务报销 / 学籍证明"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ticket-title">标题 *</Label>
              <Input
                id="ticket-title"
                value={form.title}
                onChange={setField('title')}
                placeholder="简要描述你的请求"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="ticket-description">问题描述 *</Label>
            <Textarea
              id="ticket-description"
              rows={4}
              value={form.description}
              onChange={setField('description')}
              placeholder="请尽量详细描述事项背景、期望结果等"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="ticket-contact">联系方式（可选）</Label>
            <Input
              id="ticket-contact"
              value={form.contact_info}
              onChange={setField('contact_info')}
              placeholder="电话 / 微信 / 邮箱"
            />
          </div>
          <div>
            <Button type="submit" disabled={submitMutation.isPending || !canSubmit}>
              提交请求
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function ResolutionNote({ note }: { note: string }) {
  return (
    <div className="rounded-md bg-muted p-3 text-sm">
      <p className="mb-1 text-xs font-medium text-muted-foreground">处理结果说明</p>
      <p className="whitespace-pre-wrap">{note}</p>
    </div>
  );
}

function MyRequestsTab() {
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [page, setPage] = useState(1);

  const listQuery = useQuery({
    queryKey: ['service-requests', 'my', 'list', page, statusFilter],
    queryFn: () =>
      listMyRequests({
        page,
        page_size: PAGE_SIZE,
        status: statusFilter === 'ALL' ? undefined : (statusFilter as RequestStatus),
      }),
  });

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-4">
      <SubmitFormCard />

      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <CardTitle className="text-base">我的请求进度</CardTitle>
          <StatusFilter
            value={statusFilter}
            onChange={(v) => {
              setStatusFilter(v);
              setPage(1);
            }}
          />
        </CardHeader>
        <CardContent className="space-y-3">
          {listQuery.isPending ? (
            Array.from({ length: 3 }).map((_, i) => (
              <SkeletonBlock key={i} />
            ))
          ) : listQuery.isError ? (
            <div className="space-y-2 py-8 text-center text-sm text-muted-foreground">
              <p>{getErrorMessage(listQuery.error)}</p>
              <Button variant="outline" size="sm" onClick={() => void listQuery.refetch()}>
                重试
              </Button>
            </div>
          ) : items.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">
              还没有提交过服务请求
            </p>
          ) : (
            <>
              {items.map((r) => (
                <div key={r.id} className="space-y-2 rounded-lg border p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-muted-foreground">{r.request_no}</span>
                    <StatusBadge status={r.status} />
                    <Badge variant="outline">{r.category}</Badge>
                    <span className="ml-auto text-xs text-muted-foreground">
                      {formatDateTime(r.created_at)}
                    </span>
                  </div>
                  <p className="font-medium">{r.title}</p>
                  <p className="line-clamp-3 whitespace-pre-wrap text-sm text-muted-foreground">
                    {r.description}
                  </p>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                    {r.assignee_name && <span>处理人：{r.assignee_name}</span>}
                    {r.resolved_at && <span>完结时间：{formatDateTime(r.resolved_at)}</span>}
                  </div>
                  {r.resolution_note && <ResolutionNote note={r.resolution_note} />}
                </div>
              ))}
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
    </div>
  );
}

function SkeletonBlock() {
  return <div className="h-24 w-full animate-pulse rounded-lg bg-muted" />;
}

function ProcessDialog({
  request,
  pending,
  onOpenChange,
  onSubmit,
}: {
  request: ServiceRequest | null;
  pending: boolean;
  onOpenChange: () => void;
  onSubmit: (payload: TicketProcessPayload) => void;
}) {
  const [status, setStatus] = useState<TicketProcessStatus>('IN_PROGRESS');
  const [note, setNote] = useState('');

  // 切换目标请求或重新打开时重置表单
  useEffect(() => {
    if (request) {
      setStatus('IN_PROGRESS');
      setNote(request.resolution_note ?? '');
    }
  }, [request]);

  // 已完成 / 已驳回时 resolution_note 必填（API_SPECIFICATION.md §6）
  const noteRequired = status === 'COMPLETED' || status === 'REJECTED';
  const canSubmit = !noteRequired || note.trim() !== '';

  return (
    <Dialog open={request !== null} onOpenChange={(o) => !o && onOpenChange()}>
      <DialogContent className="sm:max-w-lg">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!canSubmit) return;
            onSubmit({ status, resolution_note: note.trim() });
          }}
        >
          <DialogHeader>
            <DialogTitle>填写处理结果</DialogTitle>
            <DialogDescription>
              {request?.request_no} · {request?.title}
            </DialogDescription>
          </DialogHeader>
          {request && (
            <div className="max-h-32 space-y-1 overflow-y-auto rounded-md bg-muted p-3 text-sm">
              <p className="whitespace-pre-wrap">{request.description}</p>
              {request.contact_info && (
                <p className="text-xs text-muted-foreground">联系方式：{request.contact_info}</p>
              )}
            </div>
          )}
          <div className="space-y-1.5">
            <Label>处理状态</Label>
            <Select
              value={status}
              onValueChange={(v) => setStatus(v as TicketProcessStatus)}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="IN_PROGRESS">处理中（受理并跟进）</SelectItem>
                <SelectItem value="COMPLETED">已完成</SelectItem>
                <SelectItem value="REJECTED">已驳回</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label>处理结果说明{noteRequired ? ' *' : ''}</Label>
            <Textarea
              rows={4}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder={
                noteRequired ? '标记为已完成 / 已驳回时必填' : '选填，可描述当前处理进展'
              }
            />
            {noteRequired && note.trim() === '' && (
              <p className="text-xs text-destructive">
                标记为已完成或已驳回时必须填写处理结果说明
              </p>
            )}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={pending} onClick={onOpenChange}>
              取消
            </Button>
            <Button type="submit" disabled={pending || !canSubmit}>
              提交
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AssignedTab() {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [page, setPage] = useState(1);
  const [processing, setProcessing] = useState<ServiceRequest | null>(null);

  const listQuery = useQuery({
    queryKey: ['service-requests', 'assigned', 'list', page, statusFilter],
    queryFn: () =>
      listAssignedRequests({
        page,
        page_size: PAGE_SIZE,
        status: statusFilter === 'ALL' ? undefined : (statusFilter as RequestStatus),
      }),
  });

  const processMutation = useMutation({
    mutationFn: ({ requestId, payload }: { requestId: string; payload: TicketProcessPayload }) =>
      processRequest(requestId, payload),
    onSuccess: () => {
      toast({ title: '处理结果已提交' });
      setProcessing(null);
      void queryClient.invalidateQueries({ queryKey: ['service-requests'] });
    },
    onError: (err) => {
      toast({ title: '提交失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <CardTitle className="text-base">待我处理</CardTitle>
          <StatusFilter
            value={statusFilter}
            onChange={(v) => {
              setStatusFilter(v);
              setPage(1);
            }}
          />
        </CardHeader>
        <CardContent className="space-y-3">
          {listQuery.isPending ? (
            Array.from({ length: 3 }).map((_, i) => <SkeletonBlock key={i} />)
          ) : listQuery.isError ? (
            <div className="space-y-2 py-8 text-center text-sm text-muted-foreground">
              <p>{getErrorMessage(listQuery.error)}</p>
              <Button variant="outline" size="sm" onClick={() => void listQuery.refetch()}>
                重试
              </Button>
            </div>
          ) : items.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">
              暂无指派给你的服务请求
            </p>
          ) : (
            <>
              {items.map((r) => {
                const actionable = r.status === 'PENDING' || r.status === 'IN_PROGRESS';
                return (
                  <div key={r.id} className="space-y-2 rounded-lg border p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-muted-foreground">{r.request_no}</span>
                      <StatusBadge status={r.status} />
                      <Badge variant="outline">{r.category}</Badge>
                      <span className="ml-auto text-xs text-muted-foreground">
                        {formatDateTime(r.created_at)}
                      </span>
                    </div>
                    <p className="font-medium">{r.title}</p>
                    <p className="whitespace-pre-wrap text-sm text-muted-foreground">
                      {r.description}
                    </p>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                        {r.requester_name && <span>提交人：{r.requester_name}</span>}
                        {r.contact_info && <span>联系方式：{r.contact_info}</span>}
                        {r.assigned_at && <span>指派时间：{formatDateTime(r.assigned_at)}</span>}
                      </div>
                      {actionable && (
                        <Button size="sm" onClick={() => setProcessing(r)}>
                          填写处理结果
                        </Button>
                      )}
                    </div>
                    {r.resolution_note && <ResolutionNote note={r.resolution_note} />}
                  </div>
                );
              })}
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

      <ProcessDialog
        request={processing}
        pending={processMutation.isPending}
        onOpenChange={() => setProcessing(null)}
        onSubmit={(payload) => {
          if (processing) processMutation.mutate({ requestId: processing.id, payload });
        }}
      />
    </div>
  );
}

export default function ServiceRequestsPage() {
  const user = useAuthStore((s) => s.user);
  const { tenant } = useTenantConfig();
  const isStaff = user?.role === 'TEACHER' || user?.role === 'ADMIN';

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <h1 className="text-xl font-semibold">服务请求</h1>

      {/* 免责横幅：提交页必须展示 ticket_disclaimer（API_SPECIFICATION.md §6） */}
      {tenant?.ticket_disclaimer && (
        <div className="flex gap-2 rounded-md border border-amber-500/60 bg-amber-500/10 p-3 text-sm leading-relaxed text-amber-900 dark:border-amber-400/40 dark:text-amber-100">
          <AlertTriangle className="h-4 w-4 shrink-0 translate-y-0.5" />
          <span>{tenant.ticket_disclaimer}</span>
        </div>
      )}

      {isStaff ? (
        <Tabs defaultValue="my">
          <TabsList>
            <TabsTrigger value="my">我的请求</TabsTrigger>
            <TabsTrigger value="assigned">待我处理</TabsTrigger>
          </TabsList>
          <TabsContent value="my" className="mt-4">
            <MyRequestsTab />
          </TabsContent>
          <TabsContent value="assigned" className="mt-4">
            <AssignedTab />
          </TabsContent>
        </Tabs>
      ) : (
        <MyRequestsTab />
      )}
    </div>
  );
}