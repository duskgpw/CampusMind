import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { KeyRound, UserPlus } from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import {
  createAdminUser,
  fetchAdminUsers,
  resetUserPassword,
  updateUserRole,
  updateUserStatus,
  type AdminUser,
  type UserStatus,
} from '@/api/adminUsers';
import { getErrorMessage } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { toast } from '@/components/ui/toast';
import type { UserRole } from '@/types';

const PAGE_SIZE = 20;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const ROLE_LABEL: Record<UserRole, string> = {
  STUDENT: '学生',
  TEACHER: '教师',
  ADMIN: '管理员',
};

const ROLES: UserRole[] = ['STUDENT', 'TEACHER', 'ADMIN'];

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  return new Date(iso).toLocaleString('zh-CN', { hour12: false });
}

function validPassword(p: string): boolean {
  return p.length >= 8 && /[A-Za-z]/.test(p) && /\d/.test(p);
}

interface CreateFormState {
  email: string;
  displayName: string;
  role: 'STUDENT' | 'TEACHER';
  campusIdNo: string;
  department: string;
  password: string;
}

const EMPTY_FORM: CreateFormState = {
  email: '',
  displayName: '',
  role: 'STUDENT',
  campusIdNo: '',
  department: '',
  password: '',
};

export default function AdminUsersPage() {
  const queryClient = useQueryClient();
  const myId = useAuthStore((s) => s.user?.id);

  const [searchInput, setSearchInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [page, setPage] = useState(1);

  const { data, isPending, isError } = useQuery({
    queryKey: ['admin-users', page, roleFilter, statusFilter, keyword],
    queryFn: () =>
      fetchAdminUsers({
        page,
        page_size: PAGE_SIZE,
        role: roleFilter || undefined,
        status: statusFilter || undefined,
        keyword: keyword || undefined,
      }),
  });

  const [busy, setBusy] = useState(false);
  const [roleChange, setRoleChange] = useState<{ user: AdminUser; next: UserRole } | null>(null);
  const [statusChange, setStatusChange] = useState<{ user: AdminUser; next: UserStatus } | null>(null);
  const [resetConfirm, setResetConfirm] = useState<AdminUser | null>(null);
  const [resetResult, setResetResult] = useState<{ user: AdminUser; password: string } | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState<CreateFormState>(EMPTY_FORM);
  const [formErrors, setFormErrors] = useState<Record<string, string>>({});

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['admin-users'] });

  async function runAction(fn: () => Promise<unknown>, successTitle: string): Promise<boolean> {
    setBusy(true);
    try {
      await fn();
      toast({ title: successTitle });
      await refresh();
      return true;
    } catch (err) {
      toast({ variant: 'destructive', title: '操作失败', description: getErrorMessage(err) });
      return false;
    } finally {
      setBusy(false);
    }
  }

  const handleSearch = () => {
    setKeyword(searchInput.trim());
    setPage(1);
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const next: Record<string, string> = {};
    if (!EMAIL_RE.test(form.email.trim())) next.email = '请输入有效的邮箱地址';
    if (!form.displayName.trim()) next.displayName = '请输入姓名 / 昵称';
    if (!validPassword(form.password)) {
      next.password = '初始密码至少 8 位，且需同时包含字母和数字';
    }
    setFormErrors(next);
    if (Object.keys(next).length > 0) return;

    const ok = await runAction(
      () =>
        createAdminUser({
          email: form.email.trim(),
          password: form.password,
          display_name: form.displayName.trim(),
          role: form.role,
          campus_id_no: form.campusIdNo.trim() || undefined,
          department: form.department.trim() || undefined,
        }),
      '用户创建成功',
    );
    if (ok) {
      setCreateOpen(false);
      setForm(EMPTY_FORM);
    }
  };

  const confirmRoleChange = async () => {
    if (!roleChange) return;
    const ok = await runAction(
      () => updateUserRole(roleChange.user.id, roleChange.next),
      '角色已变更，该用户会话已被吊销',
    );
    if (ok) setRoleChange(null);
  };

  const confirmStatusChange = async () => {
    if (!statusChange) return;
    const ok = await runAction(
      () => updateUserStatus(statusChange.user.id, statusChange.next),
      statusChange.next === 'DISABLED' ? '账号已禁用并吊销会话' : '账号已启用',
    );
    if (ok) setStatusChange(null);
  };

  const confirmReset = async () => {
    if (!resetConfirm) return;
    setBusy(true);
    try {
      const result = await resetUserPassword(resetConfirm.id);
      setResetResult({ user: resetConfirm, password: result.temp_password });
      setResetConfirm(null);
      await refresh();
    } catch (err) {
      toast({ variant: 'destructive', title: '重置失败', description: getErrorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const copyTempPassword = async () => {
    if (!resetResult) return;
    try {
      await navigator.clipboard.writeText(resetResult.password);
      toast({ title: '已复制到剪贴板' });
    } catch {
      toast({
        variant: 'destructive',
        title: '复制失败',
        description: '请手动选中密码并复制',
      });
    }
  };

  const items = data?.items ?? [];

  return (
    <div className="space-y-4 p-4 md:p-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <h1 className="text-xl font-semibold">用户管理</h1>
        <Button onClick={() => setCreateOpen(true)}>
          <UserPlus />
          新增用户
        </Button>
      </div>

      {/* 筛选栏 */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <div className="flex flex-1 gap-2">
          <Input
            placeholder="搜索邮箱 / 姓名 / 学工号"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
          />
          <Button variant="outline" onClick={handleSearch}>
            搜索
          </Button>
        </div>
        <div className="flex gap-2">
          <Select
            value={roleFilter}
            onValueChange={(v) => {
              setRoleFilter(v === 'all' ? '' : v);
              setPage(1);
            }}
          >
            <SelectTrigger className="w-[130px]">
              <SelectValue placeholder="全部角色" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">全部角色</SelectItem>
              {ROLES.map((r) => (
                <SelectItem key={r} value={r}>
                  {ROLE_LABEL[r]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select
            value={statusFilter}
            onValueChange={(v) => {
              setStatusFilter(v === 'all' ? '' : v);
              setPage(1);
            }}
          >
            <SelectTrigger className="w-[130px]">
              <SelectValue placeholder="全部状态" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">全部状态</SelectItem>
              <SelectItem value="ACTIVE">启用</SelectItem>
              <SelectItem value="DISABLED">禁用</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      {/* 用户表格 */}
      {isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : isError ? (
        <div className="rounded-lg border border-dashed p-10 text-center text-sm text-muted-foreground">
          用户列表加载失败，请稍后重试
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-lg border border-dashed p-10 text-center text-sm text-muted-foreground">
          暂无匹配的用户
        </div>
      ) : (
        <div className="rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>邮箱</TableHead>
                <TableHead>姓名</TableHead>
                <TableHead>学工号</TableHead>
                <TableHead>角色</TableHead>
                <TableHead>启用</TableHead>
                <TableHead>最近登录</TableHead>
                <TableHead className="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((u) => (
                <TableRow key={u.id}>
                  <TableCell className="max-w-[220px] truncate font-medium">{u.email}</TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      {u.display_name}
                      {u.must_change_password && (
                        <Badge variant="outline" className="text-[10px]">
                          待改密
                        </Badge>
                      )}
                    </div>
                  </TableCell>
                  <TableCell>{u.campus_id_no ?? '—'}</TableCell>
                  <TableCell>
                    <Select
                      value={u.role}
                      onValueChange={(v) => {
                        if (v !== u.role) setRoleChange({ user: u, next: v as UserRole });
                      }}
                    >
                      <SelectTrigger className="h-8 w-[120px] text-xs">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {ROLES.map((r) => (
                          <SelectItem key={r} value={r}>
                            {ROLE_LABEL[r]}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell>
                    <Switch
                      checked={u.status === 'ACTIVE'}
                      disabled={u.id === myId || busy}
                      onCheckedChange={(checked) =>
                        setStatusChange({ user: u, next: checked ? 'ACTIVE' : 'DISABLED' })
                      }
                      aria-label={u.status === 'ACTIVE' ? '禁用账号' : '启用账号'}
                    />
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {fmtTime(u.last_login_at)}
                  </TableCell>
                  <TableCell className="text-right">
                    <Button variant="outline" size="sm" onClick={() => setResetConfirm(u)}>
                      <KeyRound />
                      重置密码
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {/* 分页 */}
      <div className="flex items-center justify-between">
        <span className="text-sm text-muted-foreground">
          共 {total} 条 · 第 {page}/{totalPages} 页
        </span>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            上一页
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
          >
            下一页
          </Button>
        </div>
      </div>

      {/* 角色变更确认 */}
      <Dialog open={!!roleChange} onOpenChange={(open) => !open && setRoleChange(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>确认变更角色</DialogTitle>
            <DialogDescription>
              将用户 {roleChange?.user.display_name}（{roleChange?.user.email}）的角色由{' '}
              {roleChange ? ROLE_LABEL[roleChange.user.role] : ''} 变更为{' '}
              {roleChange ? ROLE_LABEL[roleChange.next] : ''}。变更后该用户当前会话将被吊销，需重新登录。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRoleChange(null)}>
              取消
            </Button>
            <Button onClick={confirmRoleChange} disabled={busy}>
              {busy ? '执行中…' : '确认变更'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 启停用确认 */}
      <Dialog open={!!statusChange} onOpenChange={(open) => !open && setStatusChange(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>
              {statusChange?.next === 'DISABLED' ? '确认禁用账号' : '确认启用账号'}
            </DialogTitle>
            <DialogDescription>
              {statusChange?.next === 'DISABLED'
                ? `禁用后用户 ${statusChange?.user.email} 将无法登录，其当前会话将被立即吊销。`
                : `启用后用户 ${statusChange?.user.email} 将恢复登录权限。`}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setStatusChange(null)}>
              取消
            </Button>
            <Button
              variant={statusChange?.next === 'DISABLED' ? 'destructive' : 'default'}
              onClick={confirmStatusChange}
              disabled={busy}
            >
              {busy ? '执行中…' : '确认'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 重置密码确认 */}
      <Dialog open={!!resetConfirm} onOpenChange={(open) => !open && setResetConfirm(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>确认重置密码</DialogTitle>
            <DialogDescription>
              将为用户 {resetConfirm?.email} 生成新的高强度临时密码：原密码立即失效，用户下次登录必须修改密码。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setResetConfirm(null)}>
              取消
            </Button>
            <Button onClick={confirmReset} disabled={busy}>
              {busy ? '生成中…' : '确认重置'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 重置密码结果（一次性展示） */}
      <Dialog open={!!resetResult} onOpenChange={(open) => !open && setResetResult(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>临时密码已生成</DialogTitle>
            <DialogDescription>
              用户 {resetResult?.user.email} 的新临时密码如下，请立即线下告知用户。关闭后不再显示。
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-center gap-2">
            <code className="flex-1 rounded-md bg-muted px-3 py-2 font-mono text-lg tracking-wider">
              {resetResult?.password}
            </code>
            <Button variant="outline" onClick={copyTempPassword}>
              复制
            </Button>
          </div>
          <DialogFooter>
            <Button onClick={() => setResetResult(null)}>我已记录，关闭</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 新增用户 */}
      <Dialog open={createOpen} onOpenChange={(open) => !open && setCreateOpen(false)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>新增用户</DialogTitle>
            <DialogDescription>管理员受控创建学生或教师账号（管理员账号由系统 CLI 创建）。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreate} className="space-y-4" noValidate>
            <div className="space-y-2">
              <Label htmlFor="create-email">邮箱</Label>
              <Input
                id="create-email"
                type="email"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
              />
              {formErrors.email && <p className="text-xs text-destructive">{formErrors.email}</p>}
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="create-name">姓名 / 昵称</Label>
                <Input
                  id="create-name"
                  value={form.displayName}
                  onChange={(e) => setForm({ ...form, displayName: e.target.value })}
                />
                {formErrors.displayName && (
                  <p className="text-xs text-destructive">{formErrors.displayName}</p>
                )}
              </div>
              <div className="space-y-2">
                <Label>角色</Label>
                <Select
                  value={form.role}
                  onValueChange={(v) => setForm({ ...form, role: v as CreateFormState['role'] })}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="STUDENT">学生</SelectItem>
                    <SelectItem value="TEACHER">教师</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="create-campus-id">学号 / 工号（选填）</Label>
                <Input
                  id="create-campus-id"
                  value={form.campusIdNo}
                  onChange={(e) => setForm({ ...form, campusIdNo: e.target.value })}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="create-department">学院 / 部门（选填）</Label>
                <Input
                  id="create-department"
                  value={form.department}
                  onChange={(e) => setForm({ ...form, department: e.target.value })}
                />
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="create-password">初始密码</Label>
              <Input
                id="create-password"
                type="password"
                value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
                autoComplete="new-password"
              />
              {formErrors.password && (
                <p className="text-xs text-destructive">{formErrors.password}</p>
              )}
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? '创建中…' : '创建'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}