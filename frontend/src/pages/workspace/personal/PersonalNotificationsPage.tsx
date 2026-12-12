import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCheck } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationOut,
} from '@/api/personal';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { useToast } from '@/components/ui/toast';

const PAGE_SIZE = 10;

const NOTICE_TYPE_LABEL: Record<string, string> = {
  system: '系统',
  task: '任务',
  schedule: '日程',
  academic: '教务',
  service: '服务',
};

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

export default function PersonalNotificationsPage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const [unreadOnly, setUnreadOnly] = useState(true);
  const [page, setPage] = useState(1);

  const listQuery = useQuery({
    queryKey: ['personal', 'notifications', page, unreadOnly],
    queryFn: () =>
      listNotifications({ page, page_size: PAGE_SIZE, unread_only: unreadOnly || undefined }),
  });

  const readOneMutation = useMutation({
    mutationFn: (notificationId: string) => markNotificationRead(notificationId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['personal', 'notifications'] });
    },
    onError: (err) => {
      toast({ title: '标记失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const readAllMutation = useMutation({
    mutationFn: () => markAllNotificationsRead(),
    onSuccess: (result) => {
      toast({
        title: '已全部标为已读',
        description: `本次更新 ${result.updated_count} 条通知`,
      });
      setPage(1);
      void queryClient.invalidateQueries({ queryKey: ['personal', 'notifications'] });
    },
    onError: (err) => {
      toast({ title: '操作失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const items: NotificationOut[] = listQuery.data?.items ?? [];
  const total = listQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const unreadCount = items.filter((item) => item.read_at === null).length;

  return (
    <div className="mx-auto w-full max-w-3xl space-y-6 p-4 md:p-6">
      <h1 className="text-xl font-semibold">我的通知</h1>

      <Card>
        <CardHeader className="flex flex-row items-start justify-between space-y-0">
          <div className="space-y-1.5">
            <CardTitle className="text-base">通知列表</CardTitle>
            <CardDescription>
              {total > 0
                ? `共 ${total} 条 · 当前页未读 ${unreadCount} 条`
                : '这里会收到任务、日程与系统提醒'}
            </CardDescription>
          </div>
          <Button
            variant="outline"
            size="sm"
            disabled={readAllMutation.isPending}
            onClick={() => readAllMutation.mutate()}
          >
            <CheckCheck className="h-4 w-4 shrink-0" />
            {readAllMutation.isPending ? '处理中…' : '全部标为已读'}
          </Button>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex items-center gap-2">
            <Switch
              id="unread-only"
              checked={unreadOnly}
              onCheckedChange={(checked) => {
                setUnreadOnly(checked);
                setPage(1);
              }}
            />
            <label htmlFor="unread-only" className="cursor-pointer text-sm">
              仅看未读
            </label>
          </div>

          {listQuery.isPending ? (
            Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-20 w-full" />)
          ) : listQuery.isError ? (
            <ErrorState
              message={getErrorMessage(listQuery.error)}
              onRetry={() => void listQuery.refetch()}
            />
          ) : items.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">
              {unreadOnly ? '没有未读通知' : '暂无通知'}
            </p>
          ) : (
            <>
              <div className="divide-y divide-border">
                {items.map((item) => {
                  const unread = item.read_at === null;
                  return (
                    <div key={item.id} className="flex flex-wrap items-start gap-2 py-4">
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          {unread && (
                            <span
                              className="h-2 w-2 shrink-0 rounded-full bg-primary"
                              aria-label="未读"
                            />
                          )}
                          <Badge variant="outline">
                            {NOTICE_TYPE_LABEL[item.notice_type] ?? item.notice_type}
                          </Badge>
                          <span className="text-xs text-muted-foreground">
                            {formatDateTime(item.published_at ?? item.created_at)}
                          </span>
                          {item.sender_name && (
                            <span className="text-xs text-muted-foreground">
                              · {item.sender_name}
                            </span>
                          )}
                        </div>
                        <p className={`text-sm ${unread ? 'font-semibold' : 'font-medium'}`}>
                          {item.title}
                        </p>
                        <p className="whitespace-pre-wrap break-words text-sm text-muted-foreground">
                          {item.content}
                        </p>
                      </div>
                      {unread && (
                        <Button
                          variant="outline"
                          size="sm"
                          className="shrink-0"
                          disabled={readOneMutation.isPending}
                          onClick={() => readOneMutation.mutate(item.id)}
                        >
                          标为已读
                        </Button>
                      )}
                    </div>
                  );
                })}
              </div>
              <div className="flex items-center justify-between pt-2">
                <span className="text-sm text-muted-foreground">
                  共 {total} 条 · 第 {page}/{totalPages} 页
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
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
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}