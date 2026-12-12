import { useEffect, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Plus, Trash2 } from 'lucide-react';
import { getErrorMessage } from '@/api/client';
import {
  confirmMemory,
  deleteMemory,
  deletePreference,
  getProfile,
  listMemories,
  listPreferences,
  updateProfile,
  upsertPreference,
  type MemoryOut,
  type PreferenceOut,
  type ProfileSelfUpdatePayload,
  type PreferenceUpsertPayload,
  type ProfileOut,
} from '@/api/personal';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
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

import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { useToast } from '@/components/ui/toast';

const MEMORY_PAGE_SIZE = 10;

const MEMORY_TYPE_LABEL: Record<string, string> = {
  FACT: '事实',
  PREFERENCE: '偏好',
  TASK_SUMMARY: '任务摘要',
  INFERENCE: '推断',
};

function formatDateTime(value: string): string {
  return new Date(value).toLocaleString('zh-CN', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** unknown 偏好值的展示文案：对象/数组走 JSON，字符串原样 */
function valueText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (value === null || value === undefined) return '—';
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function Field({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="space-y-1">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="break-words text-sm font-medium">{value ?? '—'}</dd>
    </div>
  );
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="space-y-2 py-8 text-center text-sm text-muted-foreground">
      <p>{message}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        重试
      </Button>
    </div>
  );
}

function ProfileBasics({ profile }: { profile: ProfileOut }) {
  return (
    <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <Field label="姓名" value={profile.full_name} />
      <Field label="学号 / 教职工号" value={profile.student_or_staff_no} />
      <Field label="身份类型" value={profile.profile_type} />
      <Field label="学院" value={profile.college} />
      <Field label="专业" value={profile.major} />
      <Field label="年级" value={profile.grade} />
      <Field label="班级" value={profile.class_name} />
      <Field label="宿舍" value={[profile.dorm_building, profile.dorm_room].filter(Boolean).join(' ') || null} />
      <Field label="职称 / 职务" value={profile.title} />
      <Field label="办公地点" value={profile.office_location} />
      <Field label="邮箱" value={profile.email} />
      <Field label="展示名" value={profile.display_name} />
      <Field label="角色" value={profile.role} />
      <Field
        label="纪律处分"
        value={profile.has_disciplinary_penalty ? '有记录（详见学校通知）' : '无'}
      />
      <Field label="更新时间" value={formatDateTime(profile.updated_at)} />
    </dl>
  );
}

export default function PersonalProfilePage() {
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const profileQuery = useQuery({ queryKey: ['personal', 'profile'], queryFn: getProfile });
  const prefsQuery = useQuery({
    queryKey: ['personal', 'preferences'],
    queryFn: () => listPreferences(),
  });
  const [memoryPage, setMemoryPage] = useState(1);
  const memoriesQuery = useQuery({
    queryKey: ['personal', 'memories', memoryPage],
    queryFn: () => listMemories({ page: memoryPage, page_size: MEMORY_PAGE_SIZE }),
  });

  const profile = profileQuery.data;

  const [phoneMock, setPhoneMock] = useState('');
  const [bio, setBio] = useState('');
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    if (!profile) return;
    setPhoneMock(profile.phone_mock ?? '');
    setBio(profile.bio ?? '');
  }, [profile]);

  const updateMutation = useMutation({
    mutationFn: (payload: ProfileSelfUpdatePayload) => updateProfile(payload),
    onSuccess: (data) => {
      setSaveError(null);
      queryClient.setQueryData(['personal', 'profile'], data);
      toast({ title: '档案已保存' });
    },
    onError: (err) => {
      // 403/422 一律回显服务端 message（白名单外的字段由服务端拒绝）
      const message = getErrorMessage(err);
      setSaveError(message);
      toast({ title: '保存失败', description: message, variant: 'destructive' });
    },
  });

  const prefDeleteMutation = useMutation({
    mutationFn: (prefId: string) => deletePreference(prefId),
    onSuccess: () => {
      toast({ title: '偏好已删除' });
      void queryClient.invalidateQueries({ queryKey: ['personal', 'preferences'] });
    },
    onError: (err) => {
      toast({ title: '删除失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const memoryConfirmMutation = useMutation({
    mutationFn: (memoryId: string) => confirmMemory(memoryId),
    onSuccess: () => {
      toast({ title: '记忆已确认' });
      void queryClient.invalidateQueries({ queryKey: ['personal', 'memories'] });
    },
    onError: (err) => {
      toast({ title: '确认失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const memoryDeleteMutation = useMutation({
    mutationFn: (memoryId: string) => deleteMemory(memoryId),
    onSuccess: () => {
      toast({ title: '记忆已删除' });
      void queryClient.invalidateQueries({ queryKey: ['personal', 'memories'] });
    },
    onError: (err) => {
      toast({ title: '删除失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const defaultCategory = prefsQuery.data?.[0]?.pref_category ?? '';
  const [prefOpen, setPrefOpen] = useState(false);
  const [prefForm, setPrefForm] = useState({
    pref_category: '',
    pref_key: '',
    pref_value: '',
    description: '',
  });

  const openPrefDialog = () => {
    setPrefForm({
      pref_category: defaultCategory,
      pref_key: '',
      pref_value: '',
      description: '',
    });
    setPrefOpen(true);
  };

  const prefUpsertMutation = useMutation({
    mutationFn: (payload: PreferenceUpsertPayload) => upsertPreference(payload),
    onSuccess: () => {
      toast({ title: '偏好已保存' });
      setPrefOpen(false);
      void queryClient.invalidateQueries({ queryKey: ['personal', 'preferences'] });
    },
    onError: (err) => {
      toast({ title: '保存失败', description: getErrorMessage(err), variant: 'destructive' });
    },
  });

  const handlePrefSubmit = (e: FormEvent) => {
    e.preventDefault();
    const category = prefForm.pref_category.trim();
    const key = prefForm.pref_key.trim();
    if (!category || !key) return;
    // 优先按 JSON 解析，失败则按纯字符串保存（偏好值本身可为任意 JSON）
    let parsedValue: unknown = prefForm.pref_value;
    const raw = prefForm.pref_value.trim();
    if (raw !== '') {
      try {
        parsedValue = JSON.parse(raw) as unknown;
      } catch {
        parsedValue = raw;
      }
    }
    prefUpsertMutation.mutate({
      pref_category: category,
      pref_key: key,
      pref_value: parsedValue,
      description: prefForm.description.trim() || null,
    });
  };

  const handleProfileSubmit = (e: FormEvent) => {
    e.preventDefault();
    updateMutation.mutate({
      phone_mock: phoneMock.trim() || null,
      bio: bio.trim() || null,
    });
  };

  const [prefToDelete, setPrefToDelete] = useState<PreferenceOut | null>(null);
  const [memoryToDelete, setMemoryToDelete] = useState<MemoryOut | null>(null);

  const memories = memoriesQuery.data?.items ?? [];
  const memoryTotal = memoriesQuery.data?.total ?? 0;
  const memoryTotalPages = Math.max(1, Math.ceil(memoryTotal / MEMORY_PAGE_SIZE));
  const preferences = prefsQuery.data ?? [];

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold">我的档案</h1>
        {profile?.is_mock_data && <Badge variant="secondary">演示数据</Badge>}
        {profile && (
          <Badge variant="outline" className="ml-auto">
            {profile.is_active ? '账号正常' : '账号停用'}
          </Badge>
        )}
      </div>

      {profileQuery.isPending ? (
        <Card>
          <CardContent className="space-y-3 p-6">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-5 w-full" />
            ))}
          </CardContent>
        </Card>
      ) : profileQuery.isError ? (
        <Card>
          <CardContent>
            <ErrorState
              message={getErrorMessage(profileQuery.error)}
              onRetry={() => void profileQuery.refetch()}
            />
          </CardContent>
        </Card>
      ) : profile ? (
        <>
          <Card>
            <CardHeader>
              <CardTitle className="text-base">基本信息</CardTitle>
              <CardDescription>关键字段由学校维护，仅「联系电话」与「个人简介」可自行修改</CardDescription>
            </CardHeader>
            <CardContent className="space-y-6">
              <ProfileBasics profile={profile} />
              <form className="space-y-4 border-t pt-4" onSubmit={handleProfileSubmit} noValidate>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label htmlFor="profile-phone">联系电话</Label>
                    <Input
                      id="profile-phone"
                      value={phoneMock}
                      onChange={(e: ChangeEvent<HTMLInputElement>) => setPhoneMock(e.target.value)}
                      placeholder="如：138****1234"
                    />
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <Label htmlFor="profile-bio">个人简介</Label>
                    <Textarea
                      id="profile-bio"
                      rows={3}
                      value={bio}
                      onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setBio(e.target.value)}
                      placeholder="介绍一下你的专业方向、兴趣等"
                    />
                  </div>
                </div>
                {saveError && <p className="text-sm text-destructive">{saveError}</p>}
                <Button type="submit" disabled={updateMutation.isPending}>
                  {updateMutation.isPending ? '保存中…' : '保存修改'}
                </Button>
              </form>
            </CardContent>
          </Card>
        </>
      ) : (
        <Card>
          <CardContent>
            <p className="py-10 text-center text-sm text-muted-foreground">暂无档案信息</p>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader className="flex flex-row items-start justify-between space-y-0">
          <div className="space-y-1.5">
            <CardTitle className="text-base">个人偏好</CardTitle>
            <CardDescription>AI 助手会参考这些偏好提供建议</CardDescription>
          </div>
          <Button size="sm" onClick={openPrefDialog}>
            <Plus className="h-4 w-4 shrink-0" />
            新增偏好
          </Button>
        </CardHeader>
        <CardContent className="space-y-3">
          {prefsQuery.isPending ? (
            Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-14 w-full" />)
          ) : prefsQuery.isError ? (
            <ErrorState
              message={getErrorMessage(prefsQuery.error)}
              onRetry={() => void prefsQuery.refetch()}
            />
          ) : preferences.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">暂无偏好设置</p>
          ) : (
            <div className="divide-y divide-border">
              {preferences.map((pref) => (
                <div key={pref.id} className="flex flex-wrap items-start gap-2 py-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="outline">{pref.pref_category}</Badge>
                      <span className="font-mono text-xs text-muted-foreground">{pref.pref_key}</span>
                      {!pref.is_active && <Badge variant="secondary">已停用</Badge>}
                    </div>
                    <p className="break-words text-sm">{valueText(pref.pref_value)}</p>
                    {pref.description && (
                      <p className="text-xs text-muted-foreground">{pref.description}</p>
                    )}
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-destructive"
                    disabled={prefDeleteMutation.isPending}
                    onClick={() => setPrefToDelete(pref)}
                  >
                    <Trash2 className="h-4 w-4 shrink-0" />
                    删除
                  </Button>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">AI 记忆</CardTitle>
          <CardDescription>确认后 AI 会长期采用该记忆；未确认的记忆可删除</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {memoriesQuery.isPending ? (
            Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-16 w-full" />)
          ) : memoriesQuery.isError ? (
            <ErrorState
              message={getErrorMessage(memoriesQuery.error)}
              onRetry={() => void memoriesQuery.refetch()}
            />
          ) : memories.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">暂无记忆条目</p>
          ) : (
            <>
              <div className="divide-y divide-border">
                {memories.map((memory) => (
                  <div key={memory.id} className="flex flex-wrap items-start gap-2 py-3">
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant="outline">
                          {MEMORY_TYPE_LABEL[memory.memory_type] ?? memory.memory_type}
                        </Badge>
                        {memory.is_confirmed ? (
                          <Badge variant="secondary">
                            <Check className="h-3 w-3" />
                            已确认
                          </Badge>
                        ) : (
                          <Badge variant="destructive">待确认</Badge>
                        )}
                        <span className="text-xs text-muted-foreground">
                          {formatDateTime(memory.created_at)}
                        </span>
                      </div>
                      <p className="break-words text-sm">{memory.content}</p>
                    </div>
                    <div className="flex shrink-0 gap-1">
                      {!memory.is_confirmed && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={memoryConfirmMutation.isPending}
                          onClick={() => memoryConfirmMutation.mutate(memory.id)}
                        >
                          确认
                        </Button>
                      )}
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive"
                        disabled={memoryDeleteMutation.isPending}
                        onClick={() => setMemoryToDelete(memory)}
                      >
                        <Trash2 className="h-4 w-4 shrink-0" />
                        删除
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
              <div className="flex items-center justify-between pt-2">
                <span className="text-sm text-muted-foreground">
                  共 {memoryTotal} 条 · 第 {memoryPage}/{memoryTotalPages} 页
                </span>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={memoryPage <= 1}
                    onClick={() => setMemoryPage((p) => Math.max(1, p - 1))}
                  >
                    上一页
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={memoryPage >= memoryTotalPages}
                    onClick={() => setMemoryPage((p) => p + 1)}
                  >
                    下一页
                  </Button>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <Dialog open={prefOpen} onOpenChange={(o) => !prefUpsertMutation.isPending && setPrefOpen(o)}>
        <DialogContent className="sm:max-w-lg">
          <form className="space-y-4" onSubmit={handlePrefSubmit}>
            <DialogHeader>
              <DialogTitle>新增 / 更新偏好</DialogTitle>
              <DialogDescription>同一分类 + 键名重复提交会覆盖原值</DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="pref-category">分类 *</Label>
                <Input
                  id="pref-category"
                  value={prefForm.pref_category}
                  onChange={(e) => setPrefForm((f) => ({ ...f, pref_category: e.target.value }))}
                  placeholder="如：study / life"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="pref-key">键名 *</Label>
                <Input
                  id="pref-key"
                  value={prefForm.pref_key}
                  onChange={(e) => setPrefForm((f) => ({ ...f, pref_key: e.target.value }))}
                  placeholder="如：preferred_study_time"
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="pref-value">值</Label>
              <Textarea
                id="pref-value"
                rows={3}
                value={prefForm.pref_value}
                onChange={(e) => setPrefForm((f) => ({ ...f, pref_value: e.target.value }))}
                placeholder='支持 JSON，如 {"slot":"evening"}；普通文本按字符串保存'
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="pref-description">说明（可选）</Label>
              <Input
                id="pref-description"
                value={prefForm.description}
                onChange={(e) => setPrefForm((f) => ({ ...f, description: e.target.value }))}
              />
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={prefUpsertMutation.isPending}
                onClick={() => setPrefOpen(false)}
              >
                取消
              </Button>
              <Button
                type="submit"
                disabled={
                  prefUpsertMutation.isPending ||
                  !prefForm.pref_category.trim() ||
                  !prefForm.pref_key.trim()
                }
              >
                保存
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog open={prefToDelete !== null} onOpenChange={(o) => !o && setPrefToDelete(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>删除偏好</DialogTitle>
            <DialogDescription>
              确认删除「{prefToDelete?.pref_category} / {prefToDelete?.pref_key}」？该操作不可恢复。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setPrefToDelete(null)}>
              取消
            </Button>
            <Button
              variant="destructive"
              disabled={prefDeleteMutation.isPending}
              onClick={() => {
                if (!prefToDelete) return;
                prefDeleteMutation.mutate(prefToDelete.id, {
                  onSettled: () => setPrefToDelete(null),
                });
              }}
            >
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={memoryToDelete !== null} onOpenChange={(o) => !o && setMemoryToDelete(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>删除记忆</DialogTitle>
            <DialogDescription>删除后 AI 将不再引用该记忆，该操作不可恢复。</DialogDescription>
          </DialogHeader>
          <div className="rounded-md bg-muted p-3 text-sm">
            {memoryToDelete ? memoryToDelete.content : null}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setMemoryToDelete(null)}>
              取消
            </Button>
            <Button
              variant="destructive"
              disabled={memoryDeleteMutation.isPending}
              onClick={() => {
                if (!memoryToDelete) return;
                memoryDeleteMutation.mutate(memoryToDelete.id, {
                  onSettled: () => setMemoryToDelete(null),
                });
              }}
            >
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}