import { useState } from 'react';
import { AlertTriangle, CheckCircle2, Loader2, ShieldAlert, XCircle } from 'lucide-react';
import { ApiError, getErrorMessage } from '@/api/client';
import { cancelTask, confirmTask, type TaskResultOut } from '@/api/personal';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { toast } from '@/components/ui/toast';
import { cn } from '@/lib/utils';

export interface ConfirmationCardProps {
  taskId: string;
  actionType: string;
  title?: string;
  preview?: string;
  nonce: string;
  /** 确认执行成功（result_payload 已返回）；调用方可在此清理确认态 */
  onConfirmed?: (result: TaskResultOut) => void;
  /** 取消成功；调用方可在此清理确认态 */
  onCancel?: () => void;
  className?: string;
}

type ActionState = 'idle' | 'confirming' | 'cancelling' | 'executed' | 'cancelled';

function summarizeResult(payload: Record<string, unknown> | null): string[] {
  if (!payload) return [];
  const parts: string[] = [];
  if (payload.order_no != null) parts.push(`订单号：${String(payload.order_no)}`);
  // 执行结果可能将业务字段包裹在 data 下，兼容读取两种结构
  const data = payload.data;
  const nested =
    data && typeof data === 'object' ? (data as Record<string, unknown>).recipient_count : undefined;
  const recipientCount = nested ?? payload.recipient_count;
  if (recipientCount != null) parts.push(`通知人数：${String(recipientCount)}`);
  return parts;
}

function toActionError(err: unknown): { code: string; message: string } {
  return {
    code: err instanceof ApiError ? err.code : 'REQUEST_FAILED',
    message: getErrorMessage(err),
  };
}

/**
 * 待确认操作卡片（C-UI-CONFIRM-CARD@1）：确认只提交 {task_id, confirmation_nonce}，
 * 业务参数由后端执行器依据 task 记录完成；失败时保留卡片并展示 code+message。
 */
export function ConfirmationCard({
  taskId,
  actionType,
  title,
  preview,
  nonce,
  onConfirmed,
  onCancel,
  className,
}: ConfirmationCardProps) {
  const [state, setState] = useState<ActionState>('idle');
  const [result, setResult] = useState<TaskResultOut | null>(null);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);

  const confirmable = Boolean(taskId && nonce);
  const busy = state === 'confirming' || state === 'cancelling';
  const locked = state === 'executed' || state === 'cancelled';

  const handleConfirm = async () => {
    if (!confirmable || busy || locked) return;
    setState('confirming');
    setError(null);
    try {
      const res = await confirmTask(taskId, nonce);
      setResult(res);
      setState('executed');
      const summary = summarizeResult(res.result_payload);
      toast({
        title: '已执行',
        description: summary.length > 0 ? summary.join(' · ') : res.message ?? undefined,
      });
      onConfirmed?.(res);
    } catch (err) {
      setError(toActionError(err));
      setState('idle');
    }
  };

  const handleCancel = async () => {
    if (busy || locked) return;
    setState('cancelling');
    setError(null);
    try {
      await cancelTask(taskId);
      setState('cancelled');
      toast({ title: '已取消该操作' });
      onCancel?.();
    } catch (err) {
      setError(toActionError(err));
      setState('idle');
    }
  };

  const resultSummary = summarizeResult(result?.result_payload ?? null);

  return (
    <Card
      className={cn(
        'max-w-[95%] border-amber-500/50 bg-amber-50/60 dark:bg-amber-950/20 md:max-w-[85%]',
        className,
      )}
    >
      <CardHeader className="gap-1.5 p-3.5 pb-2">
        <div className="flex items-center gap-1.5 text-xs font-medium text-amber-700 dark:text-amber-400">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          需要确认后才会执行
          <Badge variant="outline" className="ml-auto h-4 px-1.5 text-[10px] font-normal">
            {actionType || '未知操作'}
          </Badge>
        </div>
        <CardTitle className="text-sm">{title || '待确认操作'}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2.5 p-3.5 pt-0">
        {preview && (
          <p className="whitespace-pre-wrap break-words rounded-md bg-background/80 px-2.5 py-2 text-xs leading-relaxed text-muted-foreground">
            {preview}
          </p>
        )}

        {!confirmable && (
          <p className="text-xs text-destructive">缺少任务编号或确认凭据，无法提交确认。</p>
        )}

        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-2.5 py-2 text-xs text-destructive">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <div>
              <p className="font-medium">{error.code}</p>
              <p className="text-destructive/90">{error.message}</p>
            </div>
          </div>
        )}

        {state === 'executed' && (
          <div className="flex items-start gap-2 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-2 text-xs text-emerald-700 dark:text-emerald-400">
            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <div>
              <p className="font-medium">已执行</p>
              {resultSummary.length > 0 && <p>{resultSummary.join(' · ')}</p>}
              {result?.message && <p className="text-emerald-700/80">{result.message}</p>}
            </div>
          </div>
        )}

        {state === 'cancelled' && (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <XCircle className="h-3.5 w-3.5 shrink-0" />
            该操作已取消，如需执行请重新发起。
          </p>
        )}

        <div className="flex justify-end gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void handleCancel()}
            disabled={busy || locked}
          >
            {state === 'cancelling' ? (
              <>
                <Loader2 className="animate-spin" />
                取消中…
              </>
            ) : (
              '取消'
            )}
          </Button>
          <Button
            size="sm"
            onClick={() => void handleConfirm()}
            disabled={!confirmable || busy || locked}
            title={confirmable ? undefined : '缺少任务编号或确认凭据'}
          >
            {state === 'confirming' ? (
              <>
                <Loader2 className="animate-spin" />
                执行中…
              </>
            ) : (
              '确认执行'
            )}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}