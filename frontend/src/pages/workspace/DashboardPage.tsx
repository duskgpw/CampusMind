import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Bell,
  BookOpen,
  ClipboardList,
  MessageSquarePlus,
  Send,
  Shield,
} from 'lucide-react';
import { listGuides } from '@/api/guides';
import { listNotices } from '@/api/notices';
import { listMyRequests } from '@/api/tickets';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { useTenantConfig } from '@/hooks/useTenantConfig';
import { useAuthStore } from '@/stores/authStore';
import type { RequestStatus } from '@/types';

const ACTIVE_STATUS_LABEL: Record<RequestStatus, string> = {
  PENDING: '待处理',
  IN_PROGRESS: '处理中',
  COMPLETED: '已完成',
  REJECTED: '已驳回',
};

function formatDate(value: string): string {
  return new Date(value).toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' });
}

export default function DashboardPage() {
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const { tenant } = useTenantConfig();
  const [question, setQuestion] = useState('');

  const noticesQuery = useQuery({
    queryKey: ['notices', 'dashboard'],
    queryFn: () => listNotices({ page: 1, page_size: 5 }),
  });
  const guidesQuery = useQuery({
    queryKey: ['guides', 'dashboard'],
    queryFn: () => listGuides({ page: 1, page_size: 6 }),
  });
  const requestsQuery = useQuery({
    queryKey: ['service-requests', 'my', 'dashboard'],
    queryFn: () => listMyRequests({ page: 1, page_size: 50 }),
  });

  // 进行中 = 待处理或处理中；列表按创建时间倒序，取前 50 条足以反映近期请求
  const activeRequests = (requestsQuery.data?.items ?? []).filter(
    (r) => r.status === 'PENDING' || r.status === 'IN_PROGRESS',
  );

  const notices = noticesQuery.data?.items ?? [];
  const guides = guidesQuery.data?.items ?? [];
  const suggested = tenant?.suggested_questions ?? [];

  const askAI = (text: string) => {
    const q = text.trim();
    if (!q) return;
    navigate(`/app/chat?q=${encodeURIComponent(q)}`);
  };

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      {/* 租户欢迎横幅 */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1.5">
              <CardTitle className="text-xl">
                {tenant?.welcome_title ?? `你好，${user?.display_name ?? ''}`}
              </CardTitle>
              {tenant?.welcome_message && (
                <CardDescription className="max-w-2xl">{tenant.welcome_message}</CardDescription>
              )}
            </div>
            {user?.role === 'ADMIN' && (
              <Button variant="outline" size="sm" onClick={() => navigate('/admin')}>
                <Shield className="h-4 w-4 shrink-0" />
                管理后台
              </Button>
            )}
          </div>
        </CardHeader>
      </Card>

      {/* AI 快捷提问（跳转对话页带预填问题 /app/chat?q=...） */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <MessageSquarePlus className="h-4 w-4 shrink-0" />
            AI 智能助手
          </CardTitle>
          <CardDescription>输入问题，AI 将结合校园知识库为你解答</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              askAI(question);
            }}
          >
            <Input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="例如：国家奖学金的申请条件是什么？"
              aria-label="向 AI 提问"
            />
            <Button type="submit" disabled={!question.trim()}>
              <Send className="h-4 w-4 shrink-0" />
              提问
            </Button>
          </form>
          {suggested.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {suggested.map((q) => (
                <Button
                  key={q}
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-8 rounded-full"
                  onClick={() => askAI(q)}
                >
                  {q}
                </Button>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        {/* 最新通知卡片 */}
        <Card className="lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <CardTitle className="flex items-center gap-2 text-base">
              <Bell className="h-4 w-4 shrink-0" />
              最新通知
            </CardTitle>
            <Button variant="ghost" size="sm" onClick={() => navigate('/app/notices')}>
              更多
              <ArrowRight className="h-4 w-4 shrink-0" />
            </Button>
          </CardHeader>
          <CardContent className="space-y-1">
            {noticesQuery.isPending ? (
              Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)
            ) : noticesQuery.isError ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                通知加载失败，请稍后重试
              </p>
            ) : notices.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">暂无通知</p>
            ) : (
              notices.map((n) => (
                <button
                  key={n.id}
                  type="button"
                  className="flex w-full items-center gap-2 rounded-md p-2 text-left transition-colors hover:bg-accent/50"
                  onClick={() => navigate('/app/notices')}
                >
                  {n.is_pinned && (
                    <Badge variant="secondary" className="shrink-0">
                      置顶
                    </Badge>
                  )}
                  <Badge variant="outline" className="shrink-0">
                    {n.category}
                  </Badge>
                  <span className="truncate text-sm font-medium">{n.title}</span>
                  <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                    {formatDate(n.published_at)}
                  </span>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        {/* 进行中请求提醒 */}
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <CardTitle className="flex items-center gap-2 text-base">
              <ClipboardList className="h-4 w-4 shrink-0" />
              我的请求
            </CardTitle>
            <Button variant="ghost" size="sm" onClick={() => navigate('/app/requests')}>
              全部
              <ArrowRight className="h-4 w-4 shrink-0" />
            </Button>
          </CardHeader>
          <CardContent className="space-y-2">
            {requestsQuery.isPending ? (
              Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)
            ) : activeRequests.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">暂无进行中的服务请求</p>
            ) : (
              <>
                <p className="text-sm text-muted-foreground">
                  你有 <span className="font-medium text-foreground">{activeRequests.length}</span>{' '}
                  条进行中的请求
                </p>
                {activeRequests.slice(0, 3).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    className="flex w-full items-center gap-2 rounded-md p-2 text-left transition-colors hover:bg-accent/50"
                    onClick={() => navigate('/app/requests')}
                  >
                    <span className="truncate text-sm">{r.title}</span>
                    <Badge
                      variant={r.status === 'PENDING' ? 'secondary' : 'default'}
                      className="ml-auto shrink-0"
                    >
                      {ACTIVE_STATUS_LABEL[r.status]}
                    </Badge>
                  </button>
                ))}
              </>
            )}
          </CardContent>
        </Card>
      </div>

      {/* 指南快捷入口 */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-2 text-base">
            <BookOpen className="h-4 w-4 shrink-0" />
            办事指南
          </CardTitle>
          <Button variant="ghost" size="sm" onClick={() => navigate('/app/guides')}>
            全部
            <ArrowRight className="h-4 w-4 shrink-0" />
          </Button>
        </CardHeader>
        <CardContent>
          {guidesQuery.isPending ? (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          ) : guidesQuery.isError ? (
            <p className="py-4 text-center text-sm text-muted-foreground">指南加载失败，请稍后重试</p>
          ) : guides.length === 0 ? (
            <p className="py-4 text-center text-sm text-muted-foreground">暂无办事指南</p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {guides.map((g) => (
                <button
                  key={g.id}
                  type="button"
                  className="flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition-colors hover:bg-accent/50"
                  onClick={() => navigate('/app/guides')}
                >
                  <span className="text-sm font-medium">{g.title}</span>
                  <span className="text-xs text-muted-foreground">
                    {g.department} · {g.category}
                  </span>
                </button>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}