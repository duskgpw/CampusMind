import { useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  AlertTriangle,
  Coins,
  Loader2,
  RefreshCw,
  Sparkles,
} from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  getUsageStats,
  type UsageBreakdownRow,
  type UsageByDay,
  type UsageByModel,
} from '@/api/adminUsage';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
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

type Days = 7 | 30;

function fmtInt(n: number | null | undefined): string {
  return typeof n === 'number' ? n.toLocaleString('zh-CN') : '—';
}

/** cost_cents（分）→ 元，保留两位小数 */
function fmtYuan(cents: number | null | undefined): string {
  return typeof cents === 'number' ? `¥${(cents / 100).toFixed(2)}` : '—';
}

interface TotalCard {
  label: string;
  value: string;
  hint?: string;
}

export default function AdminAiUsagePage() {
  const [days, setDays] = useState<Days>(7);
  const { data, isPending, isError, error, isFetching, refetch } = useQuery({
    queryKey: ['ai-usage-stats', days],
    queryFn: () => getUsageStats(days),
  });

  const totals = data?.totals;
  const totalCards: TotalCard[] = totals
    ? [
        { label: '总请求数', value: fmtInt(totals.requests) },
        { label: '成功', value: fmtInt(totals.success) },
        { label: '失败', value: fmtInt(totals.failed) },
        { label: '输入 Token', value: fmtInt(totals.prompt_tokens) },
        { label: '输出 Token', value: fmtInt(totals.completion_tokens) },
        { label: '预估费用(元)', value: fmtYuan(totals.cost_cents) },
      ]
    : [];

  const byModel: UsageByModel[] = data?.by_model ?? [];
  const byDay: UsageByDay[] = data?.by_day ?? [];

  return (
    <div className="mx-auto w-full max-w-6xl space-y-4 p-4 md:p-6">
      {/* 页头 + 天数切换 */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Activity className="h-5 w-5 text-primary" />
          <div>
            <h1 className="text-lg font-semibold md:text-xl">AI 用量看板</h1>
            <p className="text-sm text-muted-foreground">
              本租户 AI 调用量、Token 与费用统计（只读聚合，不含聊天正文）
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Select value={String(days)} onValueChange={(v) => setDays(Number(v) as Days)}>
            <SelectTrigger className="w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="7">近 7 天</SelectItem>
              <SelectItem value="30">近 30 天</SelectItem>
            </SelectContent>
          </Select>
          <Button
            variant="outline"
            size="icon"
            onClick={() => void refetch()}
            disabled={isFetching}
            title="刷新"
          >
            {isFetching ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
          </Button>
        </div>
      </div>

      {/* 错误态 */}
      {isError ? (
        <Card className="border-destructive/40 bg-destructive/5">
          <CardContent className="flex items-center justify-between gap-3 py-6 text-sm text-destructive">
            <span className="flex items-center gap-2 break-all">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              加载用量统计失败：{getErrorMessage(error)}
            </span>
            <Button variant="outline" size="sm" onClick={() => void refetch()}>
              重试
            </Button>
          </CardContent>
        </Card>
      ) : (
        <>
          {/* totals 卡片 */}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            {isPending
              ? Array.from({ length: 6 }).map((_, i) => (
                  <Skeleton key={i} className="h-24 rounded-lg" />
                ))
              : totalCards.map((c) => (
                  <Card key={c.label}>
                    <CardHeader className="pb-1">
                      <CardDescription className="text-xs">{c.label}</CardDescription>
                    </CardHeader>
                    <CardContent>
                      <div className="text-xl font-semibold tabular-nums">{c.value}</div>
                      {c.hint && <p className="mt-0.5 text-xs text-muted-foreground">{c.hint}</p>}
                    </CardContent>
                  </Card>
                ))}
          </div>

          {/* 范围提示 */}
          {data && (
            <p className="text-xs text-muted-foreground">
              统计区间：{data.range.start} ~ {data.range.end}（近 {data.range.days} 天）
            </p>
          )}

          {/* by_model */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="h-4 w-4" />
                按模型统计
              </CardTitle>
              <CardDescription>各模型调用量、成功率与费用分布</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="overflow-hidden rounded-lg border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>模型</TableHead>
                      <TableHead className="text-right">请求</TableHead>
                      <TableHead className="text-right">成功</TableHead>
                      <TableHead className="text-right">失败</TableHead>
                      <TableHead className="text-right">输入 Token</TableHead>
                      <TableHead className="text-right">输出 Token</TableHead>
                      <TableHead className="text-right">费用(元)</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {isPending ? (
                      Array.from({ length: 3 }).map((_, i) => (
                        <TableRow key={i}>
                          {Array.from({ length: 7 }).map((__, j) => (
                            <TableCell key={j}>
                              <Skeleton className="h-4 w-full" />
                            </TableCell>
                          ))}
                        </TableRow>
                      ))
                    ) : byModel.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={7} className="py-8 text-center text-sm text-muted-foreground">
                          —
                        </TableCell>
                      </TableRow>
                    ) : (
                      byModel.map((row) => (
                        <UsageRow key={`model-${row.model_name}`} row={row}>
                          <TableCell className="font-mono text-xs">{row.model_name || '—'}</TableCell>
                        </UsageRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </div>
            </CardContent>
          </Card>

          {/* by_day */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Coins className="h-4 w-4" />
                按日统计
              </CardTitle>
              <CardDescription>Asia/Shanghai 自然日用量（缺失日不补零）</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="overflow-hidden rounded-lg border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>日期</TableHead>
                      <TableHead className="text-right">请求</TableHead>
                      <TableHead className="text-right">成功</TableHead>
                      <TableHead className="text-right">失败</TableHead>
                      <TableHead className="text-right">输入 Token</TableHead>
                      <TableHead className="text-right">输出 Token</TableHead>
                      <TableHead className="text-right">费用(元)</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {isPending ? (
                      Array.from({ length: 3 }).map((_, i) => (
                        <TableRow key={i}>
                          {Array.from({ length: 7 }).map((__, j) => (
                            <TableCell key={j}>
                              <Skeleton className="h-4 w-full" />
                            </TableCell>
                          ))}
                        </TableRow>
                      ))
                    ) : byDay.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={7} className="py-8 text-center text-sm text-muted-foreground">
                          —
                        </TableCell>
                      </TableRow>
                    ) : (
                      byDay.map((row) => (
                        <UsageRow key={`day-${row.usage_date}`} row={row}>
                          <TableCell className="whitespace-nowrap text-xs">
                            {row.usage_date || '—'}
                          </TableCell>
                        </UsageRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

/** by_model / by_day 共用的数值行（首列由调用方注入） */
function UsageRow({ row, children }: { row: UsageBreakdownRow; children: ReactNode }) {
  return (
    <TableRow>
      {children}
      <TableCell className="text-right text-sm tabular-nums">{fmtInt(row.requests)}</TableCell>
      <TableCell className="text-right text-sm tabular-nums">{fmtInt(row.success)}</TableCell>
      <TableCell className="text-right text-sm tabular-nums">{fmtInt(row.failed)}</TableCell>
      <TableCell className="text-right text-sm tabular-nums">{fmtInt(row.prompt_tokens)}</TableCell>
      <TableCell className="text-right text-sm tabular-nums">{fmtInt(row.completion_tokens)}</TableCell>
      <TableCell className="text-right text-sm tabular-nums">{fmtYuan(row.cost_cents)}</TableCell>
    </TableRow>
  );
}