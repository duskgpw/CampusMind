import { Suspense, lazy, useEffect } from 'react';
import { Navigate, Outlet, Route, Routes } from 'react-router-dom';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { WorkspaceLayout } from '@/components/layout/WorkspaceLayout';
import { Skeleton } from '@/components/ui/skeleton';
import { Toaster } from '@/components/ui/toast';
import { useAuthStore } from '@/stores/authStore';

// 页面组件（T13~T16 交付，统一 default export；路由级代码分割）
const LoginPage = lazy(() => import('@/pages/auth/LoginPage'));
const RegisterPage = lazy(() => import('@/pages/auth/RegisterPage'));
const DashboardPage = lazy(() => import('@/pages/workspace/DashboardPage'));
const ChatPage = lazy(() => import('@/pages/workspace/ChatPage'));
const NoticesPage = lazy(() => import('@/pages/workspace/NoticesPage'));
const GuidesFaqPage = lazy(() => import('@/pages/workspace/GuidesFaqPage'));
const ServiceRequestsPage = lazy(() => import('@/pages/workspace/ServiceRequestsPage'));
const ProfilePage = lazy(() => import('@/pages/workspace/ProfilePage'));
const AdminUsersPage = lazy(() => import('@/pages/admin/AdminUsersPage'));
const AdminAuditPage = lazy(() => import('@/pages/admin/AdminAuditPage'));
const AdminKnowledgePage = lazy(() => import('@/pages/admin/AdminKnowledgePage'));
const AdminNoticesPage = lazy(() => import('@/pages/admin/AdminNoticesPage'));
const AdminGuidesPage = lazy(() => import('@/pages/admin/AdminGuidesPage'));
const AdminTicketsPage = lazy(() => import('@/pages/admin/AdminTicketsPage'));
const AdminModelsQuotasPage = lazy(() => import('@/pages/admin/AdminModelsQuotasPage'));

function PageFallback() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center">
      <Skeleton className="h-8 w-44" />
    </div>
  );
}

/** 登录守卫：无 token 跳 /login；token 存在但 user 未恢复时先静默 fetchMe */
function RequireAuth() {
  const token = useAuthStore((s) => s.token);
  const user = useAuthStore((s) => s.user);
  const fetchMe = useAuthStore((s) => s.fetchMe);

  useEffect(() => {
    // 401 时 client 已清理 token 并跳转登录页，此处避免未处理的 rejection
    if (token && !user) void fetchMe().catch(() => undefined);
  }, [token, user, fetchMe]);

  if (!token) return <Navigate to="/login" replace />;
  if (!user) return <PageFallback />;
  return <Outlet />;
}

/** 管理员守卫：仅 ADMIN 可入 /admin/*（RequireAuth 已保证 user 就绪） */
function RequireAdmin() {
  const user = useAuthStore((s) => s.user);
  if (!user) return <PageFallback />;
  if (user.role !== 'ADMIN') return <Navigate to="/app" replace />;
  return <Outlet />;
}

export default function App() {
  return (
    <Suspense fallback={<PageFallback />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />

        {/* 师生工作台 */}
        <Route element={<RequireAuth />}>
          <Route
            path="/app"
            element={
              <WorkspaceLayout>
                <Outlet />
              </WorkspaceLayout>
            }
          >
            <Route index element={<DashboardPage />} />
            <Route path="chat" element={<ChatPage />} />
            <Route path="notices" element={<NoticesPage />} />
            <Route path="guides" element={<GuidesFaqPage />} />
            <Route path="requests" element={<ServiceRequestsPage />} />
            <Route path="profile" element={<ProfilePage />} />
          </Route>
        </Route>

        {/* 管理后台（仅 ADMIN） */}
        <Route element={<RequireAuth />}>
          <Route element={<RequireAdmin />}>
            <Route
              path="/admin"
              element={
                <AdminLayout>
                  <Outlet />
                </AdminLayout>
              }
            >
              <Route index element={<Navigate to="/admin/users" replace />} />
              <Route path="users" element={<AdminUsersPage />} />
              <Route path="knowledge" element={<AdminKnowledgePage />} />
              <Route path="notices" element={<AdminNoticesPage />} />
              <Route path="guides" element={<AdminGuidesPage />} />
              <Route path="tickets" element={<AdminTicketsPage />} />
              <Route path="models" element={<AdminModelsQuotasPage />} />
              <Route path="audit" element={<AdminAuditPage />} />
            </Route>
          </Route>
        </Route>

        <Route path="*" element={<Navigate to="/app" replace />} />
      </Routes>
      <Toaster />
    </Suspense>
  );
}