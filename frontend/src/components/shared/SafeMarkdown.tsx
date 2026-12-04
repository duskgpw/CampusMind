import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize';
import { cn } from '@/lib/utils';

// 仅放行 http/https 链接协议，拦截 javascript: 等；标签白名单由 defaultSchema 控制（脚本类标签一律剔除）
const sanitizeSchema = {
  ...defaultSchema,
  protocols: {
    ...defaultSchema.protocols,
    href: ['http', 'https'],
  },
};

export interface SafeMarkdownProps {
  content: string;
  className?: string;
}

/** Markdown 安全渲染容器：react-markdown + remark-gfm + rehype-sanitize 净化 */
export function SafeMarkdown({ content, className }: SafeMarkdownProps) {
  return (
    <div className={cn('markdown-body', className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[rehypeSanitize, sanitizeSchema]]}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}