import { useEffect, useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bot,
  Coins,
  Gauge,
  Loader2,
  PlugZap,
  Plus,
  ScrollText,
  Trash2,
} from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  createAiModel,
  deleteAiModel,
  getQuotaPolicies,
  listAiModels,
  listUsageLogs,
  testAiModel,
  updateAiModel,
  updateQuotaPolicies,
  type AiModelConfig,
  type AiModelType,
  type PriorityRole,
} from '@/api/adminAi';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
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
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { toast } from '@/components/ui/toast';

const PAGE_SIZE = 15;

const MODEL_TYPE_LABEL: Record<AiModelType, string> = {
  CHAT: '对话模型',
  EMBEDDING: '向量模型',
};

const PRIORITY_LABEL: Record<PriorityRole, string> = {
  PRIMARY: '主模型',
  BACKUP: '备用',
  DISABLED: '停用',
};

const PRIORITY_VARIANT: Record<PriorityRole, 'default' | 'secondary' | 'outline'> = {
  PRIMARY: 'default',
  BACKUP: 'secondary',
  DISABLED: 'outline',
};

const USAGE_TYPE_LABEL: Record<string, string> = {
  CHAT: '对话',
  INTENT_ROUTER: '意图路由',
  EMBEDDING: '向量化',
};

function fmtDateTime(s: string | null | undefined): string {
  if (!s) return '-';
  const d = new Date(s);
  return isNaN(d.getTime()) ? s : d.toLocaleString('zh-CN', { hour12: false });
}

interface ModelFormState {
  name: string;
  model_type: AiModelType;
  provider: string;
  base_url: string;
  model_name: string;
  api_key: string;
  priority_role: PriorityRole;
  temperature: string;
  max_tokens: string;
  timeout_seconds: string;
  input_price_per_1k: string;
  output_price_per_1k: string;
}

const emptyModelForm: ModelFormState = {
  name: '',
  model_type: 'CHAT',
  provider: 'openai_compatible',
  base_url: '',
  model_name: '',
  api_key: '',
  priority_role: 'DISABLED',
  temperature: '0.3',
  max_tokens: '2048',
  timeout_seconds: '30',
  input_price_per_1k: '0',
  output_price_per_1k: '0',
};

function toModelForm(m: AiModelConfig): ModelFormState {
  return {
    name: m.name,
    model_type: m.model_type,
    provider: m.provider,
    base_url: m.base_url,
    model_name: m.model_name,
    api_key: '',
    priority_role: m.priority_role,
    temperature: String(m.temperature),
    max_tokens: String(m.max_tokens),
    timeout_seconds: String(m.timeout_seconds),
    input_price_per_1k: String(m.input_price_per_1k),
    output_price_per_1k: String(m.output_price_per_1k),
  };
}

interface PolicyFormState {
  daily_request_limit: string;
  rate_limit_per_minute: string;
  max_input_chars: string;
}

export default function AdminModelsQuotasPage() {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<'models' | 'policies' | 'usage'>('models');

  // ---- 模型配置 ----
  const { data: models, isPending: modelsLoading } = useQuery({
    queryKey: ['ai-models'],
    queryFn: listAiModels,
  });
  const [modelDialog, setModelDialog] = useState<{ open: boolean; editing: AiModelConfig | null }>({
    open: false,
    editing: null,
  });
  const [modelForm, setModelForm] = useState<ModelFormState>(emptyModelForm);
  const [savingModel, setSavingModel] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [modelDeleteTarget, setModelDeleteTarget] = useState<AiModelConfig | null>(null);

  // ---- 配额策略 ----
  const { data: policies, isPending: policiesLoading } = useQuery({
    queryKey: ['quota-policies'],
    queryFn: getQuotaPolicies,
  });
  const [policyForm, setPolicyForm] = useState<Record<string, PolicyFormState>>({});
  const [savingPolicies, setSavingPolicies] = useState(false);

  useEffect(() => {
    if (!policies) return;
    setPolicyForm(
      Object.fromEntries(
        policies.map((p) => [
          p.role,
          {
            daily_request_limit: String(p.daily_request_limit),
            rate_limit_per_minute: String(p.rate_limit_per_minute),
            max_input_chars: String(p.max_input_chars),
          },
        ]),
      ),
    );
  }, [policies]);

  // ---- 调用日志 ----
  const [usagePage, setUsagePage] = useState(1);
  const { data: usagePageData, isPending: usageLoading } = useQuery({
    queryKey: ['ai-usage', usagePage],
    queryFn: () => listUsageLogs({ page: usagePage, page_size: PAGE_SIZE }),
  });

  const openModelDialog = (editing: AiModelConfig | null) => {
    setModelForm(editing ? toModelForm(editing) : emptyModelForm);
    setModelDialog({ open: true, editing });
  };

  const submitModel = async (e: FormEvent) => {
    e.preventDefault();
    const editing = modelDialog.editing;
    if (!modelForm.name.trim() || !modelForm.base_url.trim() || !modelForm.model_name.trim()) {
      toast({ variant: 'destructive', title: '请填写配置名称、Base URL 与模型标识' });
      return;
    }
    if (!editing && !modelForm.api_key) {
      toast({ variant: 'destructive', title: '新增配置必须填写 API Key' });
      return;
    }
    setSavingModel(true);
    const numeric = {
      temperature: parseFloat(modelForm.temperature) || 0,
      max_tokens: parseInt(modelForm.max_tokens, 10) || 2048,
      timeout_seconds: parseInt(modelForm.timeout_seconds, 10) || 30,
      input_price_per_1k: parseFloat(modelForm.input_price_per_1k) || 0,
      output_price_per_1k: parseFloat(modelForm.output_price_per_1k) || 0,
    };
    try {
      if (editing) {
        await updateAiModel(editing.id, {
          name: modelForm.name.trim(),
          model_type: modelForm.model_type,
          provider: modelForm.provider.trim(),
          base_url: modelForm.base_url.trim(),
          model_name: modelForm.model_name.trim(),
          priority_role: modelForm.priority_role,
          ...numeric,
          // api_key 留空表示保持原加密 Key 不变
          api_key: modelForm.api_key || undefined,
        });
        toast({ title: '模型配置已更新' });
      } else {
        await createAiModel({
          name: modelForm.name.trim(),
          model_type: modelForm.model_type,
          provider: modelForm.provider.trim(),
          base_url: modelForm.base_url.trim(),
          model_name: modelForm.model_name.trim(),
          api_key: modelForm.api_key,
          priority_role: modelForm.priority_role,
          ...numeric,
        });
        toast({ title: '模型配置已创建' });
      }
      setModelDialog({ open: false, editing: null });
      queryClient.invalidateQueries({ queryKey: ['ai-models'] });
    } catch (err) {
      toast({
        variant: 'destructive',
        title: editing ? '更新失败' : '创建失败',
        description: getErrorMessage(err),
      });
    } finally {
      setSavingModel(false);
    }
  };

  const handleTest = async (m: AiModelConfig) => {
    setTestingId(m.id);
    try {
      const r = await testAiModel(m.id);
      if (r.success) {
        toast({
          title: `连接成功 · 延迟 ${r.latency_ms}ms`,
          description: r.message ?? `${m.name} 可正常调用`,
        });
      } else {
        toast({
          variant: 'destructive',
          title: '连接失败',
          description: r.message ?? `延迟 ${r.latency_ms}ms,请检查 Key 与 Base URL`,
        });
      }
    } catch (err) {
      toast({ variant: 'destructive', title: '测试失败', description: getErrorMessage(err) });
    } finally {
      setTestingId(null);
    }
  };

  const handleModelDelete = async () => {
    if (!modelDeleteTarget) return;
    try {
      await deleteAiModel(modelDeleteTarget.id);
      toast({ title: '模型配置已删除' });
      setModelDeleteTarget(null);
      queryClient.invalidateQueries({ queryKey: ['ai-models'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '删除失败', description: getErrorMessage(err) });
    }
  };

  const submitPolicies = async () => {
    if (!policies) return;
    setSavingPolicies(true);
    try {
      const payload = policies.map((p) => {
        const f = policyForm[p.role];
        return {
          role: p.role,
          daily_request_limit: Math.max(0, parseInt(f?.daily_request_limit ?? '0', 10) || 0),
          rate_limit_per_minute: Math.max(0, parseInt(f?.rate_limit_per_minute ?? '0', 10) || 0),
          max_input_chars: Math.max(0, parseInt(f?.max_input_chars ?? '0', 10) || 0),
        };
      });
      await updateQuotaPolicies(payload);
      toast({ title: '配额策略已保存', description: 'Redis 缓存已刷新,配置立即生效' });
      queryClient.invalidateQueries({ queryKey: ['quota-policies'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '保存失败', description: getErrorMessage(err) });
    } finally {
      setSavingPolicies(false);
    }
  };

  const usageTotal = usagePageData?.total ?? 0;
  const usageTotalPages = Math.max(1, Math.ceil(usageTotal / PAGE_SIZE));
  const usageLogs = usagePageData?.items ?? [];

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4 p-4 md:p-6">
      {/* 页头 */}
      <div className="flex items-center gap-2">
        <Bot className="h-5 w-5 text-primary" />
        <div>
          <h1 className="text-lg font-semibold md:text-xl">AI 模型与配额管理</h1>
          <p className="text-sm text-muted-foreground">
            维护主备模型配置、角色配额策略与调用流水,API Key 全程加密存储
          </p>
        </div>
      </div>

      <Tabs value={tab} onValueChange={(v) => setTab(v as typeof tab)}>
        <TabsList>
          <TabsTrigger value="models" className="gap-1">
            <Bot className="h-4 w-4" />
            模型配置
          </TabsTrigger>
          <TabsTrigger value="policies" className="gap-1">
            <Gauge className="h-4 w-4" />
            配额策略
          </TabsTrigger>
          <TabsTrigger value="usage" className="gap-1">
            <ScrollText className="h-4 w-4" />
            调用日志
          </TabsTrigger>
        </TabsList>

        {/* 模型配置 */}
        <TabsContent value="models" className="mt-4 space-y-4">
          <div className="flex justify-end">
            <Button onClick={() => openModelDialog(null)}>
              <Plus className="h-4 w-4" />
              新增模型
            </Button>
          </div>
          {modelsLoading ? (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {Array.from({ length: 3 }).map((_, i) => (
                <Skeleton key={i} className="h-48 rounded-lg" />
              ))}
            </div>
          ) : models && models.length > 0 ? (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {models.map((m) => (
                <Card key={m.id}>
                  <CardHeader className="pb-2">
                    <CardTitle className="flex items-center justify-between gap-2 text-sm">
                      <span className="truncate" title={m.name}>
                        {m.name}
                      </span>
                      <span className="flex shrink-0 gap-1">
                        <Badge variant="outline">{MODEL_TYPE_LABEL[m.model_type]}</Badge>
                        <Badge variant={PRIORITY_VARIANT[m.priority_role]}>
                          {PRIORITY_LABEL[m.priority_role]}
                        </Badge>
                      </span>
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-1.5 text-xs text-muted-foreground">
                    <p className="truncate">
                      模型:<span className="text-foreground">{m.model_name}</span>
                    </p>
                    <p className="truncate" title={m.base_url}>
                      Base URL:{m.base_url}
                    </p>
                    <p className="font-mono text-foreground/80">Key:{m.api_key_preview}</p>
                    <p>
                      temperature {m.temperature} · max_tokens {m.max_tokens} · 超时{' '}
                      {m.timeout_seconds}s
                    </p>
                    <p>
                      单价:输入 ¥{m.input_price_per_1k}/1k · 输出 ¥{m.output_price_per_1k}/1k
                    </p>
                    <div className="flex gap-2 pt-2">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => void handleTest(m)}
                        disabled={testingId === m.id}
                      >
                        {testingId === m.id ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <PlugZap className="h-3.5 w-3.5" />
                        )}
                        {testingId === m.id ? '测试中…' : '测试连接'}
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => openModelDialog(m)}>
                        编辑
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-destructive hover:text-destructive"
                        disabled={m.priority_role !== 'DISABLED'}
                        onClick={() => setModelDeleteTarget(m)}
                        title={
                          m.priority_role !== 'DISABLED'
                            ? '仅停用(DISABLED)状态的模型可删除'
                            : '删除配置'
                        }
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        删除
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          ) : (
            <Card>
              <CardContent className="py-10 text-center text-sm text-muted-foreground">
                尚未配置任何模型。请新增对话模型(CHAT,建议配置主备)与向量模型(EMBEDDING)后,
                AI 对话与知识库检索方可工作。
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* 配额策略 */}
        <TabsContent value="policies" className="mt-4 space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">角色每日额度与限流</CardTitle>
              <CardDescription>
                ADMIN 默认不限额无需配置;「每日请求上限」设为 0 表示该角色当日禁止调用 AI;
                保存后 Redis 缓存立即刷新生效
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {policiesLoading ? (
                <Skeleton className="h-32 w-full" />
              ) : (
                (policies ?? []).map((p) => {
                  const f = policyForm[p.role];
                  return (
                    <div key={p.role} className="rounded-lg border p-4">
                      <div className="mb-3 flex items-center justify-between">
                        <Badge variant="secondary">
                          {p.role === 'STUDENT' ? '学生(STUDENT)' : p.role === 'TEACHER' ? '教师(TEACHER)' : p.role}
                        </Badge>
                        <span className="text-xs text-muted-foreground">
                          最近调整:{fmtDateTime(p.updated_at)}
                        </span>
                      </div>
                      <div className="grid gap-3 sm:grid-cols-3">
                        <div className="space-y-1.5">
                          <Label htmlFor={`daily-${p.role}`}>每日请求上限</Label>
                          <Input
                            id={`daily-${p.role}`}
                            type="number"
                            min={0}
                            value={f?.daily_request_limit ?? ''}
                            onChange={(e) =>
                              setPolicyForm((prev) => ({
                                ...prev,
                                [p.role]: {
                                  ...prev[p.role],
                                  daily_request_limit: e.target.value,
                                },
                              }))
                            }
                          />
                        </div>
                        <div className="space-y-1.5">
                          <Label htmlFor={`rate-${p.role}`}>每分钟限流(次)</Label>
                          <Input
                            id={`rate-${p.role}`}
                            type="number"
                            min={0}
                            value={f?.rate_limit_per_minute ?? ''}
                            onChange={(e) =>
                              setPolicyForm((prev) => ({
                                ...prev,
                                [p.role]: {
                                  ...prev[p.role],
                                  rate_limit_per_minute: e.target.value,
                                },
                              }))
                            }
                          />
                        </div>
                        <div className="space-y-1.5">
                          <Label htmlFor={`chars-${p.role}`}>单次输入字符上限</Label>
                          <Input
                            id={`chars-${p.role}`}
                            type="number"
                            min={0}
                            value={f?.max_input_chars ?? ''}
                            onChange={(e) =>
                              setPolicyForm((prev) => ({
                                ...prev,
                                [p.role]: { ...prev[p.role], max_input_chars: e.target.value },
                              }))
                            }
                          />
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
              {policies && policies.length > 0 && (
                <div className="flex justify-end">
                  <Button onClick={() => void submitPolicies()} disabled={savingPolicies}>
                    {savingPolicies && <Loader2 className="h-4 w-4 animate-spin" />}
                    保存配额策略
                  </Button>
                </div>
              )}
              {policies && policies.length === 0 && (
                <p className="py-4 text-center text-sm text-muted-foreground">
                  尚未配置角色策略,请通过系统初始化命令写入默认策略
                </p>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        {/* 调用日志 */}
        <TabsContent value="usage" className="mt-4 space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Coins className="h-4 w-4" />
                模型调用流水
              </CardTitle>
              <CardDescription>
                仅记录调用元数据与费用,不含任何聊天正文,可安全审计
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="overflow-hidden rounded-lg border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>时间</TableHead>
                      <TableHead>类型</TableHead>
                      <TableHead>模型</TableHead>
                      <TableHead>主备</TableHead>
                      <TableHead>状态</TableHead>
                      <TableHead>错误码</TableHead>
                      <TableHead className="text-right">耗时</TableHead>
                      <TableHead className="text-right">输入/输出 Token</TableHead>
                      <TableHead className="text-right">总 Token</TableHead>
                      <TableHead className="text-right">费用</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {usageLoading ? (
                      Array.from({ length: 5 }).map((_, i) => (
                        <TableRow key={i}>
                          {Array.from({ length: 10 }).map((__, j) => (
                            <TableCell key={j}>
                              <Skeleton className="h-4 w-full" />
                            </TableCell>
                          ))}
                        </TableRow>
                      ))
                    ) : usageLogs.length === 0 ? (
                      <TableRow>
                        <TableCell
                          colSpan={10}
                          className="py-10 text-center text-sm text-muted-foreground"
                        >
                          暂无调用记录
                        </TableCell>
                      </TableRow>
                    ) : (
                      usageLogs.map((log) => (
                        <TableRow key={log.id}>
                          <TableCell className="whitespace-nowrap text-xs">
                            {fmtDateTime(log.created_at)}
                          </TableCell>
                          <TableCell>
                            <Badge variant="outline">
                              {USAGE_TYPE_LABEL[log.usage_type] ?? log.usage_type}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-xs">{log.model_name}</TableCell>
                          <TableCell className="text-xs">
                            {log.is_fallback ? (
                              <Badge variant="secondary">备用</Badge>
                            ) : (
                              '主'
                            )}
                          </TableCell>
                          <TableCell>
                            {log.status === 'SUCCESS' ? (
                              <Badge className="bg-emerald-600 text-white hover:bg-emerald-600">
                                成功
                              </Badge>
                            ) : (
                              <Badge variant="destructive">失败</Badge>
                            )}
                          </TableCell>
                          <TableCell
                            className="max-w-36 truncate text-xs text-destructive"
                            title={log.error_detail ?? undefined}
                          >
                            {log.error_code ?? '-'}
                          </TableCell>
                          <TableCell className="text-right text-xs">{log.latency_ms}ms</TableCell>
                          <TableCell className="text-right text-xs">
                            {log.prompt_tokens}/{log.completion_tokens}
                          </TableCell>
                          <TableCell className="text-right text-xs">{log.total_tokens}</TableCell>
                          <TableCell className="text-right text-xs">¥{log.estimated_cost}</TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </div>
              <div className="flex items-center justify-between">
                <p className="text-xs text-muted-foreground">
                  共 {usageTotal} 条 · 第 {usagePage}/{usageTotalPages} 页
                </p>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={usagePage <= 1}
                    onClick={() => setUsagePage((p) => p - 1)}
                  >
                    上一页
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={usagePage >= usageTotalPages}
                    onClick={() => setUsagePage((p) => p + 1)}
                  >
                    下一页
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {/* 模型新增/编辑弹窗 */}
      <Dialog
        open={modelDialog.open}
        onOpenChange={(o) => setModelDialog((d) => ({ ...d, open: o }))}
      >
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{modelDialog.editing ? '编辑模型配置' : '新增模型配置'}</DialogTitle>
            <DialogDescription>
              API Key 将以 AES-256-GCM 加密落库,任何接口仅返回掩码预览;同一类型仅允许一个主模型与一个备用模型
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void submitModel(e)} className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="m-name">配置名称 *</Label>
                <Input
                  id="m-name"
                  value={modelForm.name}
                  onChange={(e) => setModelForm((f) => ({ ...f, name: e.target.value }))}
                  maxLength={100}
                  placeholder="如:DeepSeek-V3 主力"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label>模型类型 *</Label>
                <Select
                  value={modelForm.model_type}
                  onValueChange={(v) =>
                    setModelForm((f) => ({ ...f, model_type: v as AiModelType }))
                  }
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="CHAT">对话模型(CHAT)</SelectItem>
                    <SelectItem value="EMBEDDING">向量模型(EMBEDDING)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="m-provider">供应商标识 *</Label>
                <Input
                  id="m-provider"
                  value={modelForm.provider}
                  onChange={(e) => setModelForm((f) => ({ ...f, provider: e.target.value }))}
                  maxLength={64}
                  placeholder="deepseek / dashscope / zhipu / openai_compatible"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label>主备角色 *</Label>
                <Select
                  value={modelForm.priority_role}
                  onValueChange={(v) =>
                    setModelForm((f) => ({ ...f, priority_role: v as PriorityRole }))
                  }
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="PRIMARY">主模型(PRIMARY)</SelectItem>
                    <SelectItem value="BACKUP">备用(BACKUP)</SelectItem>
                    <SelectItem value="DISABLED">停用(DISABLED)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="m-base-url">API 基础地址 *</Label>
              <Input
                id="m-base-url"
                value={modelForm.base_url}
                onChange={(e) => setModelForm((f) => ({ ...f, base_url: e.target.value }))}
                maxLength={512}
                placeholder="https://api.deepseek.com/v1"
                required
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="m-model-name">上游模型标识 *</Label>
                <Input
                  id="m-model-name"
                  value={modelForm.model_name}
                  onChange={(e) => setModelForm((f) => ({ ...f, model_name: e.target.value }))}
                  maxLength={128}
                  placeholder="deepseek-chat / qwen-plus / text-embedding-v3"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="m-api-key">API Key {modelDialog.editing ? '(可选)' : '*'}</Label>
                <Input
                  id="m-api-key"
                  type="password"
                  value={modelForm.api_key}
                  onChange={(e) => setModelForm((f) => ({ ...f, api_key: e.target.value }))}
                  placeholder={
                    modelDialog.editing
                      ? modelDialog.editing.api_key_preview + '(留空则保持原 Key 不变)'
                      : 'sk-…'
                  }
                  autoComplete="new-password"
                />
              </div>
            </div>
            <div className="grid grid-cols-3 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="m-temp">temperature</Label>
                <Input
                  id="m-temp"
                  type="number"
                  min={0}
                  max={2}
                  step={0.1}
                  value={modelForm.temperature}
                  onChange={(e) => setModelForm((f) => ({ ...f, temperature: e.target.value }))}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="m-max-tokens">max_tokens</Label>
                <Input
                  id="m-max-tokens"
                  type="number"
                  min={1}
                  value={modelForm.max_tokens}
                  onChange={(e) => setModelForm((f) => ({ ...f, max_tokens: e.target.value }))}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="m-timeout">超时(秒)</Label>
                <Input
                  id="m-timeout"
                  type="number"
                  min={1}
                  value={modelForm.timeout_seconds}
                  onChange={(e) => setModelForm((f) => ({ ...f, timeout_seconds: e.target.value }))}
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="m-in-price">输入单价(元/1k Token)</Label>
                <Input
                  id="m-in-price"
                  type="number"
                  min={0}
                  step={0.000001}
                  value={modelForm.input_price_per_1k}
                  onChange={(e) =>
                    setModelForm((f) => ({ ...f, input_price_per_1k: e.target.value }))
                  }
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="m-out-price">输出单价(元/1k Token)</Label>
                <Input
                  id="m-out-price"
                  type="number"
                  min={0}
                  step={0.000001}
                  value={modelForm.output_price_per_1k}
                  onChange={(e) =>
                    setModelForm((f) => ({ ...f, output_price_per_1k: e.target.value }))
                  }
                />
              </div>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setModelDialog({ open: false, editing: null })}
              >
                取消
              </Button>
              <Button type="submit" disabled={savingModel}>
                {savingModel && <Loader2 className="h-4 w-4 animate-spin" />}
                {modelDialog.editing ? '保存' : '创建'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 模型删除确认 */}
      <Dialog open={!!modelDeleteTarget} onOpenChange={(o) => !o && setModelDeleteTarget(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>删除模型配置</DialogTitle>
            <DialogDescription>
              确定删除「{modelDeleteTarget?.name}」吗?删除后该配置不再参与模型调度。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setModelDeleteTarget(null)}>
              取消
            </Button>
            <Button variant="destructive" onClick={() => void handleModelDelete()}>
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}