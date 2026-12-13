import { useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, RefreshCw, Trash2, Upload } from 'lucide-react';
import { ApiError, getErrorMessage } from '@/api/client';
import {
  deleteDocument,
  getDocument,
  listDocuments,
  reindexDocument,
  uploadDocument,
  type DocumentOut,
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
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useToast } from '@/components/ui/toast';

const PAGE_SIZE = 10;
const MAX_DOC_COUNT = 50;
const MAX_TOTAL_BYTES = 200 * 1024 * 1024;
const ALLOWED_EXTS = '.pdf,.docx,.txt,.md';

const STATUS_META: Record<
  string,
  { label: string; variant: 'default' | 'secondary' | 'destructive' | 'outline' }
> = {
  pending: { label: '排队中', variant: 'secondary' },
  processing: { label: '解析中', variant: 'outline' },
  ready: { label: '已索引', variant: 'default' },
  failed: { label: '失败', variant: 'destructive' },
};

function isQuotaError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 429 || err.code === 'QUOTA_EXCEEDED');
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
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

function QuotaMeter({ docCount, totalBytes }: { docCount: number; totalBytes: number }) {
  const countRatio = Math.min(1, docCount / MAX_DOC_COUNT);
  const bytesRatio = Math.min(1, totalBytes / MAX_TOTAL_BYTES);
  const countFull = docCount >= MAX_DOC_COUNT;
  const bytesFull = totalBytes >= MAX_TOTAL_BYTES;

  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <div className="flex items-center justify-between text-sm">
          <span>文档数量</span>
          <span className={countFull ? 'font-medium text-destructive' : 'text-muted-foreground'}>
            {docCount}/{MAX_DOC_COUNT}
          </span>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
          <div
            className={`h-full rounded-full transition-all ${countFull ? 'bg-destructive' : 'bg-primary'}`}
            style={{ width: `${countRatio * 100}%` }}
          />
        </div>
      </div>
      <div className="space-y-1">
        <div className="flex items-center justify-between text-sm">
          <span>占用容量</span>
          <span className={bytesFull ? 'font-medium text-destructive' : 'text-muted-foreground'}>
            {(totalBytes / (1024 * 1024)).toFixed(2)}MB/{MAX_TOTAL_BYTES / (1024 * 1024)}MB
          </span>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
          <div
            className={`h-full rounded-full transition-all ${bytesFull ? 'bg-destructive' : 'bg-primary'}`}
            style={{ width: `${bytesRatio * 100}%` }}
          />
        </div>
      </div>
      {(countFull || bytesFull) && (
        <p className="text-xs text-destructive">配额已满，请删除部分文档后再上传。</p>
      )}
    </div>
  );
}

export default function PersonalKnowledgePage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();

  // 后端上限 50 份，单页取全即可准确估算配额用量
  const listQuery = useQuery({
    queryKey: ['personal', 'documents'],
    queryFn: () => listDocuments({ page: 1, page_size: MAX_DOC_COUNT }),
    // 存在排队/解析中的文档时短轮询，处理完成后自动停止
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const hasProcessing = items.some((d) => {
        const status = d.processing_status.toLowerCase();
        return status === 'pending' || status === 'processing';
      });
      return hasProcessing ? 3000 : false;
    },
  });

  const [page, setPage] = useState(1);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [detailId, setDetailId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<DocumentOut | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const detailQuery = useQuery({
    queryKey: ['personal', 'document', detailId],
    queryFn: () => getDocument(detailId as string),
    enabled: detailId !== null,
  });

  const uploadMutation = useMutation({
    mutationFn: (vars: { file: File; title?: string }) => uploadDocument(vars.file, vars.title),
    onSuccess: (doc) => {
      toast({ title: '上传成功', description: `${doc.document_name} 已进入解析队列` });
      setFile(null);
      setTitle('');
      if (fileInputRef.current) fileInputRef.current.value = '';
      setPage(1);
      void queryClient.invalidateQueries({ queryKey: ['personal', 'documents'] });
    },
    onError: (err) => {
      if (isQuotaError(err)) {
        toast({
          title: '配额不足',
          description: getErrorMessage(err),
          variant: 'destructive',
        });
        return;
      }
      toast({ title: '上传失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const reindexMutation = useMutation({
    mutationFn: (documentId: string) => reindexDocument(documentId),
    onSuccess: () => {
      toast({ title: '已提交重建索引', description: '解析完成后可查看新的切片预览' });
      void queryClient.invalidateQueries({ queryKey: ['personal', 'documents'] });
      void queryClient.invalidateQueries({ queryKey: ['personal', 'document'] });
    },
    onError: (err) => {
      toast({ title: '重建索引失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (documentId: string) => deleteDocument(documentId),
    onSuccess: () => {
      toast({ title: '文档已删除' });
      setDeleteTarget(null);
      void queryClient.invalidateQueries({ queryKey: ['personal', 'documents'] });
    },
    onError: (err) => {
      toast({ title: '删除失败', description: getErrorMessage(err), variant: 'destructive' });
      setDeleteTarget(null);
    },
  });

  const documents = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const pageItems = documents.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);

  const quota = useMemo(() => {
    const bytes = documents.reduce((sum, doc) => sum + doc.file_size_bytes, 0);
    return { docCount: total, totalBytes: bytes };
  }, [documents, total]);

  const handleUpload = (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    uploadMutation.mutate({ file, title: title.trim() || undefined });
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    setFile(e.target.files?.[0] ?? null);
  };

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">我的知识库</h1>
        <Badge variant="secondary" className="ml-auto">
          私有文档，仅本人可检索
        </Badge>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">上传文档</CardTitle>
            <CardDescription>支持 pdf / docx / txt / md，上传后自动解析为可检索切片</CardDescription>
          </CardHeader>
          <CardContent>
            <form className="space-y-4" onSubmit={handleUpload}>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="kb-file">选择文件 *</Label>
                  <Input id="kb-file" type="file" accept={ALLOWED_EXTS} onChange={handleFileChange} ref={fileInputRef} />
                  {file && (
                    <p className="text-xs text-muted-foreground">
                      {file.name} · {formatFileSize(file.size)}
                    </p>
                  )}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="kb-title">显示标题（可选）</Label>
                  <Input
                    id="kb-title"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="留空则使用文件名"
                  />
                </div>
              </div>
              <Button type="submit" disabled={!file || uploadMutation.isPending}>
                <Upload className="h-4 w-4 shrink-0" />
                {uploadMutation.isPending ? '上传中…' : '上传并解析'}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">配额用量</CardTitle>
            <CardDescription>按已上传文档估算</CardDescription>
          </CardHeader>
          <CardContent>
            <QuotaMeter docCount={quota.docCount} totalBytes={quota.totalBytes} />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">我的文档</CardTitle>
          <CardDescription>删除为软删除，同时清理切片与磁盘文件</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {listQuery.isPending ? (
            Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)
          ) : listQuery.isError ? (
            <ErrorState
              message={getErrorMessage(listQuery.error)}
              onRetry={() => void listQuery.refetch()}
            />
          ) : documents.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">
              还没有上传任何文档
            </p>
          ) : (
            <>
              <div className="overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>文档</TableHead>
                      <TableHead>大小</TableHead>
                      <TableHead>状态</TableHead>
                      <TableHead>切片</TableHead>
                      <TableHead>上传时间</TableHead>
                      <TableHead className="text-right">操作</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {pageItems.map((doc) => {
                      const meta = STATUS_META[doc.processing_status] ?? {
                        label: doc.processing_status,
                        variant: 'outline' as const,
                      };
                      return (
                        <TableRow key={doc.id}>
                          <TableCell>
                            <span className="block font-medium">{doc.document_name}</span>
                            <span className="text-xs text-muted-foreground">
                              {doc.file_name} · {doc.file_ext.toUpperCase()}
                            </span>
                          </TableCell>
                          <TableCell className="text-xs">
                            {formatFileSize(doc.file_size_bytes)}
                          </TableCell>
                          <TableCell>
                            <Badge variant={meta.variant}>{meta.label}</Badge>
                            {doc.error_message && (
                              <span className="mt-1 block text-xs text-destructive">
                                {doc.error_message}
                              </span>
                            )}
                          </TableCell>
                          <TableCell className="text-xs">{doc.chunk_count}</TableCell>
                          <TableCell className="text-xs text-muted-foreground">
                            {formatDateTime(doc.created_at)}
                          </TableCell>
                          <TableCell>
                            <div className="flex justify-end gap-1">
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => setDetailId(doc.id)}
                              >
                                详情
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                disabled={reindexMutation.isPending}
                                onClick={() => reindexMutation.mutate(doc.id)}
                              >
                                <RefreshCw className="h-4 w-4 shrink-0" />
                                重建
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                className="text-destructive"
                                onClick={() => setDeleteTarget(doc)}
                              >
                                <Trash2 className="h-4 w-4 shrink-0" />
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
              <div className="flex items-center justify-between pt-2">
                <span className="text-sm text-muted-foreground">
                  共 {total} 条 · 第 {currentPage}/{totalPages} 页
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={currentPage <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    上一页
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={currentPage >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    下一页
                  </Button>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <Dialog open={detailId !== null} onOpenChange={(o) => !o && setDetailId(null)}>
        <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>文档详情</DialogTitle>
            <DialogDescription>仅展示前 5 个切片预览，用于确认解析效果</DialogDescription>
          </DialogHeader>
          {detailQuery.isPending ? (
            <div className="space-y-2">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          ) : detailQuery.isError ? (
            <ErrorState
              message={getErrorMessage(detailQuery.error)}
              onRetry={() => void detailQuery.refetch()}
            />
          ) : detailQuery.data ? (
            <div className="space-y-4">
              <div className="space-y-1">
                <h3 className="text-base font-semibold">{detailQuery.data.document_name}</h3>
                <p className="text-xs text-muted-foreground">
                  {detailQuery.data.file_name} · {formatFileSize(detailQuery.data.file_size_bytes)} · 共{' '}
                  {detailQuery.data.chunk_count} 个切片
                </p>
                <p className="text-xs text-muted-foreground">
                  索引时间：{formatDateTime(detailQuery.data.indexed_at)}
                </p>
              </div>
              {detailQuery.data.chunk_previews.length === 0 ? (
                <p className="py-8 text-center text-sm text-muted-foreground">
                  暂无切片预览，文档可能仍在解析中
                </p>
              ) : (
                <div className="space-y-2">
                  {detailQuery.data.chunk_previews.map((chunk) => (
                    <div key={chunk.id} className="rounded-md border p-3 text-sm">
                      <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                        <Badge variant="outline">#{chunk.chunk_index}</Badge>
                        {chunk.page_number !== null && <span>第 {chunk.page_number} 页</span>}
                      </div>
                      <p className="whitespace-pre-wrap break-words">{chunk.content}</p>
                    </div>
                  ))}
                </div>
              )}
              <div className="flex justify-end gap-2 border-t pt-3">
                <Button variant="outline" onClick={() => setDetailId(null)}>
                  关闭
                </Button>
                <Button
                  disabled={reindexMutation.isPending}
                  onClick={() => {
                    if (detailQuery.data) reindexMutation.mutate(detailQuery.data.id);
                  }}
                >
                  <RefreshCw className="h-4 w-4 shrink-0" />
                  重建索引
                </Button>
              </div>
            </div>
          ) : (
            <p className="py-8 text-center text-sm text-muted-foreground">文档不存在</p>
          )}
        </DialogContent>
      </Dialog>

      <Dialog
        open={deleteTarget !== null}
        onOpenChange={(o) => !o && !deleteMutation.isPending && setDeleteTarget(null)}
      >
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>删除文档</DialogTitle>
            <DialogDescription>
              确认删除「{deleteTarget?.document_name}」？删除后该文档的所有切片将不再可检索。
            </DialogDescription>
          </DialogHeader>
          {deleteTarget?.error_message && (
            <div className="flex gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-xs
              text-destructive">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{deleteTarget.error_message}</span>
            </div>
          )}
          <DialogFooter>
            <Button
              variant="outline"
              disabled={deleteMutation.isPending}
              onClick={() => setDeleteTarget(null)}
            >
              取消
            </Button>
            <Button
              variant="destructive"
              disabled={deleteMutation.isPending}
              onClick={() => {
                if (deleteTarget) deleteMutation.mutate(deleteTarget.id);
              }}
            >
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}