import { useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  BookOpen,
  Bot,
  ChartColumn,
  ClipboardList,
  Cpu,
  Library,
  LogOut,
  Megaphone,
  Menu,
  RotateCcw,
  ScrollText,
  Users,
} from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { ThemeMenu } from '@/components/layout/WorkspaceLayout';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Sheet, SheetContent, SheetTrigger } from '@/components/ui/sheet';
import { cn } from '@/lib/utils';

const ADMIN_NAV_ITEMS = [
  { to: '/admin/users', label: '用户管理', icon: Users },
  { to: '/admin/knowledge', label: '知识库', icon: Library },
  { to: '/admin/notices', label: '通知管控', icon: Megaphone },
  { to: '/admin/guides', label: 'FAQ / 指南管理', icon: BookOpen },
  { to: '/admin/tickets', label: '服务请求调度', icon: ClipboardList },
  { to: '/admin/models', label: '模型与配额', icon: Cpu },
  { to: '/admin/agents', label: 'Agent 管理', icon: Bot },
  { to: '/admin/audit', label: '审计日志', icon: ScrollText },
  { to: '/admin/demo-reset', label: '演示重置', icon: RotateCcw },
  { to: '/admin/ai-usage', label: 'AI 用量', icon: ChartColumn },
];

function navLinkClass(isActive: boolean): string {
  return cn(
    'flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors',
    isActive
      ? 'bg-accent font-medium text-accent-foreground'
      : 'text-muted-foreground hover:bg-accent/50 hover:text-foreground',
  );
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="flex flex-col gap-1 px-3">
      {ADMIN_NAV_ITEMS.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          className={({ isActive }) => navLinkClass(isActive)}
          onClick={onNavigate}
        >
          <item.icon className="h-4 w-4 shrink-0" />
          {item.label}
        </NavLink>
      ))}
      <NavLink to="/app" className={() => navLinkClass(false)} onClick={onNavigate}>
        <ArrowLeft className="h-4 w-4 shrink-0" />
        返回工作台
      </NavLink>
    </nav>
  );
}

export function AdminLayout({ children }: { children?: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const navigate = useNavigate();

  const handleLogout = async () => {
    setMobileOpen(false);
    await logout();
    navigate('/login');
  };

  return (
    <div className="flex min-h-dvh w-full">
      {/* 桌面侧栏 */}
      <aside className="hidden w-60 shrink-0 flex-col border-r bg-card md:flex">
        <div className="flex h-14 items-center gap-2 border-b px-4">
          <span className="font-semibold">管理后台</span>
          {user && <Badge variant="destructive">ADMIN</Badge>}
        </div>
        <div className="flex-1 overflow-y-auto py-3">
          <NavList />
        </div>
        <div className="space-y-2 border-t py-3">
          <div className="px-4">
            <ThemeMenu />
          </div>
          <div className="px-4">
            <Button
              variant="ghost"
              size="sm"
              className="w-full justify-start text-muted-foreground"
              onClick={handleLogout}
            >
              <LogOut />
              退出登录
            </Button>
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* 移动端顶栏 + 抽屉导航 */}
        <header className="flex h-14 items-center gap-2 border-b bg-card px-3 md:hidden">
          <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="打开管理导航菜单">
                <Menu />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-64 p-0">
              <div className="flex h-14 items-center gap-2 border-b px-4">
                <span className="font-semibold">管理后台</span>
                {user && <Badge variant="destructive">ADMIN</Badge>}
              </div>
              <div className="py-3">
                <NavList onNavigate={() => setMobileOpen(false)} />
              </div>
              <div className="absolute inset-x-0 bottom-0 border-t py-3">
                <Button
                  variant="ghost"
                  size="sm"
                  className="w-full justify-start px-4 text-muted-foreground"
                  onClick={handleLogout}
                >
                  <LogOut />
                  退出登录
                </Button>
              </div>
            </SheetContent>
          </Sheet>
          <span className="truncate font-semibold">管理后台</span>
          <div className="ml-auto">
            <ThemeMenu />
          </div>
        </header>

        <main className="flex-1">{children ?? <Outlet />}</main>
      </div>
    </div>
  );
}