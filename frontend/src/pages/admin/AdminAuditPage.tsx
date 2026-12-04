import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { request } from '@/api/client';
import type { PageData } from '@/types';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';

const PAGE_SIZE = 20;

// 审计日志结构对齐 DATABASE_DESIGN.md §3.16 audit_logs（detail 由后端脱敏）
interface AuditLog {
  id: string;
  actor_id: string;
  actor_name?: string | null;
  action: string;
  target_type: string;
  target_id: string | null;
  detail: Record<string, unknown>;
  ip_address: string | null;
  created_at: string;
}

function fetchAuditLogs(page: number): Promise<PageData<AuditLog>> {
  return request<PageData<AuditLog>>('/api/v1/admin/audit-logs', {
    params: { page, page_size: PAGE_SIZE },
  });
}

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-CN', { hour12: false });
}

function formatDetail(detail: Record<string, unknown> | null | undefined): string {
  if (!detail || Object.keys(detail).length === 0) return '—';
  try {
    return JSON.stringify(detail);
  } catch {
    return '—';
  }
}

export default function AdminAuditPage() {
  const [page, setPage] = useState(1);

  const { data, isPending, isError } = useQuery({
    queryKey: ['audit-logs', page],
    queryFn: () => fetchAuditLogs(page),
  });

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const items = data?.items ?? [];

  return (
    <div className="space-y-4 p-4 md:p-6">
      <h1 className="text-xl font-semibold">审计日志</h1>
      <p className="text-sm text-muted-foreground">
        记录管理后台全部重要管理动作（detail 已脱敏），按时间倒序展示。
      </p>

      {isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : isError ? (
        <div className="rounded-lg border border-dashed p-10 text-center text-sm text-muted-foreground">
          审计日志加载失败，请稍后重试
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-lg border border-dashed p-10 text-center text-sm text-muted-foreground">
          暂无审计记录
        </div>
      ) : (
        <div className="rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="whitespace-nowrap">时间</TableHead>
                <TableHead>操作人</TableHead>
                <TableHead>动作</TableHead>
                <TableHead>目标</TableHead>
                <TableHead className="max-w-[320px]">详情</TableHead>
                <TableHead>IP</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((log) => (
                <TableRow key={log.id}>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {fmtTime(log.created_at)}
                  </TableCell>
                  <TableCell className="font-medium">
                    {log.actor_name ?? log.actor_id}
                  </TableCell>
                  <TableCell>
                    <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                      {log.action}
                    </code>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {log.target_type}
                    {log.target_id ? ` · ${log.target_id.slice(0, 8)}` : ''}
                  </TableCell>
                  <TableCell className="max-w-[320px]">
                    <span className="block truncate font-mono text-xs text-muted-foreground">
                      {formatDetail(log.detail)}
                    </span>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {log.ip_address ?? '—'}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {/* 分页 */}
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">
          共 {total} 条 · 第 {page}/{totalPages} 页
        </span>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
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
    </div>
  );
}