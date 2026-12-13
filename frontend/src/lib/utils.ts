import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
/**
 * 外部链接协议白名单：仅放行 http/https 绝对地址，其它（javascript:、data:、
 * 相对路径、协议相对 // 等）一律降级返回 null，调用方据此渲染为纯文本。
 */
export function safeExternalUrl(url?: string | null): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  return /^https?:\/\//i.test(trimmed) ? trimmed : null;
}