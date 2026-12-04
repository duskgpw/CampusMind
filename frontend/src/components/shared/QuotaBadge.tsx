import { Zap } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import type { QuotaSummary } from '@/types';

export interface QuotaBadgeProps {
  quota: QuotaSummary | null;
  className?: string;
}

/** 实时额度徽章:剩余 ≤20% 黄色预警、耗尽红色;ADMIN(不限额)显示"额度不限" */
export function QuotaBadge({ quota, className }: QuotaBadgeProps) {
  if (!quota) {
    return <Skeleton className={cn('h-5 w-28 rounded-md', className)} />;
  }

  if (quota.is_unlimited) {
    return (
      <Badge variant="secondary" className={cn('gap-1', className)}>
        <Zap className="h-3 w-3" />
        额度不限
      </Badge>
    );
  }

  const remaining = quota.remaining_today ?? 0;
  const dailyLimit = quota.daily_limit ?? 0;
  const exhausted = remaining <= 0;
  const low = !exhausted && dailyLimit > 0 && remaining <= Math.ceil(dailyLimit * 0.2);

  return (
    <Badge
      variant={exhausted ? 'destructive' : 'secondary'}
      className={cn(
        'gap-1',
        low && 'border-amber-500 bg-amber-500/10 text-amber-600 dark:text-amber-400',
        className,
      )}
    >
      <Zap className="h-3 w-3" />
      {exhausted ? '今日额度已用完' : `今日剩余 ${remaining}/${dailyLimit}`}
    </Badge>
  );
}