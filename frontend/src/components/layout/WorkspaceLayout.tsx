import { useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  Bell,
  BookOpen,
  Bot,
  CalendarDays,
  ClipboardList,
  GraduationCap,
  IdCard,
  Inbox,
  LayoutDashboard,
  Library,
  ListTodo,
  LogOut,
  Menu,
  Monitor,
  Moon,
  Presentation,
  Shield,
  Sun,
  User as UserIcon,
} from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { useTenantConfig } from '@/hooks/useTenantConfig';
import { useTheme } from '@/hooks/useTheme';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Sheet, SheetContent, SheetTrigger } from '@/components/ui/sheet';
import { cn } from '@/lib/utils';
import type { UserRole } from '@/types';

const NAV_ITEMS = [
  { to: '/app', label: '工作台', icon: LayoutDashboard, end: true },
  { to: '/app/chat', label: 'AI 助手', icon: Bot, end: false },
  { to: '/app/notices', label: '校园通知', icon: Bell, end: false },
  { to: '/app/guides', label: '办事指南', icon: BookOpen, end: false },
  { to: '/app/requests', label: '服务请求', icon: ClipboardList, end: false },
  { to: '/app/profile', label: '个人中心', icon: UserIcon, end: false },
];

/** 个人工作台：所有角色可见（后端按 token 隔离数据） */
const PERSONAL_NAV_ITEMS = [
  { to: '/app/personal/profile', label: '个人档案', icon: IdCard },
  { to: '/app/personal/tasks', label: '任务与确认', icon: ListTodo },
  { to: '/app/personal/schedule', label: '我的日程', icon: CalendarDays },
  { to: '/app/personal/knowledge', label: '我的知识库', icon: Library },
  { to: '/app/personal/notifications', label: '我的通知', icon: Inbox },
];

/** 演示台按角色挂载；ADMIN 两会话均可进入，页面自身对 ADMIN 只读提示（T6） */
const DEMO_NAV_ITEMS: Record<UserRole, { to: string; label: string; icon: typeof GraduationCap }[]> = {
  STUDENT: [{ to: '/app/personal/student', label: '学生演示台', icon: GraduationCap }],
  TEACHER: [{ to: '/app/personal/teacher', label: '教师演示台', icon: Presentation }],
  ADMIN: [
    { to: '/app/personal/student', label: '学生演示台（只读）', icon: GraduationCap },
    { to: '/app/personal/teacher', label: '教师演示台（只读）', icon: Presentation },
  ],
};

const ROLE_LABEL: Record<UserRole, string> = {
  STUDENT: '学生',
  TEACHER: '教师',
  ADMIN: '管理员',
};

/** 三态主题切换（light/dark/system），AdminLayout 复用 */
export function ThemeMenu() {
  const { theme, setTheme } = useTheme();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="切换主题">
          {theme === 'light' ? <Sun /> : theme === 'dark' ? <Moon /> : <Monitor />}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onClick={() => setTheme('light')}>
          <Sun />浅色
        </DropdownMenuItem>
        <DropdownMenuItem onClick={() => setTheme('dark')}>
          <Moon />深色
        </DropdownMenuItem>
        <DropdownMenuItem onClick={() => setTheme('system')}>
          <Monitor />跟随系统
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function navLinkClass(isActive: boolean): string {
  return cn(
    'flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors',
    isActive
      ? 'bg-accent font-medium text-accent-foreground'
      : 'text-muted-foreground hover:bg-accent/50 hover:text-foreground',
  );
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const user = useAuthStore((s) => s.user);
  const demoItems = user ? DEMO_NAV_ITEMS[user.role] : [];
  return (
    <nav className="flex flex-col gap-1 px-3">
      {NAV_ITEMS.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          end={item.end}
          className={({ isActive }) => navLinkClass(isActive)}
          onClick={onNavigate}
        >
          <item.icon className="h-4 w-4 shrink-0" />
          {item.label}
        </NavLink>
      ))}
      {user && (
        <>
          <p className="mt-2 px-3 pb-1 text-xs font-medium text-muted-foreground">个人工作台</p>
          {PERSONAL_NAV_ITEMS.map((item) => (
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
        </>
      )}
      {demoItems.length > 0 && (
        <>
          <p className="mt-2 px-3 pb-1 text-xs font-medium text-muted-foreground">演示台</p>
          {demoItems.map((item) => (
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
        </>
      )}
      {user?.role === 'ADMIN' && (
        <NavLink
          to="/admin"
          className={({ isActive }) => navLinkClass(isActive)}
          onClick={onNavigate}
        >
          <Shield className="h-4 w-4 shrink-0" />
          管理后台
        </NavLink>
      )}
    </nav>
  );
}

function UserFooter({ onLogout }: { onLogout: () => void }) {
  const user = useAuthStore((s) => s.user);
  if (!user) return null;
  return (
    <div className="space-y-2 px-4">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium">{user.display_name}</p>
          <p className="truncate text-xs text-muted-foreground">{user.email}</p>
        </div>
        <Badge
          variant={user.role === 'ADMIN' ? 'destructive' : user.role === 'TEACHER' ? 'default' : 'secondary'}
        >
          {ROLE_LABEL[user.role]}
        </Badge>
      </div>
      <Button variant="ghost" size="sm" className="w-full justify-start text-muted-foreground" onClick={onLogout}>
        <LogOut />
        退出登录
      </Button>
    </div>
  );
}

export function WorkspaceLayout({ children }: { children?: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const logout = useAuthStore((s) => s.logout);
  const navigate = useNavigate();
  const { tenant } = useTenantConfig();

  const handleLogout = async () => {
    setMobileOpen(false);
    await logout();
    navigate('/login');
  };

  const schoolName = tenant?.name ?? 'CampusMind';

  return (
    <div className="flex min-h-dvh w-full">
      {/* 桌面侧栏 */}
      <aside className="hidden w-60 shrink-0 flex-col border-r bg-card md:flex">
        <div className="flex h-14 items-center border-b px-4">
          <span className="truncate font-semibold">{schoolName}</span>
        </div>
        <div className="flex-1 overflow-y-auto py-3">
          <NavList />
        </div>
        <div className="space-y-2 border-t py-3">
          <div className="px-4">
            <ThemeMenu />
          </div>
          <UserFooter onLogout={handleLogout} />
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* 移动端顶栏 + 抽屉导航 */}
        <header className="flex h-14 items-center gap-2 border-b bg-card px-3 md:hidden">
          <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="打开导航菜单">
                <Menu />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-64 p-0">
              <div className="flex h-14 items-center border-b px-4">
                <span className="truncate font-semibold">{schoolName}</span>
              </div>
              <div className="py-3">
                <NavList onNavigate={() => setMobileOpen(false)} />
              </div>
              <div className="absolute inset-x-0 bottom-0 space-y-2 border-t py-3">
                <div className="px-4">
                  <ThemeMenu />
                </div>
                <UserFooter onLogout={handleLogout} />
              </div>
            </SheetContent>
          </Sheet>
          <span className="truncate font-semibold">{schoolName}</span>
          <div className="ml-auto">
            <ThemeMenu />
          </div>
        </header>

        <main className="flex-1">{children ?? <Outlet />}</main>
      </div>
    </div>
  );
}