import { useEffect, useState } from 'react';
import { AlertTriangle, KeyRound } from 'lucide-react';
import { useAuthStore } from '@/stores/authStore';
import { changePassword, updateMe } from '@/api/users';
import { getErrorMessage } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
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
import { toast } from '@/components/ui/toast';
import type { UserRole } from '@/types';

const ROLE_LABEL: Record<UserRole, string> = {
  STUDENT: '学生',
  TEACHER: '教师',
  ADMIN: '管理员',
};

function roleBadgeVariant(role: UserRole): 'default' | 'secondary' | 'destructive' {
  if (role === 'ADMIN') return 'destructive';
  if (role === 'TEACHER') return 'default';
  return 'secondary';
}

function validNewPassword(p: string): boolean {
  return p.length >= 8 && /[A-Za-z]/.test(p) && /\d/.test(p);
}

export default function ProfilePage() {
  const user = useAuthStore((s) => s.user);
  const fetchMe = useAuthStore((s) => s.fetchMe);

  const [displayName, setDisplayName] = useState('');
  const [campusIdNo, setCampusIdNo] = useState('');
  const [department, setDepartment] = useState('');
  const [savingProfile, setSavingProfile] = useState(false);

  const [pwOpen, setPwOpen] = useState(false);
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [pwErrors, setPwErrors] = useState<Record<string, string>>({});
  const [changingPw, setChangingPw] = useState(false);

  // 进入页面与关键操作后刷新（同步最新资料、must_change_password 与当日额度）
  useEffect(() => {
    // 401 时 client 已清理 token 并跳转登录页，此处避免未处理的 rejection
    void fetchMe().catch(() => undefined);
  }, [fetchMe]);

  useEffect(() => {
    if (user) {
      setDisplayName(user.display_name);
      setCampusIdNo(user.campus_id_no ?? '');
      setDepartment(user.department ?? '');
    }
  }, [user]);

  if (!user) return null;

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!displayName.trim()) {
      toast({ variant: 'destructive', title: '姓名 / 昵称不能为空' });
      return;
    }
    setSavingProfile(true);
    try {
      await updateMe({
        display_name: displayName.trim(),
        campus_id_no: campusIdNo.trim() || null,
        department: department.trim() || null,
      });
      await fetchMe();
      toast({ title: '资料已更新' });
    } catch (err) {
      toast({ variant: 'destructive', title: '保存失败', description: getErrorMessage(err) });
    } finally {
      setSavingProfile(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    const next: Record<string, string> = {};
    if (!oldPassword) next.oldPassword = '请输入当前密码';
    if (!validNewPassword(newPassword)) {
      next.newPassword = '新密码至少 8 位，且需同时包含字母和数字';
    } else if (newPassword === oldPassword) {
      next.newPassword = '新密码不能与当前密码相同';
    }
    if (confirmPassword !== newPassword) next.confirmPassword = '两次输入的新密码不一致';
    setPwErrors(next);
    if (Object.keys(next).length > 0) return;

    setChangingPw(true);
    try {
      await changePassword({ old_password: oldPassword, new_password: newPassword });
      toast({ title: '密码修改成功', description: '下次登录请使用新密码' });
      setPwOpen(false);
      setOldPassword('');
      setNewPassword('');
      setConfirmPassword('');
      await fetchMe();
    } catch (err) {
      toast({ variant: 'destructive', title: '修改失败', description: getErrorMessage(err) });
    } finally {
      setChangingPw(false);
    }
  };

  const quota = user.quota;

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-4 md:p-6">
      {user.must_change_password && (
        <div className="flex flex-col gap-3 rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-destructive sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" />
            <div>
              <p className="font-medium">安全提示：您的密码由管理员重置，属于临时密码</p>
              <p className="text-sm opacity-90">为保障账号安全，请立即修改密码后继续使用。</p>
            </div>
          </div>
          <Button variant="destructive" size="sm" className="shrink-0" onClick={() => setPwOpen(true)}>
            <KeyRound />
            立即修改密码
          </Button>
        </div>
      )}

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-2">
            <CardTitle>个人资料</CardTitle>
            <Badge variant={roleBadgeVariant(user.role)}>{ROLE_LABEL[user.role]}</Badge>
          </div>
          <CardDescription>{user.email}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSaveProfile} className="space-y-4" noValidate>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="display-name">姓名 / 昵称</Label>
                <Input
                  id="display-name"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="campus-id">学号 / 教职工号</Label>
                <Input
                  id="campus-id"
                  value={campusIdNo}
                  onChange={(e) => setCampusIdNo(e.target.value)}
                />
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="department">所属学院 / 部门</Label>
              <Input
                id="department"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              />
            </div>
            <Button type="submit" disabled={savingProfile}>
              {savingProfile ? '保存中…' : '保存资料'}
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>今日 AI 额度</CardTitle>
          <CardDescription>每日额度于北京时间次日 00:00 重置</CardDescription>
        </CardHeader>
        <CardContent>
          {!quota ? (
            <p className="text-sm text-muted-foreground">额度信息加载中…</p>
          ) : quota.is_unlimited ? (
            <p className="text-sm">
              当前角色<span className="font-medium">{ROLE_LABEL[user.role]}</span>额度不受限制。
            </p>
          ) : (
            <div className="space-y-3">
              <div className="flex items-baseline gap-2">
                <span className="text-3xl font-semibold">{quota.used}</span>
                <span className="text-sm text-muted-foreground">/ {quota.limit ?? 0} 次对话</span>
                <Badge
                  variant={(quota.remaining ?? 0) > 0 ? 'secondary' : 'destructive'}
                  className="ml-auto"
                >
                  剩余 {quota.remaining ?? 0} 次
                </Badge>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full rounded-full bg-primary transition-all"
                  style={{
                    width: `${Math.min(
                      100,
                      quota.limit && quota.limit > 0 ? (quota.used / quota.limit) * 100 : 0,
                    )}%`,
                  }}
                />
              </div>
              {quota.remaining === 0 && (
                <p className="text-sm text-destructive">今日额度已用完，请明天再试或联系管理员调整配额。</p>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>账号安全</CardTitle>
          <CardDescription>定期修改密码有助于保护账号安全</CardDescription>
        </CardHeader>
        <CardContent>
          <Button variant="outline" onClick={() => setPwOpen(true)}>
            <KeyRound />
            修改密码
          </Button>
        </CardContent>
      </Card>

      <Dialog open={pwOpen} onOpenChange={setPwOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>修改密码</DialogTitle>
            <DialogDescription>修改成功后当前会话保持登录，下次登录请使用新密码。</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleChangePassword} className="space-y-4" noValidate>
            <div className="space-y-2">
              <Label htmlFor="old-password">当前密码</Label>
              <Input
                id="old-password"
                type="password"
                value={oldPassword}
                onChange={(e) => setOldPassword(e.target.value)}
                autoComplete="current-password"
              />
              {pwErrors.oldPassword && (
                <p className="text-xs text-destructive">{pwErrors.oldPassword}</p>
              )}
            </div>
            <div className="space-y-2">
              <Label htmlFor="new-password">新密码</Label>
              <Input
                id="new-password"
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                autoComplete="new-password"
              />
              {pwErrors.newPassword && (
                <p className="text-xs text-destructive">{pwErrors.newPassword}</p>
              )}
            </div>
            <div className="space-y-2">
              <Label htmlFor="confirm-new-password">确认新密码</Label>
              <Input
                id="confirm-new-password"
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                autoComplete="new-password"
              />
              {pwErrors.confirmPassword && (
                <p className="text-xs text-destructive">{pwErrors.confirmPassword}</p>
              )}
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setPwOpen(false)}>
                取消
              </Button>
              <Button type="submit" disabled={changingPw}>
                {changingPw ? '提交中…' : '确认修改'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}