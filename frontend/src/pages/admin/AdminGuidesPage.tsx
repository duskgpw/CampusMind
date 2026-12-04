// 管理后台 · FAQ 与办事指南管理：双 Tab CRUD、排序权重、上下架。
// 删除/下架操作均需确认对话框。端点契约：API_SPECIFICATION.md §7.3。
import { useCallback, useEffect, useState } from 'react';
import { BookOpen, EyeOff, HelpCircle, Pencil, Plus, RotateCcw, Trash2 } from 'lucide-react';
import {
  createFaq,
  createGuide,
  deleteFaq,
  deleteGuide,
  listAdminFaqs,
  listAdminGuides,
  updateFaq,
  updateGuide,
  type FaqPayload,
  type GuidePayload,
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
import type { Faq, NoticeStatus, ServiceGuide } from '@/types';

const STATUS_BADGE: Record<NoticeStatus, { label: string; variant: 'default' | 'secondary' }> = {
  PUBLISHED: { label: '已上架', variant: 'default' },
  OFFLINE: { label: '已下架', variant: 'secondary' },
};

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

interface FaqForm {
  category: string;
  question: string;
  answer: string;
  sort_order: string;
}

const EMPTY_FAQ_FORM: FaqForm = { category: '', question: '', answer: '', sort_order: '0' };

interface GuideForm {
  title: string;
  category: string;
  department: string;
  target_roles: string;
  summary: string;
  process_content: string;
  external_link: string;
  sort_order: string;
}

const EMPTY_GUIDE_FORM: GuideForm = {
  title: '',
  category: '',
  department: '',
  target_roles: '',
  summary: '',
  process_content: '',
  external_link: '',
  sort_order: '0',
};

type ConfirmKind = 'faq-offline' | 'faq-restore' | 'faq-delete' | 'guide-offline' | 'guide-restore' | 'guide-delete';

interface ConfirmState {
  kind: ConfirmKind;
  faq?: Faq;
  guide?: ServiceGuide;
}

function confirmTextOf(state: ConfirmState | null): { title: string; description: string } | null {
  if (!state) return null;
  if (state.kind.startsWith('faq-') && state.faq) {
    const name = state.faq.question;
    switch (state.kind) {
      case 'faq-delete':
        return { title: '删除 FAQ', description: `确定删除「${name}」吗？此操作不可恢复。` };
      case 'faq-offline':
        return { title: '下架 FAQ', description: `确定下架「${name}」吗？下架后师生端将不再展示。` };
      case 'faq-restore':
        return { title: '上架 FAQ', description: `确定恢复展示「${name}」吗？` };
    }
  }
  if (state.guide) {
    const name = state.guide.title;
    switch (state.kind) {
      case 'guide-delete':
        return { title: '删除办事指南', description: `确定删除「${name}」吗？此操作不可恢复。` };
      case 'guide-offline':
        return {
          title: '下架办事指南',
          description: `确定下架「${name}」吗？下架后师生端将不再展示。`,
        };
      case 'guide-restore':
        return { title: '上架办事指南', description: `确定恢复展示「${name}」吗？` };
    }
  }
  return null;
}

export default function AdminGuidesPage() {
  const [faqs, setFaqs] = useState<Faq[]>([]);
  const [guides, setGuides] = useState<ServiceGuide[]>([]);
  const [loading, setLoading] = useState(true);

  const [faqEditorOpen, setFaqEditorOpen] = useState(false);
  const [editingFaq, setEditingFaq] = useState<Faq | null>(null);
  const [faqForm, setFaqForm] = useState<FaqForm>(EMPTY_FAQ_FORM);

  const [guideEditorOpen, setGuideEditorOpen] = useState(false);
  const [editingGuide, setEditingGuide] = useState<ServiceGuide | null>(null);
  const [guideForm, setGuideForm] = useState<GuideForm>(EMPTY_GUIDE_FORM);

  const [confirm, setConfirm] = useState<ConfirmState | null>(null);
  const [saving, setSaving] = useState(false);
  const [acting, setActing] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [faqList, guideList] = await Promise.all([listAdminFaqs(), listAdminGuides()]);
      setFaqs(faqList);
      setGuides(guideList);
    } catch (err) {
      toast({ title: '加载失败', description: getErrorMessage(err), variant: 'destructive' });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreateFaq = () => {
    setEditingFaq(null);
    setFaqForm(EMPTY_FAQ_FORM);
    setFaqEditorOpen(true);
  };

  const openEditFaq = (faq: Faq) => {
    setEditingFaq(faq);
    setFaqForm({
      category: faq.category,
      question: faq.question,
      answer: faq.answer,
      sort_order: String(faq.sort_order ?? 0),
    });
    setFaqEditorOpen(true);
  };

  const openCreateGuide = () => {
    setEditingGuide(null);
    setGuideForm(EMPTY_GUIDE_FORM);
    setGuideEditorOpen(true);
  };

  const openEditGuide = (guide: ServiceGuide) => {
    setEditingGuide(guide);
    setGuideForm({
      title: guide.title,
      category: guide.category,
      department: guide.department,
      target_roles: guide.target_roles,
      summary: guide.summary ?? '',
      process_content: guide.process_content,
      external_link: guide.external_link ?? '',
      sort_order: String(guide.sort_order ?? 0),
    });
    setGuideEditorOpen(true);
  };

  const submitFaq = async () => {
    if (!faqForm.category.trim() || !faqForm.question.trim() || !faqForm.answer.trim()) {
      toast({ title: '请完善表单', description: '分类、问题与答案均为必填项', variant: 'destructive' });
      return;
    }
    setSaving(true);
    try {
      const payload: FaqPayload = {
        category: faqForm.category.trim(),
        question: faqForm.question.trim(),
        answer: faqForm.answer,
        sort_order: Number(faqForm.sort_order) || 0,
      };
      if (editingFaq) {
        await updateFaq(editingFaq.id, payload);
        toast({ title: 'FAQ 已更新' });
      } else {
        await createFaq(payload);
        toast({ title: 'FAQ 已新增' });
      }
      setFaqEditorOpen(false);
      await load();
    } catch (err) {
      toast({
        title: editingFaq ? '更新失败' : '新增失败',
        description: getErrorMessage(err),
        variant: 'destructive',
      });
    } finally {
      setSaving(false);
    }
  };

  const submitGuide = async () => {
    if (
      !guideForm.title.trim() ||
      !guideForm.category.trim() ||
      !guideForm.department.trim() ||
      !guideForm.target_roles.trim() ||
      !guideForm.process_content.trim()
    ) {
      toast({
        title: '请完善表单',
        description: '标题、分类、办理部门、适用角色与办理流程均为必填项',
        variant: 'destructive',
      });
      return;
    }
    setSaving(true);
    try {
      const payload: GuidePayload = {
        title: guideForm.title.trim(),
        category: guideForm.category.trim(),
        department: guideForm.department.trim(),
        target_roles: guideForm.target_roles.trim(),
        summary: guideForm.summary.trim() || null,
        process_content: guideForm.process_content,
        external_link: guideForm.external_link.trim() || null,
        sort_order: Number(guideForm.sort_order) || 0,
      };
      if (editingGuide) {
        await updateGuide(editingGuide.id, payload);
        toast({ title: '办事指南已更新' });
      } else {
        await createGuide(payload);
        toast({ title: '办事指南已新增' });
      }
      setGuideEditorOpen(false);
      await load();
    } catch (err) {
      toast({
        title: editingGuide ? '更新失败' : '新增失败',
        description: getErrorMessage(err),
        variant: 'destructive',
      });
    } finally {
      setSaving(false);
    }
  };

  const runConfirm = async () => {
    if (!confirm) return;
    setActing(true);
    try {
      if (confirm.kind.startsWith('faq-') && confirm.faq) {
        if (confirm.kind === 'faq-delete') {
          await deleteFaq(confirm.faq.id);
          toast({ title: 'FAQ 已删除' });
        } else {
          const status: NoticeStatus = confirm.kind === 'faq-offline' ? 'OFFLINE' : 'PUBLISHED';
          await updateFaq(confirm.faq.id, { status });
          toast({ title: status === 'OFFLINE' ? 'FAQ 已下架' : 'FAQ 已上架' });
        }
      } else if (confirm.guide) {
        if (confirm.kind === 'guide-delete') {
          await deleteGuide(confirm.guide.id);
          toast({ title: '办事指南已删除' });
        } else {
          const status: NoticeStatus = confirm.kind === 'guide-offline' ? 'OFFLINE' : 'PUBLISHED';
          await updateGuide(confirm.guide.id, { status });
          toast({ title: status === 'OFFLINE' ? '办事指南已下架' : '办事指南已上架' });
        }
      }
      setConfirm(null);
      await load();
    } catch (err) {
      toast({ title: '操作失败', description: getErrorMessage(err), variant: 'destructive' });
    } finally {
      setActing(false);
    }
  };

  const toggleStatus = (kind: 'faq' | 'guide', item: Faq | ServiceGuide) => {
    const nextStatus: NoticeStatus = item.status === 'PUBLISHED' ? 'OFFLINE' : 'PUBLISHED';
    const confirmKind: ConfirmKind =
      nextStatus === 'OFFLINE' ? `${kind}-offline` : `${kind}-restore`;
    setConfirm(
      kind === 'faq'
        ? { kind: confirmKind, faq: item as Faq }
        : { kind: confirmKind, guide: item as ServiceGuide },
    );
  };

  const confirmText = confirmTextOf(confirm);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4 p-4 md:p-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-semibold">
          <BookOpen className="h-5 w-5" />
          FAQ / 指南管理
        </h1>
        <p className="text-sm text-muted-foreground">
          维护常见问题与办事指南：支持新增、编辑、排序权重与上下架。
        </p>
      </div>

      <Tabs defaultValue="faq">
        <TabsList>
          <TabsTrigger value="faq">
            <HelpCircle className="h-4 w-4" />
            常见问题
          </TabsTrigger>
          <TabsTrigger value="guide">
            <BookOpen className="h-4 w-4" />
            办事指南
          </TabsTrigger>
        </TabsList>

        {/* FAQ Tab */}
        <TabsContent value="faq" className="mt-4 space-y-3">
          <div className="flex justify-end">
            <Button onClick={openCreateFaq}>
              <Plus />
              新增 FAQ
            </Button>
          </div>
          <div className="overflow-hidden rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>问题</TableHead>
                  <TableHead>分类</TableHead>
                  <TableHead>排序值</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead>更新时间</TableHead>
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
                ) : faqs.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={6} className="py-10 text-center text-muted-foreground">
                      暂无 FAQ
                    </TableCell>
                  </TableRow>
                ) : (
                  faqs.map((faq) => (
                    <TableRow key={faq.id}>
                      <TableCell className="max-w-[320px]">
                        <span
                          className={cn(
                            'line-clamp-1',
                            faq.status === 'OFFLINE' && 'text-muted-foreground',
                          )}
                          title={faq.question}
                        >
                          {faq.question}
                        </span>
                      </TableCell>
                      <TableCell>{faq.category}</TableCell>
                      <TableCell>{faq.sort_order}</TableCell>
                      <TableCell>
                        <Badge variant={STATUS_BADGE[faq.status].variant}>
                          {STATUS_BADGE[faq.status].label}
                        </Badge>
                      </TableCell>
                      <TableCell className="whitespace-nowrap text-muted-foreground">
                        {formatDateTime(faq.updated_at)}
                      </TableCell>
                      <TableCell>
                        <div className="flex justify-end gap-1">
                          <Button variant="ghost" size="sm" onClick={() => openEditFaq(faq)}>
                            <Pencil />
                            编辑
                          </Button>
                          <Button variant="ghost" size="sm" onClick={() => toggleStatus('faq', faq)}>
                            {faq.status === 'PUBLISHED' ? <EyeOff /> : <RotateCcw />}
                            {faq.status === 'PUBLISHED' ? '下架' : '上架'}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="text-destructive hover:text-destructive"
                            onClick={() => setConfirm({ kind: 'faq-delete', faq })}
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
        </TabsContent>

        {/* 指南 Tab */}
        <TabsContent value="guide" className="mt-4 space-y-3">
          <div className="flex justify-end">
            <Button onClick={openCreateGuide}>
              <Plus />
              新增指南
            </Button>
          </div>
          <div className="overflow-hidden rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>标题</TableHead>
                  <TableHead>分类</TableHead>
                  <TableHead>办理部门</TableHead>
                  <TableHead>适用角色</TableHead>
                  <TableHead>排序值</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead className="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {loading ? (
                  <TableRow>
                    <TableCell colSpan={7} className="py-10 text-center text-muted-foreground">
                      加载中…
                    </TableCell>
                  </TableRow>
                ) : guides.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={7} className="py-10 text-center text-muted-foreground">
                      暂无办事指南
                    </TableCell>
                  </TableRow>
                ) : (
                  guides.map((guide) => (
                    <TableRow key={guide.id}>
                      <TableCell className="max-w-[280px]">
                        <span
                          className={cn(
                            'line-clamp-1',
                            guide.status === 'OFFLINE' && 'text-muted-foreground',
                          )}
                          title={guide.title}
                        >
                          {guide.title}
                        </span>
                      </TableCell>
                      <TableCell>{guide.category}</TableCell>
                      <TableCell>{guide.department}</TableCell>
                      <TableCell className="max-w-[140px] truncate" title={guide.target_roles}>
                        {guide.target_roles}
                      </TableCell>
                      <TableCell>{guide.sort_order}</TableCell>
                      <TableCell>
                        <Badge variant={STATUS_BADGE[guide.status].variant}>
                          {STATUS_BADGE[guide.status].label}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        <div className="flex justify-end gap-1">
                          <Button variant="ghost" size="sm" onClick={() => openEditGuide(guide)}>
                            <Pencil />
                            编辑
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => toggleStatus('guide', guide)}
                          >
                            {guide.status === 'PUBLISHED' ? <EyeOff /> : <RotateCcw />}
                            {guide.status === 'PUBLISHED' ? '下架' : '上架'}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="text-destructive hover:text-destructive"
                            onClick={() => setConfirm({ kind: 'guide-delete', guide })}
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
        </TabsContent>
      </Tabs>

      {/* FAQ 编辑对话框 */}
      <Dialog open={faqEditorOpen} onOpenChange={setFaqEditorOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{editingFaq ? '编辑 FAQ' : '新增 FAQ'}</DialogTitle>
            <DialogDescription>问题与答案将展示在师生工作台的 FAQ 折叠面板中。</DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 py-2">
            <div className="grid gap-1.5">
              <Label htmlFor="faq-category">分类</Label>
              <Input
                id="faq-category"
                value={faqForm.category}
                onChange={(e) => setFaqForm((f) => ({ ...f, category: e.target.value }))}
                placeholder="如：奖助政策"
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="faq-question">问题</Label>
              <Input
                id="faq-question"
                value={faqForm.question}
                onChange={(e) => setFaqForm((f) => ({ ...f, question: e.target.value }))}
                placeholder="如：国家奖学金什么时候评审？"
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="faq-answer">答案</Label>
              <Textarea
                id="faq-answer"
                rows={5}
                value={faqForm.answer}
                onChange={(e) => setFaqForm((f) => ({ ...f, answer: e.target.value }))}
                placeholder="问题的完整回答"
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="faq-sort">排序权重（越小越靠前）</Label>
              <Input
                id="faq-sort"
                type="number"
                value={faqForm.sort_order}
                onChange={(e) => setFaqForm((f) => ({ ...f, sort_order: e.target.value }))}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setFaqEditorOpen(false)} disabled={saving}>
              取消
            </Button>
            <Button onClick={submitFaq} disabled={saving}>
              {saving ? '保存中…' : '保存'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 指南编辑对话框 */}
      <Dialog open={guideEditorOpen} onOpenChange={setGuideEditorOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{editingGuide ? '编辑办事指南' : '新增办事指南'}</DialogTitle>
            <DialogDescription>办理流程支持 Markdown 格式，师生端可预览并一键向 AI 追问。</DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 py-2">
            <div className="grid gap-1.5">
              <Label htmlFor="guide-title">标题</Label>
              <Input
                id="guide-title"
                value={guideForm.title}
                onChange={(e) => setGuideForm((f) => ({ ...f, title: e.target.value }))}
                placeholder="如：补办学生证"
              />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="grid gap-1.5">
                <Label htmlFor="guide-category">分类</Label>
                <Input
                  id="guide-category"
                  value={guideForm.category}
                  onChange={(e) => setGuideForm((f) => ({ ...f, category: e.target.value }))}
                  placeholder="如：证件办理"
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="guide-department">办理部门</Label>
                <Input
                  id="guide-department"
                  value={guideForm.department}
                  onChange={(e) => setGuideForm((f) => ({ ...f, department: e.target.value }))}
                  placeholder="如：教务处"
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="guide-roles">适用角色</Label>
                <Input
                  id="guide-roles"
                  value={guideForm.target_roles}
                  onChange={(e) => setGuideForm((f) => ({ ...f, target_roles: e.target.value }))}
                  placeholder="逗号分隔：STUDENT,TEACHER"
                />
              </div>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="guide-summary">摘要（可选）</Label>
              <Textarea
                id="guide-summary"
                rows={2}
                value={guideForm.summary}
                onChange={(e) => setGuideForm((f) => ({ ...f, summary: e.target.value }))}
                placeholder="一句话概括该事项与适用场景"
              />
            </div>
            <Tabs defaultValue="edit">
              <TabsList>
                <TabsTrigger value="edit">办理流程编辑</TabsTrigger>
                <TabsTrigger value="preview">预览</TabsTrigger>
              </TabsList>
              <TabsContent value="edit" className="mt-2">
                <Textarea
                  rows={10}
                  value={guideForm.process_content}
                  onChange={(e) => setGuideForm((f) => ({ ...f, process_content: e.target.value }))}
                  placeholder="办理流程支持 Markdown：所需材料、办理步骤、注意事项等"
                />
              </TabsContent>
              <TabsContent value="preview" className="mt-2">
                <div className="min-h-[200px] rounded-md border p-3">
                  {guideForm.process_content.trim() ? (
                    <SafeMarkdown content={guideForm.process_content} />
                  ) : (
                    <p className="text-sm text-muted-foreground">暂无内容可预览</p>
                  )}
                </div>
              </TabsContent>
            </Tabs>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <Label htmlFor="guide-link">外部链接（可选）</Label>
                <Input
                  id="guide-link"
                  value={guideForm.external_link}
                  onChange={(e) => setGuideForm((f) => ({ ...f, external_link: e.target.value }))}
                  placeholder="https://…"
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="guide-sort">排序权重（越小越靠前）</Label>
                <Input
                  id="guide-sort"
                  type="number"
                  value={guideForm.sort_order}
                  onChange={(e) => setGuideForm((f) => ({ ...f, sort_order: e.target.value }))}
                />
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setGuideEditorOpen(false)} disabled={saving}>
              取消
            </Button>
            <Button onClick={submitGuide} disabled={saving}>
              {saving ? '保存中…' : '保存'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 上下架 / 删除确认 */}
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
            <Button
              variant={confirm?.kind.endsWith('-delete') ? 'destructive' : 'default'}
              onClick={runConfirm}
              disabled={acting}
            >
              {acting ? '处理中…' : '确认'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}