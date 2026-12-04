// 管理后台 · 服务请求调度：全校请求总表、状态/处理人/关键词筛选、指派（活跃教师/管理员）、
// 详情抽屉内完结/驳回（resolution_note 必填）。端点契约：API_SPECIFICATION.md §6 / §7.3。
import { useCallback, useEffect, useState } from 'react';
import { ClipboardList, Search, UserPlus } from 'lucide-react';
import {
  assignServiceRequest,
  listAdminServiceRequests,
  listAssignableUsers,
  processServiceRequest,
} from '@/api/adminTickets';
import { getErrorMessage } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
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
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { Textarea } from '@/components/ui/textarea';
import { toast } from '@/components/ui/toast';
import type { RequestStatus, ServiceRequest, User } from '@/types';

const PAGE_SIZE = 10;

const STATUS_BADGE: Record<RequestStatus, { label: string; variant: 'default' | 'secondary' | 'destructive' | 'outline' }> = {
  PENDING: { label: '待处理', variant: 'secondary' },
  IN_PROGRESS: { label: '处理中', variant: 'default' },
  COMPLETED: { label: '已完成', variant: 'outline' },
  REJECTED: { label: '已驳回', variant: 'destructive' },
};

const STATUS_OPTIONS: { value: RequestStatus; label: string }[] = [
  { value: 'PENDING', label: '待处理' },
  { value: 'IN_PROGRESS', label: '处理中' },
  { value: 'COMPLETED', label: '已完成' },
  { value: 'REJECTED', label: '已驳回' },
];

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export default function AdminTicketsPage() {
  const [items, setItems] = useState<ServiceRequest[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);

  // 筛选条件（Select 的"全部"用哨兵值 ALL）
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [assigneeFilter, setAssigneeFilter] = useState<string>('ALL');
  const [keywordInput, setKeywordInput] = useState('');
  const [keyword, setKeyword] = useState('');

  // 指派候选人与指派对话框
  const [assignees, setAssignees] = useState<User[]>([]);
  const [assignTarget, setAssignTarget] = useState<ServiceRequest | null>(null);
  const [assignDialogOpen, setAssignDialogOpen] = useState(false);
  const [assigneeId, setAssigneeId] = useState('');
  const [assigning, setAssigning] = useState(false);

  // 详情 / 处理抽屉
  const [detail, setDetail] = useState<ServiceRequest | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [processStatus, setProcessStatus] = useState<'COMPLETED' | 'REJECTED'>('COMPLETED');
  const [processNote, setProcessNote] = useState('');
  const [processing, setProcessing] = useState(false);

  const load = useCallback(
    async (targetPage: number) => {
      setLoading(true);
      try {
        const data = await listAdminServiceRequests({
          page: targetPage,
          page_size: PAGE_SIZE,
          status: statusFilter === 'ALL' ? undefined : (statusFilter as RequestStatus),
          keyword: keyword || undefined,
          assignee_id: assigneeFilter === 'ALL' ? undefined : assigneeFilter,
        });
        setItems(data?.items ?? []);
        setTotal(data?.total ?? 0);
        setPage(data?.page ?? targetPage);
      } catch (err) {
        toast({ title: '加载失败', description: getErrorMessage(err), variant: 'destructive' });
      } finally {
        setLoading(false);
      }
    },
    [statusFilter, keyword, assigneeFilter],
  );

  // 筛选变化时回到第一页重新查询
  useEffect(() => {
    void load(1);
  }, [load]);

  useEffect(() => {
    listAssignableUsers()
      .then(setAssignees)
      .catch((err) => {
        toast({ title: '处理人列表加载失败', description: getErrorMessage(err), variant: 'destructive' });
      });
  }, []);

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const openAssign = (req: ServiceRequest) => {
    setAssignTarget(req);
    setAssigneeId('');
    setAssignDialogOpen(true);
  };

  const submitAssign = async () => {
    if (!assignTarget) return;
    if (!assigneeId) {
      toast({ title: '请选择处理人', variant: 'destructive' });
      return;
    }
    setAssigning(true);
    try {
      await assignServiceRequest(assignTarget.id, assigneeId);
      toast({ title: '指派成功', description: '请求已交给所选处理人跟进' });
      setAssignDialogOpen(false);
      await load(page);
    } catch (err) {
      toast({ title: '指派失败', description: getErrorMessage(err), variant: 'destructive' });
    } finally {
      setAssigning(false);
    }
  };

  const openDetail = (req: ServiceRequest) => {
    setDetail(req);
    setProcessStatus('COMPLETED');
    setProcessNote('');
    setDetailOpen(true);
  };

  const startProcessing = async () => {
    if (!detail) return;
    setProcessing(true);
    try {
      await processServiceRequest(detail.id, { status: 'IN_PROGRESS' });
      toast({ title: '已开始处理', description: '请求状态已推进为"处理中"' });
      setDetailOpen(false);
      await load(page);
    } catch (err) {
      toast({ title: '操作失败', description: getErrorMessage(err), variant: 'destructive' });
    } finally {
      setProcessing(false);
    }
  };

  const submitProcess = async () => {
    if (!detail) return;
    if (!processNote.trim()) {
      toast({
        title: '请填写处理结果说明',
        description: '标记为已完成或已驳回时，处理结果说明必填',
        variant: 'destructive',
      });
      return;
    }
    setProcessing(true);
    try {
      await processServiceRequest(detail.id, {
        status: processStatus,
        resolution_note: processNote.trim(),
      });
      toast({ title: processStatus === 'COMPLETED' ? '请求已完结' : '请求已驳回' });
      setDetailOpen(false);
      await load(page);
    } catch (err) {
      toast({ title: '操作失败', description: getErrorMessage(err), variant: 'destructive' });
    } finally {
      setProcessing(false);
    }
  };

  const adminCandidates = assignees.filter((u) => u.role === 'ADMIN');
  const teacherCandidates = assignees.filter((u) => u.role === 'TEACHER');
  const canProcess = detail?.status === 'PENDING' || detail?.status === 'IN_PROGRESS';

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4 p-4 md:p-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-semibold">
          <ClipboardList className="h-5 w-5" />
          服务请求调度
        </h1>
        <p className="text-sm text-muted-foreground">
          查看全校服务请求，指派教师/管理员处理，或在抽屉中完结、驳回请求。
        </p>
      </div>

      {/* 筛选区 */}
      <div className="flex flex-wrap items-center gap-2 rounded-md border p-3">
        <Select value={statusFilter} onValueChange={setStatusFilter}>
          <SelectTrigger className="w-36">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">全部状态</SelectItem>
            {STATUS_OPTIONS.map((opt) => (
              <SelectItem key={opt.value} value={opt.value}>
                {opt.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={assigneeFilter} onValueChange={setAssigneeFilter}>
          <SelectTrigger className="w-44">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">全部处理人</SelectItem>
            {adminCandidates.length > 0 && (
              <SelectGroup>
                <SelectLabel>管理员</SelectLabel>
                {adminCandidates.map((u) => (
                  <SelectItem key={u.id} value={u.id}>
                    {u.display_name}
                  </SelectItem>
                ))}
              </SelectGroup>
            )}
            {teacherCandidates.length > 0 && (
              <SelectGroup>
                <SelectLabel>教师</SelectLabel>
                {teacherCandidates.map((u) => (
                  <SelectItem key={u.id} value={u.id}>
                    {u.display_name}
                  </SelectItem>
                ))}
              </SelectGroup>
            )}
          </SelectContent>
        </Select>
        <div className="flex min-w-[240px] flex-1 items-center gap-2">
          <Input
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') setKeyword(keywordInput.trim());
            }}
            placeholder="搜索标题 / 描述 / 请求编号"
          />
          <Button variant="outline" onClick={() => setKeyword(keywordInput.trim())}>
            <Search />
            搜索
          </Button>
        </div>
      </div>

      {/* 请求总表 */}
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>请求编号</TableHead>
              <TableHead>标题</TableHead>
              <TableHead>分类</TableHead>
              <TableHead>提交人</TableHead>
              <TableHead>处理人</TableHead>
              <TableHead>状态</TableHead>
              <TableHead>提交时间</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              <TableRow>
                <TableCell colSpan={8} className="py-10 text-center text-muted-foreground">
                  加载中…
                </TableCell>
              </TableRow>
            ) : items.length === 0 ? (
              <TableRow>
                <TableCell colSpan={8} className="py-10 text-center text-muted-foreground">
                  暂无服务请求
                </TableCell>
              </TableRow>
            ) : (
              items.map((req) => (
                <TableRow key={req.id}>
                  <TableCell className="whitespace-nowrap font-mono text-xs">
                    {req.request_no}
                  </TableCell>
                  <TableCell className="max-w-[240px] truncate" title={req.title}>
                    {req.title}
                  </TableCell>
                  <TableCell>{req.category}</TableCell>
                  <TableCell>{req.requester_name ?? '—'}</TableCell>
                  <TableCell>{req.assignee_name ?? '—'}</TableCell>
                  <TableCell>
                    <Badge variant={STATUS_BADGE[req.status].variant}>
                      {STATUS_BADGE[req.status].label}
                    </Badge>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {formatDateTime(req.created_at)}
                  </TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-1">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => openAssign(req)}
                        disabled={req.status === 'COMPLETED' || req.status === 'REJECTED'}
                      >
                        <UserPlus />
                        {req.assignee_name ? '改派' : '指派'}
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => openDetail(req)}>
                        处理
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
        <div className="flex items-center justify-between border-t px-4 py-3 text-sm text-muted-foreground">
          <span>
            共 {total} 条 · 第 {page} / {pageCount} 页
          </span>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1 || loading}
              onClick={() => void load(page - 1)}
            >
              上一页
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= pageCount || loading}
              onClick={() => void load(page + 1)}
            >
              下一页
            </Button>
          </div>
        </div>
      </div>

      {/* 指派 / 改派对话框 */}
      <Dialog open={assignDialogOpen} onOpenChange={setAssignDialogOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{assignTarget?.assignee_name ? '改派服务请求' : '指派服务请求'}</DialogTitle>
            <DialogDescription>
              {assignTarget ? `为「${assignTarget.title}」（${assignTarget.request_no}）选择处理人。` : ''}
              {assignTarget?.status === 'PENDING' ? '指派后状态将自动推进为"处理中"。' : ''}
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5 py-2">
            <Label>处理人（活跃教师 / 管理员）</Label>
            <Select value={assigneeId} onValueChange={setAssigneeId}>
              <SelectTrigger>
                <SelectValue placeholder="选择处理人" />
              </SelectTrigger>
              <SelectContent>
                {adminCandidates.length > 0 && (
                  <SelectGroup>
                    <SelectLabel>管理员</SelectLabel>
                    {adminCandidates.map((u) => (
                      <SelectItem key={u.id} value={u.id}>
                        {u.display_name}（{u.email}）
                      </SelectItem>
                    ))}
                  </SelectGroup>
                )}
                {teacherCandidates.length > 0 && (
                  <SelectGroup>
                    <SelectLabel>教师</SelectLabel>
                    {teacherCandidates.map((u) => (
                      <SelectItem key={u.id} value={u.id}>
                        {u.display_name}（{u.email}）
                      </SelectItem>
                    ))}
                  </SelectGroup>
                )}
              </SelectContent>
            </Select>
            {assignees.length === 0 && (
              <p className="text-sm text-muted-foreground">暂无可指派的活跃教师或管理员</p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAssignDialogOpen(false)} disabled={assigning}>
              取消
            </Button>
            <Button onClick={submitAssign} disabled={assigning}>
              {assigning ? '指派中…' : '确认指派'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 详情 / 处理抽屉 */}
      <Sheet open={detailOpen} onOpenChange={setDetailOpen}>
        <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
          <SheetHeader>
            <SheetTitle className="flex flex-wrap items-center gap-2 pr-8">
              <span className="truncate">{detail?.title}</span>
              {detail && (
                <Badge variant={STATUS_BADGE[detail.status].variant}>
                  {STATUS_BADGE[detail.status].label}
                </Badge>
              )}
            </SheetTitle>
            <SheetDescription>请求编号：{detail?.request_no}</SheetDescription>
          </SheetHeader>
          {detail && (
            <div className="grid gap-4 py-4">
              <dl className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <dt className="text-muted-foreground">分类</dt>
                  <dd>{detail.category}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">提交人</dt>
                  <dd>{detail.requester_name ?? '—'}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">联系方式</dt>
                  <dd className="break-all">{detail.contact_info ?? '—'}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">处理人</dt>
                  <dd>{detail.assignee_name ?? '未指派'}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">提交时间</dt>
                  <dd>{formatDateTime(detail.created_at)}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">最近更新</dt>
                  <dd>{formatDateTime(detail.updated_at)}</dd>
                </div>
              </dl>
              <div className="grid gap-1.5">
                <Label>问题描述</Label>
                <p className="whitespace-pre-wrap rounded-md border bg-muted/40 p-3 text-sm">
                  {detail.description}
                </p>
              </div>
              {detail.resolution_note && (
                <div className="grid gap-1.5">
                  <Label>处理结果说明</Label>
                  <p className="whitespace-pre-wrap rounded-md border p-3 text-sm">
                    {detail.resolution_note}
                  </p>
                </div>
              )}
              {canProcess && (
                <div className="space-y-3 rounded-md border p-4">
                  <p className="text-sm font-medium">处理操作</p>
                  {detail.status === 'PENDING' && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={startProcessing}
                      disabled={processing}
                    >
                      开始处理（推进为"处理中"）
                    </Button>
                  )}
                  <div className="grid gap-1.5">
                    <Label>处理结论</Label>
                    <Select
                      value={processStatus}
                      onValueChange={(v) => setProcessStatus(v as 'COMPLETED' | 'REJECTED')}
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="COMPLETED">完结（已完成）</SelectItem>
                        <SelectItem value="REJECTED">驳回（不予受理）</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="grid gap-1.5">
                    <Label>处理结果说明（必填）</Label>
                    <Textarea
                      rows={4}
                      value={processNote}
                      onChange={(e) => setProcessNote(e.target.value)}
                      placeholder="向提交人说明处理依据、办理结果或驳回原因…"
                    />
                  </div>
                  <Button onClick={submitProcess} disabled={processing}>
                    {processing ? '提交中…' : processStatus === 'COMPLETED' ? '确认完结' : '确认驳回'}
                  </Button>
                </div>
              )}
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  );
}