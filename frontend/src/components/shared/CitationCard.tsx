import { ExternalLink, FileText } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { cn, safeExternalUrl } from '@/lib/utils';
import type { Citation } from '@/types';

export interface CitationCardProps {
  citation: Citation;
  /** 展示序号(从 0 起,UI 显示为 1 起) */
  index?: number;
  className?: string;
}

/** AI 回答的可点击来源卡片:标题/发布单位/发布日期/原文摘要,有官网链接时可跳转 */
export function CitationCard({ citation, index, className }: CitationCardProps) {
  // 非 http(s) 链接（javascript:、data: 等）降级为纯文本，避免 XSS/协议注入
  const safeUrl = safeExternalUrl(citation.source_url);
  const header = (
    <>
      {(typeof citation.index === 'number' || typeof index === 'number') && (
        <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-primary/10 text-[10px] font-semibold text-primary">
          {citation.index ?? (index ?? 0) + 1}
        </span>
      )}
      <FileText className="h-3.5 w-3.5 shrink-0" />
      <span className="truncate">{citation.title}</span>
      {safeUrl && <ExternalLink className="h-3 w-3 shrink-0 opacity-70" />}
    </>
  );

  return (
    <div
      className={cn(
        'rounded-lg border bg-muted/40 px-3 py-2.5 text-xs transition-colors',
        className,
      )}
    >
      {safeUrl ? (
        <a
          href={safeUrl}
          target="_blank"
          rel="noopener noreferrer"
          title={citation.title}
          className="flex items-center gap-1.5 font-medium text-primary hover:underline"
        >
          {header}
        </a>
      ) : (
        <div className="flex items-center gap-1.5 font-medium" title={citation.title}>
          {header}
        </div>
      )}
      <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
        {citation.scope && (
          <Badge
            variant="outline"
            className={cn(
              'h-4 px-1.5 text-[10px] font-normal',
              citation.scope === 'PUBLIC'
                ? 'border-primary/30 text-primary'
                : 'border-emerald-500/40 text-emerald-600',
            )}
          >
            {citation.scope === 'PUBLIC' ? '公共知识库' : '我的知识库'}
          </Badge>
        )}
        {citation.publisher && (
          <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal">
            {citation.publisher}
          </Badge>
        )}
        {citation.published_at && (
          <span>发布于 {citation.published_at.slice(0, 10)}</span>
        )}
      </div>
      {citation.snippet && (
        <p className="mt-1.5 line-clamp-3 leading-relaxed text-muted-foreground">
          {citation.snippet}
        </p>
      )}
    </div>
  );
}