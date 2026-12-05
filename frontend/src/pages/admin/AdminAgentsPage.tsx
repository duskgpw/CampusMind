import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bot,
  Loader2,
  Pencil,
  PlugZap,
  Plus,
  ScrollText,
  Trash2,
} from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  createAgent,
  deleteAgent,
  listAgentRuns,
  listAgents,
  testAgent,
  toggleAgent,
  updateAgent,
  type AgentOut,
  type AgentRunLogOut,
} from '@/api/adminAgents';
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Textarea } from '@/components/ui/textarea';
import { toast } from '@/components/ui/toast';

const RUN_PAGE_SIZE = 15;

/** 内置五类 Agent（is_builtin 兜底判定；后端以 is_builtin 为准） */
const BUILTIN_AGENT_KEYS = new Set(['master', 'campus_qa', 'academic', 'campus_life', 'service']);

const MODEL_TYPE_OPTIONS: { value: string; label: string }[] = [
  { value: 'CHAT', label: '对话模型(CHAT)' },
  { value: 'EMBEDDING', label: '向量模型(EMBEDDING)' },
];

const RUN_STATUS_LABEL: Record<string, string> = {
  SUCCESS: '成功',
  FAILED: '失败',
  PARTIAL: '部分完成',
};

const EXEC_MODE_LABEL: Record<string, string> = {
  SINGLE: '单 Agent',
  SEQUENTIAL: '顺序协作',
  PARALLEL: '并行协作',
};

function runStatusVariant(status: string): 'secondary' | 'destructive' | 'outline' {
  if (status === 'SUCCESS') return 'secondary';
  if (status === 'FAILED') return 'destructive';
  return 'outline';
}

function runStatusClass(status: string): string | undefined {
  return status === 'SUCCESS' ? 'bg-emerald-600 text-white hover:bg-emerald-600' : undefined;
}

function fmtDateTime(s: string | null | undefined): string {
  if (!s) return '-';
  const d = new Date(s);
  return isNaN(d.getTime()) ? s : d.toLocaleString('zh-CN', { hour12: false });
}

/** 逗号/中文逗号/换行分隔的文本 -> 去空数组 */
function parseList(text: string): string[] {
  return text
    .split(/[,，\n]/)
    .map((t) => t.trim())
    .filter(Boolean);
}

interface AgentFormState {
  agent_key: string;
  display_name: string;
  duty_prompt: string;
  supported_intents: string;
  tool_whitelist: string;
  model_type: string;
  sort_order: string;
}

const emptyForm: AgentFormState = {
  agent_key: '',
  display_name: '',
  duty_prompt: '',
  supported_intents: '',
  tool_whitelist: '',
  model_type: 'CHAT',
  sort_order: '0',
};

function toForm(a: AgentOut): AgentFormState {
  return {
    agent_key: a.agent_key,
    display_name: a.display_name,
    duty_prompt: a.duty_prompt,
    supported_intents: a.supported_intents.join(', '),
    tool_whitelist: a.tool_whitelist.join(', '),
    model_type: a.model_type || 'CHAT',
    sort_order: String(a.sort_order),
  };
}

function isBuiltin(a: AgentOut): boolean {
  return a.is_builtin || BUILTIN_AGENT_KEYS.has(a.agent_key);
}

export default function AdminAgentsPage() {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<'list' | 'runs'>('list');

  const listQuery = useQuery({ queryKey: ['agents'], queryFn: () => listAgents() });

  const [formDialog, setFormDialog] = useState<{ open: boolean; editing: AgentOut | null }>({
    open: false,
    editing: null,
  });
  const [form, setForm] = useState<AgentFormState>(emptyForm);
  const [saving, setSaving] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AgentOut | null>(null);
  const [deleting, setDeleting] = useState(false);

  // 运行日志（全局 agent-runs 分页）
  const [runsPage, setRunsPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState('');
  const [agentKeyFilter, setAgentKeyFilter] = useState('');
  const runsQuery = useQuery({
    queryKey: ['agent-runs', runsPage, statusFilter, agentKeyFilter],
    queryFn: () =>
      listAgentRuns({
        page: runsPage,
        page_size: RUN_PAGE_SIZE,
        status: statusFilter || undefined,
        agent_key: agentKeyFilter || undefined,
      }),
  });

  const agents = useMemo(
    () => [...(listQuery.data ?? [])].sort((a, b) => a.sort_order - b.sort_order),
    [listQuery.data],
  );

  // 列表加载失败：一次性 toast（getErrorMessage）
  const listError = listQuery.isError ? getErrorMessage(listQuery.error) : null;
  const notifiedErrorRef = useRef<string | null>(null);
  useEffect(() => {
    if (listError && notifiedErrorRef.current !== listError) {
      notifiedErrorRef.current = listError;
      toast({ variant: 'destructive', title: 'Agent 列表加载失败', description: listError });
    }
    if (!listError) notifiedErrorRef.current = null;
  }, [listError]);

  const openCreate = () => {
    setForm(emptyForm);
    setFormDialog({ open: true, editing: null });
  };

  const openEdit = (a: AgentOut) => {
    setForm(toForm(a));
    setFormDialog({ open: true, editing: a });
  };

  const submitForm = async (e: FormEvent) => {
    e.preventDefault();
    const editing = formDialog.editing;
    if (!editing && !form.agent_key.trim()) {
      toast({ variant: 'destructive', title: '请填写 Agent Key' });
      return;
    }
    if (!form.display_name.trim()) {
      toast({ variant: 'destructive', title: '请填写显示名称' });
      return;
    }
    if (!form.duty_prompt.trim()) {
      toast({ variant: 'destructive', title: '请填写职责提示词' });
      return;
    }
    const sortOrder = Number.isFinite(Number(form.sort_order)) ? Number(form.sort_order) : 0;
    const base = {
      display_name: form.display_name.trim(),
      duty_prompt: form.duty_prompt,
      supported_intents: parseList(form.supported_intents),
      tool_whitelist: parseList(form.tool_whitelist),
      model_type: form.model_type || 'CHAT',
      sort_order: sortOrder,
    };
    setSaving(true);
    try {
      if (editing) {
        await updateAgent(editing.id, base);
        toast({ title: 'Agent 已更新' });
      } else {
        await createAgent({ agent_key: form.agent_key.trim(), ...base });
        toast({ title: 'Agent 已创建' });
      }
      setFormDialog({ open: false, editing: null });
      queryClient.invalidateQueries({ queryKey: ['agents'] });
    } catch (err) {
      toast({
        variant: 'destructive',
        title: editing ? '更新失败' : '创建失败',
        description: getErrorMessage(err),
      });
    } finally {
      setSaving(false);
    }
  };

  const handleToggle = async (a: AgentOut, next: boolean) => {
    setTogglingId(a.id);
    try {
      await toggleAgent(a.id, next);
      toast({ title: next ? `已启用「${a.display_name}」` : `已禁用「${a.display_name}」` });
      queryClient.invalidateQueries({ queryKey: ['agents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '切换状态失败', description: getErrorMessage(err) });
    } finally {
      setTogglingId(null);
    }
  };

  const handleTest = async (a: AgentOut) => {
    setTestingId(a.id);
    try {
      const r = await testAgent(a.id);
      if (r.success) {
        toast({
          title: `连通正常 · ${r.latency_ms}ms`,
          description: r.message || `${a.display_name} 可正常调用`,
        });
      } else {
        toast({
          variant: 'destructive',
          title: '连通性测试失败',
          description: r.message || `延迟 ${r.latency_ms}ms,请检查模型配置与网络`,
        });
      }
    } catch (err) {
      toast({ variant: 'destructive', title: '测试失败', description: getErrorMessage(err) });
    } finally {
      setTestingId(null);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteAgent(deleteTarget.id);
      toast({ title: `已删除「${deleteTarget.display_name}」` });
      setDeleteTarget(null);
      queryClient.invalidateQueries({ queryKey: ['agents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '删除失败', description: getErrorMessage(err) });
    } finally {
      setDeleting(false);
    }
  };

  const viewAgentLogs = (a: AgentOut) => {
    setStatusFilter('');
    setAgentKeyFilter(a.agent_key);
    setRunsPage(1);
    setTab('runs');
  };

  const runs = runsQuery.data?.items ?? [];
  const runsTotal = runsQuery.data?.total ?? 0;
  const runsTotalPages = Math.max(1, Math.ceil(runsTotal / RUN_PAGE_SIZE));

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4 p-4 md:p-6">
      <div className="flex items-center gap-2">
        <Bot className="h-5 w-5 text-primary" />
        <div>
          <h1 className="text-lg font-semibold md:text-xl">Agent 管理</h1>
          <p className="text-sm text-muted-foreground">
            维护意图路由 Agent 的提示词/工具白名单/启停用,并查看多 Agent 执行日志。内置五类不可删除,master 不可禁用。
          </p>
        </div>
      </div>

      <Tabs value={tab} onValueChange={(v) => setTab(v as typeof tab)}>
        <TabsList>
          <TabsTrigger value="list" className="gap-1">
            <Bot className="h-4 w-4" />
            Agent 列表
          </TabsTrigger>
          <TabsTrigger value="runs" className="gap-1">
            <ScrollText className="h-4 w-4" />
            运行日志
          </TabsTrigger>
        </TabsList>

        {/* Agent 列表 */}
        <TabsContent value="list" className="mt-4 space-y-4">
          <div className="flex justify-end">
            <Button onClick={openCreate}>
              <Plus className="h-4 w-4" />
              新建 Agent
            </Button>
          </div>
          {listQuery.isPending ? (
            <Skeleton className="h-40 w-full rounded-lg" />
          ) : listQuery.isError ? (
            <Card>
              <CardContent className="py-8 text-center text-sm text-destructive">
                加载失败:{listError}
              </CardContent>
            </Card>
          ) : agents.length === 0 ? (
            <Card>
              <CardContent className="py-10 text-center text-sm text-muted-foreground">
                暂无 Agent 配置。请新建 Agent 或通过系统初始化命令写入内置五类。
              </CardContent>
            </Card>
          ) : (
            <div className="overflow-x-auto rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-12 text-center">排序</TableHead>
                    <TableHead>Agent</TableHead>
                    <TableHead>支持意图</TableHead>
                    <TableHead>工具白名单</TableHead>
                    <TableHead>模型</TableHead>
                    <TableHead className="w-24 text-center">启用</TableHead>
                    <TableHead className="text-right">操作</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {agents.map((a) => {
                    const builtin = isBuiltin(a);
                    const isMaster = a.agent_key === 'master';
                    const toggling = togglingId === a.id;
                    return (
                      <TableRow key={a.id}>
                        <TableCell className="text-center text-xs text-muted-foreground">
                          {a.sort_order}
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-col gap-0.5">
                            <span className="flex items-center gap-1.5 text-sm font-medium">
                              {a.display_name}
                              {builtin && (
                                <Badge variant="outline" className="h-4 shrink-0 whitespace-nowrap px-1.5 text-[10px]">
                                  内置
                                </Badge>
                              )}
                            </span>
                            <span className="font-mono text-xs text-muted-foreground">
                              {a.agent_key}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell>
                          <div className="flex max-w-52 flex-wrap gap-1">
                            {a.supported_intents.length === 0 ? (
                              <span className="text-xs text-muted-foreground">-</span>
                            ) : (
                              a.supported_intents.map((it) => (
                                <Badge key={it} variant="secondary" className="h-4 px-1.5 text-[10px]">
                                  {it}
                                </Badge>
                              ))
                            )}
                          </div>
                        </TableCell>
                        <TableCell
                          className="max-w-40 truncate text-xs text-muted-foreground"
                          title={a.tool_whitelist.join(', ')}
                        >
                          {a.tool_whitelist.length ? a.tool_whitelist.join(', ') : '-'}
                        </TableCell>
                        <TableCell className="text-xs">{a.model_type}</TableCell>
                        <TableCell className="text-center">
                          <Switch
                            checked={a.enabled}
                            disabled={toggling || isMaster}
                            onCheckedChange={(v) => void handleToggle(a, v)}
                            title={
                              isMaster
                                ? 'master Agent 不可禁用'
                                : a.enabled
                                  ? '点击禁用(对话调度将跳过)'
                                  : '点击启用'
                            }
                          />
                        </TableCell>
                        <TableCell>
                          <div className="flex justify-end gap-1">
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => void handleTest(a)}
                              disabled={testingId === a.id}
                            >
                              {testingId === a.id ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <PlugZap className="h-3.5 w-3.5" />
                              )}
                              测试
                            </Button>
                            <Button size="sm" variant="outline" onClick={() => openEdit(a)}>
                              <Pencil className="h-3.5 w-3.5" />
                              编辑
                            </Button>
                            <Button size="sm" variant="ghost" onClick={() => viewAgentLogs(a)}>
                              <ScrollText className="h-3.5 w-3.5" />
                              日志
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              className="text-destructive hover:text-destructive"
                              disabled={builtin}
                              title={builtin ? '内置 Agent 不可删除,仅可禁用' : '删除 Agent'}
                              onClick={() => setDeleteTarget(a)}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              删除
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          )}
        </TabsContent>

        {/* 运行日志 */}
        <TabsContent value="runs" className="mt-4 space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Agent 执行日志</CardTitle>
              <CardDescription>
                只读记录每次编排的路由决策、参与 Agent、执行模式与耗时,结果摘要不含完整正文。
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <div className="w-40">
                  <Select
                    value={statusFilter || 'ALL'}
                    onValueChange={(v) => {
                      setStatusFilter(v === 'ALL' ? '' : v);
                      setRunsPage(1);
                    }}
                  >
                    <SelectTrigger>
                      <SelectValue placeholder="全部状态" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="ALL">全部状态</SelectItem>
                      <SelectItem value="SUCCESS">成功</SelectItem>
                      <SelectItem value="FAILED">失败</SelectItem>
                      <SelectItem value="PARTIAL">部分完成</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="w-52">
                  <Select
                    value={agentKeyFilter || 'ALL'}
                    onValueChange={(v) => {
                      setAgentKeyFilter(v === 'ALL' ? '' : v);
                      setRunsPage(1);
                    }}
                  >
                    <SelectTrigger>
                      <SelectValue placeholder="全部 Agent" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="ALL">全部 Agent</SelectItem>
                      {agents.map((a) => (
                        <SelectItem key={a.id} value={a.agent_key}>
                          {a.display_name}({a.agent_key})
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="overflow-x-auto rounded-lg border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>时间</TableHead>
                      <TableHead>状态</TableHead>
                      <TableHead>路由决策</TableHead>
                      <TableHead>参与 Agent</TableHead>
                      <TableHead>执行模式</TableHead>
                      <TableHead className="text-right">耗时</TableHead>
                      <TableHead>结果摘要</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {runsQuery.isPending ? (
                      Array.from({ length: 5 }).map((_, i) => (
                        <TableRow key={i}>
                          {Array.from({ length: 7 }).map((__, j) => (
                            <TableCell key={j}>
                              <Skeleton className="h-4 w-full" />
                            </TableCell>
                          ))}
                        </TableRow>
                      ))
                    ) : runsQuery.isError ? (
                      <TableRow>
                        <TableCell colSpan={7} className="py-8 text-center text-sm text-destructive">
                          日志加载失败:{getErrorMessage(runsQuery.error)}
                        </TableCell>
                      </TableRow>
                    ) : runs.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={7} className="py-10 text-center text-sm text-muted-foreground">
                          暂无执行日志
                        </TableCell>
                      </TableRow>
                    ) : (
                      runs.map((log: AgentRunLogOut) => (
                        <TableRow key={log.id}>
                          <TableCell className="whitespace-nowrap text-xs">
                            {fmtDateTime(log.created_at)}
                          </TableCell>
                          <TableCell>
                            <Badge
                              variant={runStatusVariant(log.status)}
                              className={runStatusClass(log.status)}
                            >
                              {RUN_STATUS_LABEL[log.status] ?? log.status}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-xs">{log.route_decision}</TableCell>
                          <TableCell className="max-w-48 truncate text-xs" title={log.agents_involved.join('、')}>
                            {log.agents_involved.join('、') || '-'}
                          </TableCell>
                          <TableCell className="text-xs">
                            {EXEC_MODE_LABEL[log.execution_mode] ?? log.execution_mode}
                          </TableCell>
                          <TableCell className="text-right text-xs">{log.duration_ms}ms</TableCell>
                          <TableCell
                            className="max-w-56 truncate text-xs text-muted-foreground"
                            title={log.result_summary ?? undefined}
                          >
                            {log.error_code ? `${log.error_code}` : log.result_summary ?? '-'}
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </div>

              <div className="flex items-center justify-between">
                <p className="text-xs text-muted-foreground">
                  共 {runsTotal} 条 · 第 {runsPage}/{runsTotalPages} 页
                </p>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={runsPage <= 1}
                    onClick={() => setRunsPage((p) => p - 1)}
                  >
                    上一页
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={runsPage >= runsTotalPages}
                    onClick={() => setRunsPage((p) => p + 1)}
                  >
                    下一页
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* 新建/编辑弹窗 */}
      <Dialog
        open={formDialog.open}
        onOpenChange={(o) => setFormDialog((d) => ({ ...d, open: o }))}
      >
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{formDialog.editing ? '编辑 Agent' : '新建 Agent'}</DialogTitle>
            <DialogDescription>
              内置 Agent 可编辑提示词/工具白名单/启停用,但不可删除;新建时 agent_key 租户内唯一。
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void submitForm(e)} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="ag-key">Agent Key {formDialog.editing ? '(不可改)' : '*'}</Label>
                <Input
                  id="ag-key"
                  value={form.agent_key}
                  onChange={(e) => setForm((f) => ({ ...f, agent_key: e.target.value }))}
                  maxLength={64}
                  placeholder="如:campus_qa"
                  disabled={!!formDialog.editing}
                  required={!formDialog.editing}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="ag-name">显示名称 *</Label>
                <Input
                  id="ag-name"
                  value={form.display_name}
                  onChange={(e) => setForm((f) => ({ ...f, display_name: e.target.value }))}
                  maxLength={100}
                  placeholder="如:校园知识问答"
                  required
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ag-prompt">职责提示词(duty_prompt) *</Label>
              <Textarea
                id="ag-prompt"
                value={form.duty_prompt}
                onChange={(e) => setForm((f) => ({ ...f, duty_prompt: e.target.value }))}
                rows={5}
                placeholder="描述该 Agent 的职责、检索范围与回答约束…"
                required
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="ag-intents">支持意图(逗号分隔)</Label>
                <Input
                  id="ag-intents"
                  value={form.supported_intents}
                  onChange={(e) => setForm((f) => ({ ...f, supported_intents: e.target.value }))}
                  placeholder="CAMPUS_RAG, ACADEMIC, CAMPUS_LIFE"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="ag-tools">工具白名单(逗号分隔)</Label>
                <Input
                  id="ag-tools"
                  value={form.tool_whitelist}
                  onChange={(e) => setForm((f) => ({ ...f, tool_whitelist: e.target.value }))}
                  placeholder="kb_search, guide_lookup"
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label>模型类型</Label>
                <Select
                  value={form.model_type}
                  onValueChange={(v) => setForm((f) => ({ ...f, model_type: v }))}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {MODEL_TYPE_OPTIONS.map((o) => (
                      <SelectItem key={o.value} value={o.value}>
                        {o.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="ag-sort">排序(sort_order)</Label>
                <Input
                  id="ag-sort"
                  type="number"
                  value={form.sort_order}
                  onChange={(e) => setForm((f) => ({ ...f, sort_order: e.target.value }))}
                />
              </div>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setFormDialog({ open: false, editing: null })}
              >
                取消
              </Button>
              <Button type="submit" disabled={saving}>
                {saving && <Loader2 className="h-4 w-4 animate-spin" />}
                {formDialog.editing ? '保存' : '创建'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 删除确认 */}
      <Dialog open={!!deleteTarget} onOpenChange={(o) => !o && setDeleteTarget(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>删除 Agent</DialogTitle>
            <DialogDescription>
              确定删除「{deleteTarget?.display_name}」吗?删除后该 Agent 不再参与对话调度,且不可恢复。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteTarget(null)}>
              取消
            </Button>
            <Button variant="destructive" onClick={() => void handleDelete()} disabled={deleting}>
              {deleting && <Loader2 className="h-4 w-4 animate-spin" />}
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}