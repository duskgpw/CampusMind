import { useRef, useState, type DragEvent, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  FolderOpen,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  ALLOWED_UPLOAD_EXT,
  MAX_UPLOAD_MB,
  createCategory,
  deleteCategory,
  deleteDocument,
  getDocument,
  listCategories,
  listDocuments,
  reindexAll,
  reindexDocument,
  updateCategory,
  updateDocument,
  uploadDocument,
  type EffectiveStatus,
  type KnowledgeCategory,
  type KnowledgeDocument,
  type ProcessingStatus,
} from '@/api/adminKnowledge';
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
import { Textarea } from '@/components/ui/textarea';
import { toast } from '@/components/ui/toast';
import { cn } from '@/lib/utils';

const PAGE_SIZE = 10;

const PROCESSING_LABEL: Record<ProcessingStatus, string> = {
  PENDING: '待处理',
  PROCESSING: '处理中',
  READY: '已就绪',
  FAILED: '失败',
};

const EFFECTIVE_LABEL: Record<EffectiveStatus, string> = {
  ACTIVE: '现行有效',
  INACTIVE: '已停用',
  EXPIRED: '已过期',
};

function ProcessingBadge({ status }: { status: ProcessingStatus }) {
  if (status === 'READY') {
    return <Badge className="bg-emerald-600 text-white hover:bg-emerald-600">已就绪</Badge>;
  }
  if (status === 'FAILED') return <Badge variant="destructive">失败</Badge>;
  if (status === 'PROCESSING') {
    return (
      <Badge variant="secondary" className="gap-1">
        <Loader2 className="h-3 w-3 animate-spin" />
        处理中
      </Badge>
    );
  }
  return <Badge variant="outline">待处理</Badge>;
}

function fmtDate(s: string | null | undefined): string {
  if (!s) return '-';
  return s.slice(0, 10);
}

function fmtDateTime(s: string | null | undefined): string {
  if (!s) return '-';
  const d = new Date(s);
  return isNaN(d.getTime()) ? s : d.toLocaleString('zh-CN', { hour12: false });
}

function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1048576).toFixed(2)} MB`;
}

const emptyUploadForm = {
  title: '',
  category_id: '',
  source_url: '',
  publisher: '',
  published_at: '',
  effective_status: 'ACTIVE' as EffectiveStatus,
  expires_at: '',
};

const emptyCategoryForm = { name: '', code: '', sort_order: '0', description: '' };

export default function AdminKnowledgePage() {
  const queryClient = useQueryClient();

  // 列表与筛选
  const [page, setPage] = useState(1);
  const [keywordInput, setKeywordInput] = useState('');
  const [filters, setFilters] = useState<{
    keyword?: string;
    category_id?: string;
    processing_status?: ProcessingStatus;
    effective_status?: EffectiveStatus;
  }>({});

  const { data: categories } = useQuery({
    queryKey: ['kb-categories'],
    queryFn: listCategories,
  });

  const { data: docPage, isPending } = useQuery({
    queryKey: ['kb-documents', page, filters],
    queryFn: () => listDocuments({ page, page_size: PAGE_SIZE, ...filters }),
    // 存在待处理/处理中文档时每 3 秒轮询刷新状态
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.items.some(
        (d) => d.processing_status === 'PENDING' || d.processing_status === 'PROCESSING',
      )
        ? 3000
        : false;
    },
  });

  // 上传弹窗
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadForm, setUploadForm] = useState(emptyUploadForm);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // 分类管理弹窗
  const [categoryOpen, setCategoryOpen] = useState(false);
  const [catMode, setCatMode] = useState<'list' | 'edit'>('list');
  const [catEditing, setCatEditing] = useState<KnowledgeCategory | null>(null);
  const [catForm, setCatForm] = useState(emptyCategoryForm);
  const [catDeleteTarget, setCatDeleteTarget] = useState<KnowledgeCategory | null>(null);
  const [savingCategory, setSavingCategory] = useState(false);

  // 详情 / 删除 / 重索引
  const [detailId, setDetailId] = useState<string | null>(null);
  const [docDeleteTarget, setDocDeleteTarget] = useState<KnowledgeDocument | null>(null);
  const [reindexAllOpen, setReindexAllOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  const { data: docDetail } = useQuery({
    queryKey: ['kb-doc-detail', detailId],
    queryFn: () => getDocument(detailId!),
    enabled: !!detailId,
  });

  const total = docPage?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const documents = docPage?.items ?? [];

  const openUpload = () => {
    setUploadForm(emptyUploadForm);
    setUploadFile(null);
    setUploadOpen(true);
  };

  const acceptFile = (file: File | undefined | null) => {
    if (!file) return;
    const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
    if (!(ALLOWED_UPLOAD_EXT as readonly string[]).includes(ext)) {
      toast({
        variant: 'destructive',
        title: '不支持的文件格式',
        description: '仅支持 PDF / DOCX / TXT / MD 格式文档',
      });
      return;
    }
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      toast({
        variant: 'destructive',
        title: '文件过大',
        description: `文档大小不能超过 ${MAX_UPLOAD_MB}MB`,
      });
      return;
    }
    setUploadFile(file);
    setUploadForm((prev) => ({
      ...prev,
      title: prev.title || file.name.replace(/\.[^.]+$/, ''),
    }));
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    acceptFile(e.dataTransfer.files?.[0]);
  };

  const submitUpload = async (e: FormEvent) => {
    e.preventDefault();
    if (!uploadFile) {
      toast({ variant: 'destructive', title: '请先选择要上传的文档' });
      return;
    }
    if (!uploadForm.title.trim()) {
      toast({ variant: 'destructive', title: '请填写文档标题' });
      return;
    }
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', uploadFile);
      fd.append('title', uploadForm.title.trim());
      fd.append('effective_status', uploadForm.effective_status);
      if (uploadForm.category_id) fd.append('category_id', uploadForm.category_id);
      if (uploadForm.source_url.trim()) fd.append('source_url', uploadForm.source_url.trim());
      if (uploadForm.publisher.trim()) fd.append('publisher', uploadForm.publisher.trim());
      if (uploadForm.published_at) fd.append('published_at', uploadForm.published_at);
      if (uploadForm.expires_at) fd.append('expires_at', uploadForm.expires_at);
      await uploadDocument(fd);
      toast({
        title: '上传成功',
        description: '文档已进入异步解析队列,处理完成后自动变为已就绪',
      });
      setUploadOpen(false);
      queryClient.invalidateQueries({ queryKey: ['kb-documents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '上传失败', description: getErrorMessage(err) });
    } finally {
      setUploading(false);
    }
  };

  const handleEffectiveChange = async (doc: KnowledgeDocument, value: EffectiveStatus) => {
    try {
      await updateDocument(doc.id, { effective_status: value });
      toast({
        title: `已切换为「${EFFECTIVE_LABEL[value]}」`,
        description: '业务有效状态立即生效,无需重新索引',
      });
      queryClient.invalidateQueries({ queryKey: ['kb-documents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '切换失败', description: getErrorMessage(err) });
    }
  };

  const handleReindex = async (doc: KnowledgeDocument) => {
    setBusyId(doc.id);
    try {
      await reindexDocument(doc.id);
      toast({ title: '已重新投递解析任务', description: `「${doc.title}」将重新解析与向量化` });
      queryClient.invalidateQueries({ queryKey: ['kb-documents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '重索引失败', description: getErrorMessage(err) });
    } finally {
      setBusyId(null);
    }
  };

  const handleReindexAll = async () => {
    try {
      await reindexAll();
      toast({ title: '批量重索引已启动', description: '当前租户所有有效文档将重新解析与向量化' });
      setReindexAllOpen(false);
      queryClient.invalidateQueries({ queryKey: ['kb-documents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '批量重索引失败', description: getErrorMessage(err) });
    }
  };

  const handleDocDelete = async () => {
    if (!docDeleteTarget) return;
    const id = docDeleteTarget.id;
    try {
      await deleteDocument(id);
      toast({ title: '文档已删除', description: '向量切片与原文件已级联清除' });
      setDocDeleteTarget(null);
      if (detailId === id) setDetailId(null);
      queryClient.invalidateQueries({ queryKey: ['kb-documents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '删除失败', description: getErrorMessage(err) });
    }
  };

  const submitCategory = async (e: FormEvent) => {
    e.preventDefault();
    const name = catForm.name.trim();
    const code = catForm.code.trim();
    if (!name || !code) {
      toast({ variant: 'destructive', title: '请填写分类名称与编码' });
      return;
    }
    const payload = {
      name,
      code,
      sort_order: parseInt(catForm.sort_order, 10) || 0,
      description: catForm.description.trim() || undefined,
    };
    setSavingCategory(true);
    try {
      if (catEditing) {
        await updateCategory(catEditing.id, payload);
        toast({ title: '分类已更新' });
      } else {
        await createCategory(payload);
        toast({ title: '分类已创建' });
      }
      queryClient.invalidateQueries({ queryKey: ['kb-categories'] });
      setCatMode('list');
      setCatEditing(null);
    } catch (err) {
      toast({
        variant: 'destructive',
        title: catEditing ? '更新失败' : '创建失败',
        description: getErrorMessage(err),
      });
    } finally {
      setSavingCategory(false);
    }
  };

  const handleCatDelete = async () => {
    if (!catDeleteTarget) return;
    try {
      await deleteCategory(catDeleteTarget.id);
      toast({ title: '分类已删除', description: '该分类下的文档已变为未分类' });
      setCatDeleteTarget(null);
      queryClient.invalidateQueries({ queryKey: ['kb-categories'] });
      queryClient.invalidateQueries({ queryKey: ['kb-documents'] });
    } catch (err) {
      toast({ variant: 'destructive', title: '删除失败', description: getErrorMessage(err) });
    }
  };

  const categoryName = (id: string | null) =>
    id ? (categories ?? []).find((c) => c.id === id)?.name ?? '-' : '未分类';

  const applyFilters = () => {
    setPage(1);
    setFilters((f) => ({ ...f, keyword: keywordInput.trim() || undefined }));
  };

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4 p-4 md:p-6">
      {/* 页头 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <FolderOpen className="h-5 w-5 text-primary" />
          <div>
            <h1 className="text-lg font-semibold md:text-xl">校园知识库管理</h1>
            <p className="text-sm text-muted-foreground">
              文档上传、解析状态监控与业务有效状态管控
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setCategoryOpen(true)}>
            分类管理
          </Button>
          <Button
            variant="outline"
            onClick={() => setReindexAllOpen(true)}
            title="更换 Embedding 模型时使用"
          >
            <RefreshCw className="h-4 w-4" />
            全部重索引
          </Button>
          <Button onClick={openUpload}>
            <UploadCloud className="h-4 w-4" />
            上传文档
          </Button>
        </div>
      </div>

      {/* 筛选栏 */}
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          applyFilters();
        }}
      >
        <div className="relative w-56">
          <Search className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={keywordInput}
            onChange={(e) => setKeywordInput(e.target.value)}
            placeholder="搜索标题关键词"
            className="pl-8"
          />
        </div>
        <Select
          value={filters.category_id ?? 'ALL'}
          onValueChange={(v) => {
            setPage(1);
            setFilters((f) => ({ ...f, category_id: v === 'ALL' ? undefined : v }));
          }}
        >
          <SelectTrigger className="w-40">
            <SelectValue placeholder="全部分类" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">全部分类</SelectItem>
            {(categories ?? []).map((c) => (
              <SelectItem key={c.id} value={c.id}>
                {c.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={filters.processing_status ?? 'ALL'}
          onValueChange={(v) => {
            setPage(1);
            setFilters((f) => ({
              ...f,
              processing_status: v === 'ALL' ? undefined : (v as ProcessingStatus),
            }));
          }}
        >
          <SelectTrigger className="w-36">
            <SelectValue placeholder="处理状态" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">处理状态</SelectItem>
            <SelectItem value="PENDING">待处理</SelectItem>
            <SelectItem value="PROCESSING">处理中</SelectItem>
            <SelectItem value="READY">已就绪</SelectItem>
            <SelectItem value="FAILED">失败</SelectItem>
          </SelectContent>
        </Select>
        <Select
          value={filters.effective_status ?? 'ALL'}
          onValueChange={(v) => {
            setPage(1);
            setFilters((f) => ({
              ...f,
              effective_status: v === 'ALL' ? undefined : (v as EffectiveStatus),
            }));
          }}
        >
          <SelectTrigger className="w-36">
            <SelectValue placeholder="有效状态" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">有效状态</SelectItem>
            <SelectItem value="ACTIVE">现行有效</SelectItem>
            <SelectItem value="INACTIVE">已停用</SelectItem>
            <SelectItem value="EXPIRED">已过期</SelectItem>
          </SelectContent>
        </Select>
        <Button type="submit" variant="secondary" size="sm">
          查询
        </Button>
        {Object.keys(filters).some((k) => filters[k as keyof typeof filters]) && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => {
              setKeywordInput('');
              setFilters({});
              setPage(1);
            }}
          >
            <X className="h-4 w-4" />
            清空
          </Button>
        )}
      </form>

      {/* 文档列表 */}
      <div className="overflow-hidden rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>文档标题</TableHead>
              <TableHead>分类</TableHead>
              <TableHead>处理状态</TableHead>
              <TableHead>有效状态</TableHead>
              <TableHead className="text-right">切片数</TableHead>
              <TableHead>大小</TableHead>
              <TableHead>上传时间</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {isPending ? (
              Array.from({ length: 5 }).map((_, i) => (
                <TableRow key={i}>
                  {Array.from({ length: 8 }).map((__, j) => (
                    <TableCell key={j}>
                      <Skeleton className="h-4 w-full" />
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : documents.length === 0 ? (
              <TableRow>
                <TableCell colSpan={8} className="py-10 text-center text-sm text-muted-foreground">
                  暂无文档,点击右上角「上传文档」开始构建知识库
                </TableCell>
              </TableRow>
            ) : (
              documents.map((doc) => (
                <TableRow key={doc.id}>
                  <TableCell className="max-w-52">
                    <div className="flex items-center gap-1.5">
                      <Badge variant="outline" className="shrink-0 uppercase">
                        {doc.file_ext}
                      </Badge>
                      <span className="truncate font-medium" title={doc.title}>
                        {doc.title}
                      </span>
                    </div>
                  </TableCell>
                  <TableCell className="text-sm">{categoryName(doc.category_id)}</TableCell>
                  <TableCell>
                    <ProcessingBadge status={doc.processing_status} />
                    {doc.processing_status === 'FAILED' && doc.error_message && (
                      <p className="mt-1 max-w-44 truncate text-xs text-destructive" title={doc.error_message}>
                        {doc.error_message}
                      </p>
                    )}
                  </TableCell>
                  <TableCell>
                    <Select
                      value={doc.effective_status}
                      onValueChange={(v) => void handleEffectiveChange(doc, v as EffectiveStatus)}
                    >
                      <SelectTrigger className="h-8 w-28 text-xs">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="ACTIVE">现行有效</SelectItem>
                        <SelectItem value="INACTIVE">已停用</SelectItem>
                        <SelectItem value="EXPIRED">已过期</SelectItem>
                      </SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell className="text-right text-sm">{doc.chunk_count}</TableCell>
                  <TableCell className="whitespace-nowrap text-sm">{fmtSize(doc.file_size_bytes)}</TableCell>
                  <TableCell className="whitespace-nowrap text-sm">{fmtDate(doc.created_at)}</TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setDetailId(doc.id)}
                        title="详情与切片预览"
                      >
                        详情
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8"
                        onClick={() => void handleReindex(doc)}
                        disabled={busyId === doc.id}
                        title="重新索引"
                      >
                        {busyId === doc.id ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <RefreshCw className="h-4 w-4" />
                        )}
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-destructive hover:text-destructive"
                        onClick={() => setDocDeleteTarget(doc)}
                        title="删除文档"
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>

      {/* 分页 */}
      <div className="flex items-center justify-between">
        <p className="text-xs text-muted-foreground">
          共 {total} 条 · 第 {page}/{totalPages} 页
        </p>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            上一页
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
          >
            下一页
          </Button>
        </div>
      </div>

      {/* 上传弹窗 */}
      <Dialog open={uploadOpen} onOpenChange={setUploadOpen}>
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>上传知识库文档</DialogTitle>
            <DialogDescription>
              支持 PDF / DOCX / TXT / MD,单文件不超过 {MAX_UPLOAD_MB}MB;上传后将异步解析与向量化
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void submitUpload(e)} className="space-y-3">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={handleDrop}
              onClick={() => fileInputRef.current?.click()}
              className={cn(
                'flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-6 text-center transition-colors',
                dragActive ? 'border-primary bg-primary/5' : 'hover:border-primary/60',
              )}
            >
              <UploadCloud className="h-8 w-8 text-muted-foreground" />
              {uploadFile ? (
                <div>
                  <p className="text-sm font-medium">{uploadFile.name}</p>
                  <p className="text-xs text-muted-foreground">{fmtSize(uploadFile.size)}</p>
                </div>
              ) : (
                <div>
                  <p className="text-sm font-medium">拖拽文件到此处,或点击选择文件</p>
                  <p className="text-xs text-muted-foreground">PDF / DOCX / TXT / MD ≤ {MAX_UPLOAD_MB}MB</p>
                </div>
              )}
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.docx,.txt,.md"
              className="hidden"
              onChange={(e) => acceptFile(e.target.files?.[0])}
            />
            <div className="space-y-1.5">
              <Label htmlFor="up-title">文档标题 *</Label>
              <Input
                id="up-title"
                value={uploadForm.title}
                onChange={(e) => setUploadForm((f) => ({ ...f, title: e.target.value }))}
                maxLength={255}
                required
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label>归属分类</Label>
                <Select
                  value={uploadForm.category_id || 'NONE'}
                  onValueChange={(v) =>
                    setUploadForm((f) => ({ ...f, category_id: v === 'NONE' ? '' : v }))
                  }
                >
                  <SelectTrigger>
                    <SelectValue placeholder="未分类" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="NONE">未分类</SelectItem>
                    {(categories ?? []).map((c) => (
                      <SelectItem key={c.id} value={c.id}>
                        {c.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label>有效状态</Label>
                <Select
                  value={uploadForm.effective_status}
                  onValueChange={(v) =>
                    setUploadForm((f) => ({ ...f, effective_status: v as EffectiveStatus }))
                  }
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="ACTIVE">现行有效</SelectItem>
                    <SelectItem value="INACTIVE">已停用</SelectItem>
                    <SelectItem value="EXPIRED">已过期</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="up-publisher">发布单位</Label>
                <Input
                  id="up-publisher"
                  value={uploadForm.publisher}
                  onChange={(e) => setUploadForm((f) => ({ ...f, publisher: e.target.value }))}
                  maxLength={128}
                  placeholder="如:教务处"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="up-published">官方发布日期</Label>
                <Input
                  id="up-published"
                  type="date"
                  value={uploadForm.published_at}
                  onChange={(e) => setUploadForm((f) => ({ ...f, published_at: e.target.value }))}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="up-url">官网来源链接</Label>
              <Input
                id="up-url"
                value={uploadForm.source_url}
                onChange={(e) => setUploadForm((f) => ({ ...f, source_url: e.target.value }))}
                maxLength={1024}
                placeholder="https://…(引用卡片可点击跳转)"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="up-expires">政策到期时间</Label>
              <Input
                id="up-expires"
                type="date"
                value={uploadForm.expires_at}
                onChange={(e) => setUploadForm((f) => ({ ...f, expires_at: e.target.value }))}
              />
              <p className="text-xs text-muted-foreground">留空表示长期有效;到期后自动退出检索</p>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setUploadOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={uploading}>
                {uploading && <Loader2 className="h-4 w-4 animate-spin" />}
                上传
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* 分类管理弹窗 */}
      <Dialog
        open={categoryOpen}
        onOpenChange={(o) => {
          setCategoryOpen(o);
          if (!o) {
            setCatMode('list');
            setCatDeleteTarget(null);
          }
        }}
      >
        <DialogContent className="sm:max-w-lg">
          {catMode === 'list' ? (
            <>
              <DialogHeader>
                <DialogTitle>知识库分类管理</DialogTitle>
                <DialogDescription>删除分类后,其下文档将变为未分类(不影响向量切片)</DialogDescription>
              </DialogHeader>
              <div className="max-h-80 space-y-2 overflow-y-auto">
                {(categories ?? []).map((cat) => (
                  <div key={cat.id} className="flex items-center gap-2 rounded-md border px-3 py-2">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium">
                        {cat.name}
                        <span className="ml-2 font-normal text-muted-foreground">{cat.code}</span>
                      </p>
                      {cat.description && (
                        <p className="truncate text-xs text-muted-foreground">{cat.description}</p>
                      )}
                    </div>
                    <span className="shrink-0 text-xs text-muted-foreground">#{cat.sort_order}</span>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7"
                      onClick={() => {
                        setCatEditing(cat);
                        setCatForm({
                          name: cat.name,
                          code: cat.code,
                          sort_order: String(cat.sort_order),
                          description: cat.description ?? '',
                        });
                        setCatMode('edit');
                      }}
                      title="编辑"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="h-7 w-7 text-destructive hover:text-destructive"
                      onClick={() => setCatDeleteTarget(cat)}
                      title="删除"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                ))}
                {categories && categories.length === 0 && (
                  <p className="py-6 text-center text-sm text-muted-foreground">暂无分类</p>
                )}
              </div>
              <DialogFooter className="sm:justify-between">
                <Button variant="ghost" onClick={() => setCategoryOpen(false)}>
                  关闭
                </Button>
                <Button
                  onClick={() => {
                    setCatEditing(null);
                    setCatForm(emptyCategoryForm);
                    setCatMode('edit');
                  }}
                >
                  <Plus className="h-4 w-4" />
                  新增分类
                </Button>
              </DialogFooter>
            </>
          ) : (
            <>
              <DialogHeader>
                <DialogTitle>{catEditing ? '编辑分类' : '新增分类'}</DialogTitle>
              </DialogHeader>
              <form onSubmit={(e) => void submitCategory(e)} className="space-y-3">
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <Label htmlFor="cat-name">分类名称 *</Label>
                    <Input
                      id="cat-name"
                      value={catForm.name}
                      onChange={(e) => setCatForm((f) => ({ ...f, name: e.target.value }))}
                      maxLength={64}
                      required
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="cat-code">分类编码 *</Label>
                    <Input
                      id="cat-code"
                      value={catForm.code}
                      onChange={(e) => setCatForm((f) => ({ ...f, code: e.target.value }))}
                      maxLength={64}
                      required
                    />
                  </div>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="cat-sort">排序权重</Label>
                  <Input
                    id="cat-sort"
                    type="number"
                    value={catForm.sort_order}
                    onChange={(e) => setCatForm((f) => ({ ...f, sort_order: e.target.value }))}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="cat-desc">分类说明</Label>
                  <Textarea
                    id="cat-desc"
                    rows={2}
                    value={catForm.description}
                    onChange={(e) => setCatForm((f) => ({ ...f, description: e.target.value }))}
                    maxLength={255}
                  />
                </div>
                <DialogFooter>
                  <Button type="button" variant="outline" onClick={() => setCatMode('list')}>
                    返回列表
                  </Button>
                  <Button type="submit" disabled={savingCategory}>
                    {savingCategory && <Loader2 className="h-4 w-4 animate-spin" />}
                    {catEditing ? '保存' : '创建'}
                  </Button>
                </DialogFooter>
              </form>
            </>
          )}
        </DialogContent>
      </Dialog>

      {/* 分类删除确认 */}
      <Dialog open={!!catDeleteTarget} onOpenChange={(o) => !o && setCatDeleteTarget(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>删除分类</DialogTitle>
            <DialogDescription>
              确定删除分类「{catDeleteTarget?.name}」吗?其下文档将变为未分类。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCatDeleteTarget(null)}>
              取消
            </Button>
            <Button variant="destructive" onClick={() => void handleCatDelete()}>
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 文档详情弹窗 */}
      <Dialog open={!!detailId} onOpenChange={(o) => !o && setDetailId(null)}>
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle className="pr-6">{docDetail?.title ?? '文档详情'}</DialogTitle>
            <DialogDescription>解析状态、失败原因与切片质量预览</DialogDescription>
          </DialogHeader>
          {docDetail ? (
            <div className="space-y-4">
              {docDetail.error_message && (
                <div className="flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <div>
                    <p className="font-medium">解析失败原因</p>
                    <p className="text-destructive/90">{docDetail.error_message}</p>
                  </div>
                </div>
              )}
              <div className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-3">
                <div>
                  <p className="text-xs text-muted-foreground">原始文件名</p>
                  <p className="truncate" title={docDetail.file_name}>{docDetail.file_name}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">文件大小</p>
                  <p>{fmtSize(docDetail.file_size_bytes)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">处理状态</p>
                  <p><ProcessingBadge status={docDetail.processing_status} /></p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">发布单位</p>
                  <p>{docDetail.publisher ?? '-'}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">官方发布日期</p>
                  <p>{fmtDate(docDetail.published_at)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">政策到期时间</p>
                  <p>{docDetail.expires_at ? fmtDateTime(docDetail.expires_at) : '长期有效'}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">切片数量</p>
                  <p>{docDetail.chunk_count}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">最近索引时间</p>
                  <p>{fmtDateTime(docDetail.indexed_at)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">上传时间</p>
                  <p>{fmtDateTime(docDetail.created_at)}</p>
                </div>
              </div>
              <div className="space-y-2">
                <p className="text-sm font-medium">
                  切片预览
                  {docDetail.chunks?.length
                    ? `(共 ${docDetail.chunk_count} 个,预览前 ${docDetail.chunks.length} 个)`
                    : ''}
                </p>
                {docDetail.chunks?.length ? (
                  docDetail.chunks.map((ch) => (
                    <div key={ch.id} className="rounded-md border bg-muted/30 p-2.5 text-xs">
                      <div className="mb-1 flex items-center gap-2 text-muted-foreground">
                        <Badge variant="outline" className="h-4 px-1.5 text-[10px]">
                          #{ch.chunk_index}
                        </Badge>
                        {ch.page_number != null && <span>第 {ch.page_number} 页</span>}
                        <span>{ch.token_count} tokens</span>
                      </div>
                      <p className="line-clamp-6 whitespace-pre-wrap leading-relaxed">{ch.content}</p>
                    </div>
                  ))
                ) : (
                  <p className="text-sm text-muted-foreground">
                    {docDetail.processing_status === 'READY'
                      ? '该文档暂无切片数据'
                      : '文档处理完成后可预览切片'}
                  </p>
                )}
              </div>
            </div>
          ) : (
            <div className="flex justify-center py-8">
              <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* 文档删除确认 */}
      <Dialog open={!!docDeleteTarget} onOpenChange={(o) => !o && setDocDeleteTarget(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>删除文档</DialogTitle>
            <DialogDescription>
              确定彻底删除「{docDeleteTarget?.title}」吗?该文档的全部向量切片与服务器原文件将被级联清除,不可恢复。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDocDeleteTarget(null)}>
              取消
            </Button>
            <Button variant="destructive" onClick={() => void handleDocDelete()}>
              彻底删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 全部重索引确认 */}
      <Dialog open={reindexAllOpen} onOpenChange={setReindexAllOpen}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>批量重新索引</DialogTitle>
            <DialogDescription>
              将对当前租户所有有效文档重新执行解析与向量化,耗时较长。通常仅在更换 Embedding
              模型后使用,确定继续吗?
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setReindexAllOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void handleReindexAll()}>开始重索引</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}