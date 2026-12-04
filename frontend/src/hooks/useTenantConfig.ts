import { useQuery } from '@tanstack/react-query';
import { request } from '@/api/client';
import type { TenantConfig } from '@/types';

/**
 * 租户公开配置 Hook（GET /api/v1/public/tenant）。
 * react-query 缓存持有配置；租户文案在会话期内基本不变，设 5 分钟 staleTime 避免重复请求。
 */
export function useTenantConfig(): { tenant: TenantConfig | null; loading: boolean } {
  const { data, isPending } = useQuery({
    queryKey: ['tenant-config'],
    queryFn: () => request<TenantConfig>('/api/v1/public/tenant'),
    staleTime: 5 * 60 * 1000,
  });
  return { tenant: data ?? null, loading: isPending };
}