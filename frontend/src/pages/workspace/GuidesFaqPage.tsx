import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Bot, HelpCircle, Search } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import { listFaqs, listGuides } from '@/api/guides';
import { SafeMarkdown } from '@/components/shared/SafeMarkdown';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from '@/components/ui/accordion';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import type { ServiceGuide } from '@/types';

const PAGE_SIZE = 9;

const ROLE_LABEL: Record<string, string> = {
  STUDENT: '学生',
  TEACHER: '教师',
  ADMIN: '管理员',
};

function roleLabel(value: string): string {
  if (!value) return '全校师生';
  return value
    .split(/[,;，；]/)
    .map((s) => ROLE_LABEL[s.trim()] ?? s.trim())
    .filter(Boolean)
    .join('、');
}

interface Filters {
  keyword: string;
  category: string; // 'ALL' 表示不筛选
}

function FilterBar({
  draftKeyword,
  onKeywordChange,
  draftCategory,
  onCategoryChange,
  categories,
  onApply,
}: {
  draftKeyword: string;
  onKeywordChange: (v: string) => void;
  draftCategory: string;
  onCategoryChange: (v: string) => void;
  categories: string[];
  onApply: () => void;
}) {
  return (
    <div className="flex flex-col gap-2 sm:flex-row">
      <Input
        value={draftKeyword}
        onChange={(e) => onKeywordChange(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && onApply()}
        placeholder="搜索关键词"
        className="sm:max-w-xs"
      />
      <Select value={draftCategory} onValueChange={onCategoryChange}>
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
      <Button variant="outline" onClick={onApply}>
        <Search className="h-4 w-4 shrink-0" />
        筛选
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

function GuidesTab() {
  const navigate = useNavigate();
  const [draftKeyword, setDraftKeyword] = useState('');
  const [draftCategory, setDraftCategory] = useState('ALL');
  const [filters, setFilters] = useState<Filters>({ keyword: '', category: 'ALL' });
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<ServiceGuide | null>(null);

  const listQuery = useQuery({
    queryKey: ['guides', 'list', page, filters],
    queryFn: () =>
      listGuides({
        page,
        page_size: PAGE_SIZE,
        keyword: filters.keyword || undefined,
        category: filters.category === 'ALL' ? undefined : filters.category,
      }),
  });

  const items = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const categories = Array.from(new Set(items.map((g) => g.category)));

  const applyFilters = () => {
    setFilters({ keyword: draftKeyword.trim(), category: draftCategory });
    setPage(1);
  };

  // 跳转对话页：q 预填问题（挂载后自动发送），guide_context_id 作为办事指南上下文随下一次发送传递
  const askGuide = (guide: ServiceGuide) => {
    const q = `请介绍一下「${guide.title}」的办理流程和所需材料`;
    navigate(
      `/app/chat?q=${encodeURIComponent(q)}&guide_context_id=${encodeURIComponent(guide.id)}`,
    );
  };

  return (
    <div className="space-y-4">
      <FilterBar
        draftKeyword={draftKeyword}
        onKeywordChange={setDraftKeyword}
        draftCategory={draftCategory}
        onCategoryChange={setDraftCategory}
        categories={categories}
        onApply={applyFilters}
      />

      {listQuery.isPending ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-36 w-full" />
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
        <p className="py-10 text-center text-sm text-muted-foreground">没有符合条件的办事指南</p>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {items.map((guide) => (
              <button
                key={guide.id}
                type="button"
                className="flex h-full flex-col gap-2 rounded-lg border p-4 text-left transition-colors hover:bg-accent/50"
                onClick={() => setSelected(guide)}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline">{guide.category}</Badge>
                  <Badge variant="secondary">{guide.department}</Badge>
                </div>
                <span className="font-medium">{guide.title}</span>
                {guide.summary && (
                  <p className="line-clamp-3 text-sm text-muted-foreground">{guide.summary}</p>
                )}
                <span className="mt-auto text-xs text-muted-foreground">
                  适用：{roleLabel(guide.target_roles)}
                </span>
              </button>
            ))}
          </div>
          <Pagination page={page} total={total} totalPages={totalPages} onPageChange={setPage} />
        </>
      )}

      {/* 指南详情抽屉 */}
      <Sheet open={selected !== null} onOpenChange={(o) => !o && setSelected(null)}>
        <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
          {selected && (
            <>
              <SheetHeader>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline">{selected.category}</Badge>
                  <Badge variant="secondary">{selected.department}</Badge>
                </div>
                <SheetTitle>{selected.title}</SheetTitle>
                <SheetDescription>适用对象：{roleLabel(selected.target_roles)}</SheetDescription>
              </SheetHeader>
              <div className="space-y-4 px-1 pb-6">
                {selected.summary && (
                  <p className="rounded-md bg-muted p-3 text-sm">{selected.summary}</p>
                )}
                <SafeMarkdown content={selected.process_content} />
                {selected.external_link && (
                  <a
                    href={selected.external_link}
                    target="_blank"
                    rel="noreferrer"
                    className="block break-all text-sm text-primary underline underline-offset-4"
                  >
                    相关链接：{selected.external_link}
                  </a>
                )}
                <Button className="w-full" onClick={() => askGuide(selected)}>
                  <Bot className="h-4 w-4 shrink-0" />
                  就此事项向 AI 提问
                </Button>
              </div>
            </>
          )}
        </SheetContent>
      </Sheet>
    </div>
  );
}

function FaqsTab() {
  const [draftKeyword, setDraftKeyword] = useState('');
  const [draftCategory, setDraftCategory] = useState('ALL');
  const [filters, setFilters] = useState<Filters>({ keyword: '', category: 'ALL' });

  const listQuery = useQuery({
    queryKey: ['faqs', 'list', filters],
    queryFn: () =>
      listFaqs({
        keyword: filters.keyword || undefined,
        category: filters.category === 'ALL' ? undefined : filters.category,
      }),
  });

  const items = listQuery.data ?? [];
  const categories = Array.from(new Set(items.map((f) => f.category)));

  const applyFilters = () => {
    setFilters({ keyword: draftKeyword.trim(), category: draftCategory });
  };

  return (
    <div className="space-y-4">
      <FilterBar
        draftKeyword={draftKeyword}
        onKeywordChange={setDraftKeyword}
        draftCategory={draftCategory}
        onCategoryChange={setDraftCategory}
        categories={categories}
        onApply={applyFilters}
      />

      {listQuery.isPending ? (
        <div className="space-y-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-14 w-full" />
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
        <p className="py-10 text-center text-sm text-muted-foreground">没有符合条件的常见问题</p>
      ) : (
        <Accordion type="single" collapsible className="w-full">
          {items.map((faq) => (
            <AccordionItem key={faq.id} value={faq.id}>
              <AccordionTrigger className="text-left">
                <span className="flex-1">
                  <span className="mr-2 text-xs text-muted-foreground">[{faq.category}]</span>
                  {faq.question}
                </span>
              </AccordionTrigger>
              <AccordionContent>
                <div className="text-sm">
                  <SafeMarkdown content={faq.answer} />
                </div>
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      )}
    </div>
  );
}

export default function GuidesFaqPage() {
  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <h1 className="text-xl font-semibold">办事指南与常见问题</h1>
      <Tabs defaultValue="guides" className="space-y-4">
        <TabsList>
          <TabsTrigger value="guides">办事指南</TabsTrigger>
          <TabsTrigger value="faqs">
            <HelpCircle className="h-4 w-4 shrink-0" />
            常见问题
          </TabsTrigger>
        </TabsList>
        <TabsContent value="guides" className="mt-4">
          <GuidesTab />
        </TabsContent>
        <TabsContent value="faqs" className="mt-4">
          <FaqsTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}