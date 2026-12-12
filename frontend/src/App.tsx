import { Suspense, lazy, useEffect, useState } from 'react';
import { Navigate, Outlet, Route, Routes } from 'react-router-dom';
import { getErrorMessage } from '@/api/client';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { WorkspaceLayout } from '@/components/layout/WorkspaceLayout';
import { Button } from '@/components/ui/button';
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
// 个人工作台与演示台（v1.1 P0-08）
const PersonalProfilePage = lazy(() => import('@/pages/workspace/personal/PersonalProfilePage'));
const PersonalTasksPage = lazy(() => import('@/pages/workspace/personal/PersonalTasksPage'));
const PersonalSchedulePage = lazy(() => import('@/pages/workspace/personal/PersonalSchedulePage'));
const PersonalKnowledgePage = lazy(() => import('@/pages/workspace/personal/PersonalKnowledgePage'));
const PersonalNotificationsPage = lazy(
  () => import('@/pages/workspace/personal/PersonalNotificationsPage'),
);
const StudentDemoPage = lazy(() => import('@/pages/workspace/personal/StudentDemoPage'));
const TeacherDemoPage = lazy(() => import('@/pages/workspace/personal/TeacherDemoPage'));
const AdminUsersPage = lazy(() => import('@/pages/admin/AdminUsersPage'));
const AdminAuditPage = lazy(() => import('@/pages/admin/AdminAuditPage'));
const AdminKnowledgePage = lazy(() => import('@/pages/admin/AdminKnowledgePage'));
const AdminNoticesPage = lazy(() => import('@/pages/admin/AdminNoticesPage'));
const AdminGuidesPage = lazy(() => import('@/pages/admin/AdminGuidesPage'));
const AdminTicketsPage = lazy(() => import('@/pages/admin/AdminTicketsPage'));
const AdminModelsQuotasPage = lazy(() => import('@/pages/admin/AdminModelsQuotasPage'));
const AdminAgentsPage = lazy(() => import('@/pages/admin/AdminAgentsPage'));
const AdminDemoResetPage = lazy(() => import('@/pages/admin/AdminDemoResetPage'));
const AdminAiUsagePage = lazy(() => import('@/pages/admin/AdminAiUsagePage'));

function PageFallback() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center">
      <Skeleton className="h-8 w-44" />
    </div>
  );
}

/** 登录守卫：无 token 跳 /login；token 存在但 user 未恢复时先静默 fetchMe；非 401 异常展示重试兜底 */
function RequireAuth() {
  const token = useAuthStore((s) => s.token);
  const user = useAuthStore((s) => s.user);
  const fetchMe = useAuthStore((s) => s.fetchMe);
  const logout = useAuthStore((s) => s.logout);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [retryCount, setRetryCount] = useState(0);

  useEffect(() => {
    if (!token || user) {
      setLoadError(null);
      return;
    }
    let cancelled = false;
    setLoadError(null);
    // 401 时 client 已清理 token 并跳转登录页；5xx/断网时设置错误态防止永久骨架屏
    fetchMe().catch((err) => {
      if (!cancelled) {
        setLoadError(getErrorMessage(err));
      }
    });
    return () => {
      cancelled = true;
    };
  }, [token, user, fetchMe, retryCount]);

  if (!token) return <Navigate to="/login" replace />;
  if (!user) {
    if (loadError) {
      return (
        <div className="flex min-h-[60vh] flex-col items-center justify-center gap-4 px-4 text-center">
          <div className="space-y-1">
            <p className="text-base font-medium">用户信息加载失败</p>
            <p className="text-sm text-muted-foreground">{loadError}</p>
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={() => setRetryCount((c) => c + 1)}>
              重试
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                void logout();
              }}
            >
              退出重新登录
            </Button>
          </div>
        </div>
      );
    }
    return <PageFallback />;
  }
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
            <Route path="personal/profile" element={<PersonalProfilePage />} />
            <Route path="personal/tasks" element={<PersonalTasksPage />} />
            <Route path="personal/schedule" element={<PersonalSchedulePage />} />
            <Route path="personal/knowledge" element={<PersonalKnowledgePage />} />
            <Route path="personal/notifications" element={<PersonalNotificationsPage />} />
            <Route path="personal/student" element={<StudentDemoPage />} />
            <Route path="personal/teacher" element={<TeacherDemoPage />} />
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
              <Route path="agents" element={<AdminAgentsPage />} />
              <Route path="audit" element={<AdminAuditPage />} />
              <Route path="demo-reset" element={<AdminDemoResetPage />} />
              <Route path="ai-usage" element={<AdminAiUsagePage />} />
            </Route>
          </Route>
        </Route>

        <Route path="*" element={<Navigate to="/app" replace />} />
      </Routes>
      <Toaster />
    </Suspense>
  );
}