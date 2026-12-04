import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Pin, Plus, Search } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import { listNotices, publishNotice, type NoticePublishPayload } from '@/api/notices';
import { SafeMarkdown } from '@/components/shared/SafeMarkdown';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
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
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { useToast } from '@/components/ui/toast';
import { useAuthStore } from '@/stores/authStore';
import type { Notice } from '@/types';

const PAGE_SIZE = 10;

function formatDateTime(value: string): string {
  return new Date(value).toLocaleString('zh-CN', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatDate(value: string): string {
  return new Date(value).toLocaleDateString('zh-CN', { year: 'numeric', month: 'short', day: 'numeric' });
}

/** 列表摘要：剥除 Markdown 标记后截断 */
function plainPreview(content: string): string {
  return content
    .replace(/[#*`>]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 120);
}

interface Filters {
  keyword: string;
  category: string; // 'ALL' 表示不筛选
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

function PublishDialog({
  open,
  pending,
  onOpenChange,
  onSubmit,
}: {
  open: boolean;
  pending: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (payload: NoticePublishPayload) => void;
}) {
  const [title, setTitle] = useState('');
  const [category, setCategory] = useState('');
  const [content, setContent] = useState('');
  const [expiresAt, setExpiresAt] = useState('');

  // 关闭后清空表单，避免下次打开残留上一次草稿
  useEffect(() => {
    if (!open) {
      setTitle('');
      setCategory('');
      setContent('');
      setExpiresAt('');
    }
  }, [open]);

  const canSubmit = title.trim() !== '' && category.trim() !== '' && content.trim() !== '';

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    onSubmit({
      title: title.trim(),
      category: category.trim(),
      content,
      ...(expiresAt ? { expires_at: new Date(expiresAt).toISOString() } : {}),
    });
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !pending && onOpenChange(o)}>
      <DialogContent className="sm:max-w-xl">
        <form className="space-y-4" onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>发布校园通知</DialogTitle>
            <DialogDescription>通知发布后全校可见，正文支持 Markdown 格式</DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="notice-title">标题 *</Label>
              <Input
                id="notice-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="通知标题"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="notice-category">分类 *</Label>
              <Input
                id="notice-category"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                placeholder="如：教务 / 奖助 / 后勤"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="notice-content">正文 *</Label>
            <Textarea
              id="notice-content"
              rows={8}
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="支持 Markdown 格式"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="notice-expires">失效时间（可选）</Label>
            <Input
              id="notice-expires"
              type="datetime-local"
              value={expiresAt}
              onChange={(e) => setExpiresAt(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="submit" disabled={pending || !canSubmit}>
              发布
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function NoticesPage() {
  const user = useAuthStore((s) => s.user);
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const canPublish = user?.role === 'TEACHER' || user?.role === 'ADMIN';

  const [draftKeyword, setDraftKeyword] = useState('');
  const [draftCategory, setDraftCategory] = useState('ALL');
  const [filters, setFilters] = useState<Filters>({ keyword: '', category: 'ALL' });
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Notice | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);

  const listQuery = useQuery({
    queryKey: ['notices', 'list', page, filters],
    queryFn: () =>
      listNotices({
        page,
        page_size: PAGE_SIZE,
        keyword: filters.keyword || undefined,
        category: filters.category === 'ALL' ? undefined : filters.category,
      }),
  });

  const publishMutation = useMutation({
    mutationFn: (payload: NoticePublishPayload) => publishNotice(payload),
    onSuccess: () => {
      toast({ title: '发布成功', description: '通知已发布并全校可见' });
      setPublishOpen(false);
      void queryClient.invalidateQueries({ queryKey: ['notices'] });
    },
    onError: (err) => {
      toast({ title: '发布失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const categories = Array.from(new Set(items.map((n) => n.category)));

  const applyFilters = () => {
    setFilters({ keyword: draftKeyword.trim(), category: draftCategory });
    setPage(1);
  };

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">校园通知</h1>
        {canPublish && (
          <Button onClick={() => setPublishOpen(true)}>
            <Plus className="h-4 w-4 shrink-0" />
            发布通知
          </Button>
        )}
      </div>

      <Card>
        <CardContent className="space-y-4 p-4">
          {/* 筛选区 */}
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input
              value={draftKeyword}
              onChange={(e) => setDraftKeyword(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && applyFilters()}
              placeholder="搜索通知标题 / 内容"
              className="sm:max-w-xs"
            />
            <Select value={draftCategory} onValueChange={setDraftCategory}>
              <SelectTrigger className="sm:w-40">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">全部分类</SelectItem>
                {categories.map((c) => (
                  <SelectItem key={c} value={c}>
                    {c}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button variant="outline" onClick={applyFilters}>
              <Search className="h-4 w-4 shrink-0" />
              筛选
            </Button>
          </div>

          {/* 列表区 */}
          {listQuery.isPending ? (
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-20 w-full" />
              ))}
            </div>
          ) : listQuery.isError ? (
            <div className="space-y-2 py-8 text-center text-sm text-muted-foreground">
              <p>{getErrorMessage(listQuery.error)}</p>
              <Button variant="outline" size="sm" onClick={() => void listQuery.refetch()}>
                重试
              </Button>
            </div>
          ) : items.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">没有符合条件的通知</p>
          ) : (
            <>
              <div className="divide-y divide-border">
                {items.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="flex w-full flex-col gap-1 p-4 text-left transition-colors hover:bg-accent/50"
                    onClick={() => setSelected(item)}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      {item.is_pinned && (
                        <Badge variant="secondary">
                          <Pin className="h-3 w-3" />
                          置顶
                        </Badge>
                      )}
                      <Badge variant="outline">{item.category}</Badge>
                      <span className="text-xs text-muted-foreground">
                        {formatDateTime(item.published_at)}
                      </span>
                    </div>
                    <span className="font-medium">{item.title}</span>
                    <p className="line-clamp-2 text-sm text-muted-foreground">
                      {plainPreview(item.content)}
                    </p>
                  </button>
                ))}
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

      {/* 详情抽屉 */}
      <Sheet open={selected !== null} onOpenChange={(o) => !o && setSelected(null)}>
        <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
          {selected && (
            <>
              <SheetHeader>
                <div className="flex flex-wrap items-center gap-2">
                  {selected.is_pinned && (
                    <Badge variant="secondary">
                      <Pin className="h-3 w-3" />
                      置顶
                    </Badge>
                  )}
                  <Badge variant="outline">{selected.category}</Badge>
                </div>
                <SheetTitle>{selected.title}</SheetTitle>
                <SheetDescription>
                  {selected.author_name ? `${selected.author_name} · ` : ''}
                  发布于 {formatDateTime(selected.published_at)}
                  {selected.expires_at ? ` · ${formatDate(selected.expires_at)} 失效` : ''}
                </SheetDescription>
              </SheetHeader>
              <div className="px-1 pb-6">
                <SafeMarkdown content={selected.content} />
              </div>
            </>
          )}
        </SheetContent>
      </Sheet>

      {/* 发布入口（教师 / 管理员） */}
      <PublishDialog
        open={publishOpen}
        pending={publishMutation.isPending}
        onOpenChange={setPublishOpen}
        onSubmit={(payload) => publishMutation.mutate(payload)}
      />
    </div>
  );
}