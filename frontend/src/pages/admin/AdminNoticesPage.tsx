// 管理后台 · 通知管控：全量通知（含已下架）、Markdown 发布/编辑、置顶、下架/恢复与删除。
// 端点契约：API_SPECIFICATION.md §5.1 / §7.3。
import { useCallback, useEffect, useState } from 'react';
import { EyeOff, Megaphone, Pencil, Pin, PinOff, RotateCcw, Trash2 } from 'lucide-react';
import {
  createNotice,
  deleteNotice,
  listAdminNotices,
  updateNotice,
} from '@/api/adminContent';
import { getErrorMessage } from '@/api/client';
import { SafeMarkdown } from '@/components/shared/SafeMarkdown';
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
import { cn } from '@/lib/utils';
import type { Notice, NoticeStatus } from '@/types';

const STATUS_BADGE: Record<NoticeStatus, { label: string; variant: 'default' | 'secondary' }> = {
  PUBLISHED: { label: '已发布', variant: 'default' },
  OFFLINE: { label: '已下架', variant: 'secondary' },
};

/** ISO 时间串 → datetime-local 输入框值（本地时区，yyyy-MM-ddTHH:mm） */
function toDatetimeLocal(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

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

interface NoticeForm {
  title: string;
  category: string;
  content: string;
  /** datetime-local（yyyy-MM-ddTHH:mm），空串表示不过期 */
  expires_at: string;
  is_pinned: boolean;
}

const EMPTY_FORM: NoticeForm = { title: '', category: '', content: '', expires_at: '', is_pinned: false };

type ConfirmKind = 'offline' | 'restore' | 'delete';

export default function AdminNoticesPage() {
  const [notices, setNotices] = useState<Notice[]>([]);
  const [loading, setLoading] = useState(true);
  const [editorOpen, setEditorOpen] = useState(false);
  const [editing, setEditing] = useState<Notice | null>(null);
  const [form, setForm] = useState<NoticeForm>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState<{ kind: ConfirmKind; notice: Notice } | null>(null);
  const [acting, setActing] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setNotices(await listAdminNotices());
    } catch (err) {
      toast({ title: '加载失败', description: getErrorMessage(err), variant: 'destructive' });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setEditing(null);
    setForm(EMPTY_FORM);
    setEditorOpen(true);
  };

  const openEdit = (notice: Notice) => {
    setEditing(notice);
    setForm({
      title: notice.title,
      category: notice.category,
      content: notice.content,
      expires_at: toDatetimeLocal(notice.expires_at),
      is_pinned: notice.is_pinned,
    });
    setEditorOpen(true);
  };

  const handleSubmit = async () => {
    if (!form.title.trim() || !form.category.trim() || !form.content.trim()) {
      toast({ title: '请完善表单', description: '标题、分类与正文（Markdown）均为必填项', variant: 'destructive' });
      return;
    }
    setSaving(true);
    try {
      const payload = {
        title: form.title.trim(),
        category: form.category.trim(),
        content: form.content,
        expires_at: form.expires_at ? new Date(form.expires_at).toISOString() : null,
      };
      if (editing) {
        await updateNotice(editing.id, { ...payload, is_pinned: form.is_pinned });
        toast({ title: '通知已更新' });
      } else {
        await createNotice(payload);
        toast({ title: '通知已发布' });
      }
      setEditorOpen(false);
      await load();
    } catch (err) {
      toast({
        title: editing ? '更新失败' : '发布失败',
        description: getErrorMessage(err),
        variant: 'destructive',
      });
    } finally {
      setSaving(false);
    }
  };

  const togglePin = async (notice: Notice) => {
    try {
      await updateNotice(notice.id, { is_pinned: !notice.is_pinned });
      await load();
    } catch (err) {
      toast({ title: '操作失败', description: getErrorMessage(err), variant: 'destructive' });
    }
  };

  const runConfirm = async () => {
    if (!confirm) return;
    const { kind, notice } = confirm;
    setActing(true);
    try {
      if (kind === 'delete') {
        await deleteNotice(notice.id);
        toast({ title: '通知已删除' });
      } else {
        const status: NoticeStatus = kind === 'offline' ? 'OFFLINE' : 'PUBLISHED';
        await updateNotice(notice.id, { status });
        toast({ title: status === 'OFFLINE' ? '通知已下架' : '通知已恢复上架' });
      }
      setConfirm(null);
      await load();
    } catch (err) {
      toast({ title: '操作失败', description: getErrorMessage(err), variant: 'destructive' });
    } finally {
      setActing(false);
    }
  };

  const confirmText = confirm
    ? {
        offline: {
          title: '下架通知',
          description: `确定下架「${confirm.notice.title}」吗？下架后师生端将不再展示。`,
        },
        restore: {
          title: '恢复上架',
          description: `确定恢复展示「${confirm.notice.title}」吗？`,
        },
        delete: {
          title: '删除通知',
          description: `确定永久删除「${confirm.notice.title}」吗？此操作不可恢复。`,
        },
      }[confirm.kind]
    : null;

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-xl font-semibold">
            <Megaphone className="h-5 w-5" />
            通知管控
          </h1>
          <p className="text-sm text-muted-foreground">
            管理全校全部通知（含已下架），支持 Markdown 发布与编辑。
          </p>
        </div>
        <Button onClick={openCreate}>
          <Megaphone />
          发布通知
        </Button>
      </div>

      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>标题</TableHead>
              <TableHead>分类</TableHead>
              <TableHead>作者</TableHead>
              <TableHead>状态</TableHead>
              <TableHead>发布时间</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              <TableRow>
                <TableCell colSpan={6} className="py-10 text-center text-muted-foreground">
                  加载中…
                </TableCell>
              </TableRow>
            ) : notices.length === 0 ? (
              <TableRow>
                <TableCell colSpan={6} className="py-10 text-center text-muted-foreground">
                  暂无通知，点击右上角"发布通知"创建第一条
                </TableCell>
              </TableRow>
            ) : (
              notices.map((notice) => (
                <TableRow key={notice.id}>
                  <TableCell className="max-w-[280px]">
                    <div className="flex items-center gap-1.5">
                      {notice.is_pinned && <Pin className="h-3.5 w-3.5 shrink-0 text-primary" />}
                      <span
                        className={cn(
                          'truncate',
                          notice.status === 'OFFLINE' && 'text-muted-foreground',
                        )}
                        title={notice.title}
                      >
                        {notice.title}
                      </span>
                    </div>
                  </TableCell>
                  <TableCell>{notice.category}</TableCell>
                  <TableCell>{notice.author_name ?? '—'}</TableCell>
                  <TableCell>
                    <Badge variant={STATUS_BADGE[notice.status].variant}>
                      {STATUS_BADGE[notice.status].label}
                    </Badge>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {formatDateTime(notice.published_at)}
                  </TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-1">
                      <Button variant="ghost" size="sm" onClick={() => openEdit(notice)}>
                        <Pencil />
                        编辑
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => void togglePin(notice)}>
                        {notice.is_pinned ? <PinOff /> : <Pin />}
                        {notice.is_pinned ? '取消置顶' : '置顶'}
                      </Button>
                      {notice.status === 'PUBLISHED' ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setConfirm({ kind: 'offline', notice })}
                        >
                          <EyeOff />
                          下架
                        </Button>
                      ) : (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setConfirm({ kind: 'restore', notice })}
                        >
                          <RotateCcw />
                          恢复
                        </Button>
                      )}
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive hover:text-destructive"
                        onClick={() => setConfirm({ kind: 'delete', notice })}
                      >
                        <Trash2 />
                        删除
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>

      {/* 发布 / 编辑对话框（正文 Markdown，支持实时预览） */}
      <Dialog open={editorOpen} onOpenChange={setEditorOpen}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{editing ? '编辑通知' : '发布通知'}</DialogTitle>
            <DialogDescription>正文支持 Markdown 格式，保存后立即生效。</DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 py-2">
            <div className="grid gap-1.5">
              <Label htmlFor="notice-title">标题</Label>
              <Input
                id="notice-title"
                value={form.title}
                onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="通知标题"
              />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label htmlFor="notice-category">分类</Label>
                <Input
                  id="notice-category"
                  value={form.category}
                  onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}
                  placeholder="如：教务管理"
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="notice-expires">过期时间（可选）</Label>
                <Input
                  id="notice-expires"
                  type="datetime-local"
                  value={form.expires_at}
                  onChange={(e) => setForm((f) => ({ ...f, expires_at: e.target.value }))}
                />
              </div>
            </div>
            <Tabs defaultValue="edit">
              <TabsList>
                <TabsTrigger value="edit">编辑</TabsTrigger>
                <TabsTrigger value="preview">预览</TabsTrigger>
              </TabsList>
              <TabsContent value="edit" className="mt-2">
                <Textarea
                  rows={10}
                  value={form.content}
                  onChange={(e) => setForm((f) => ({ ...f, content: e.target.value }))}
                  placeholder="正文支持 Markdown：**加粗**、列表、链接等"
                />
              </TabsContent>
              <TabsContent value="preview" className="mt-2">
                <div className="min-h-[200px] rounded-md border p-3">
                  {form.content.trim() ? (
                    <SafeMarkdown content={form.content} />
                  ) : (
                    <p className="text-sm text-muted-foreground">暂无内容可预览</p>
                  )}
                </div>
              </TabsContent>
            </Tabs>
            {editing && (
              <div className="flex items-center gap-2">
                <Switch
                  id="notice-pinned"
                  checked={form.is_pinned}
                  onCheckedChange={(v) => setForm((f) => ({ ...f, is_pinned: v }))}
                />
                <Label htmlFor="notice-pinned">置顶展示</Label>
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditorOpen(false)} disabled={saving}>
              取消
            </Button>
            <Button onClick={handleSubmit} disabled={saving}>
              {saving ? '保存中…' : '保存'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 下架 / 恢复 / 删除确认 */}
      <Dialog open={!!confirm} onOpenChange={(open) => !open && setConfirm(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>{confirmText?.title}</DialogTitle>
            <DialogDescription>{confirmText?.description}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirm(null)} disabled={acting}>
              取消
            </Button>
            <Button variant="destructive" onClick={runConfirm} disabled={acting}>
              {acting ? '处理中…' : '确认'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}