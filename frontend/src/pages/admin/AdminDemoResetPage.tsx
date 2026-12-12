import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Loader2, RotateCcw } from 'lucide-react';
import { ApiError } from '@/api/client';
import { resetDemoEnv, type DemoResetResult } from '@/api/adminPersonal';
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
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { toast } from '@/components/ui/toast';

/** 失败统一展示 code + message，便于排障 */
function errText(err: unknown): string {
  if (err instanceof ApiError) return `${err.code}：${err.message}`;
  if (err instanceof Error && err.message) return err.message;
  return '操作失败，请稍后重试';
}

function fmtDateTime(s: string | null | undefined): string {
  if (!s) return '—';
  const d = new Date(s);
  return isNaN(d.getTime()) ? s : d.toLocaleString('zh-CN', { hour12: false });
}

export default function AdminDemoResetPage() {
  const queryClient = useQueryClient();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [result, setResult] = useState<DemoResetResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const openConfirm = () => {
    setError(null);
    setConfirmOpen(true);
  };

  const handleReset = async () => {
    if (resetting) return;
    setResetting(true);
    setError(null);
    try {
      const r = await resetDemoEnv();
      setResult(r);
      setConfirmOpen(false);
      toast({ title: '演示环境已重置', description: `重建完成于 ${fmtDateTime(r.reset_at)}` });
      // 演示数据被重建，失效所有缓存查询，避免其它页面读到旧数据
      queryClient.invalidateQueries();
    } catch (err) {
      setError(errText(err));
      setConfirmOpen(false);
      toast({ variant: 'destructive', title: '重置失败', description: errText(err) });
    } finally {
      setResetting(false);
    }
  };

  const countEntries = result ? Object.entries(result.counts) : [];

  return (
    <div className="mx-auto w-full max-w-4xl space-y-4 p-4 md:p-6">
      {/* 页头 */}
      <div className="flex items-center gap-2">
        <RotateCcw className="h-5 w-5 text-primary" />
        <div>
          <h1 className="text-lg font-semibold md:text-xl">演示环境重置</h1>
          <p className="text-sm text-muted-foreground">
            清空并重建本租户的虚拟校园演示数据，用于回归与演示前的状态复位
          </p>
        </div>
      </div>

      {/* 危险操作说明 */}
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base text-destructive">
            <AlertTriangle className="h-4 w-4" />
            危险操作
          </CardTitle>
          <CardDescription>
            重置将删除并重建所有演示数据（标记为 is_mock_data 的行与演示邮箱账号），
            真实业务数据不受影响。操作不可撤销，请谨慎执行。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <ul className="list-inside list-disc space-y-1 text-sm text-muted-foreground">
            <li>将重建课表、考试、成绩、奖学金、任务、日程、通知等演示数据</li>
            <li>重复执行不会翻倍，每次都会先清理再重建</li>
            <li>重置期间其他页面的数据可能短暂变化，完成后会自动刷新缓存</li>
          </ul>
          <div className="flex justify-end">
            <Button variant="destructive" onClick={openConfirm} disabled={resetting}>
              {resetting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RotateCcw className="h-4 w-4" />
              )}
              {resetting ? '重置中…' : '重置演示环境'}
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* 失败提示 */}
      {error && (
        <Card className="border-destructive/40 bg-destructive/5">
          <CardContent className="flex items-start gap-2 py-4 text-sm text-destructive">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="break-all">重置失败：{error}</span>
          </CardContent>
        </Card>
      )}

      {/* 结果：counts 键值表 + reset_at */}
      {result && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">重置结果</CardTitle>
            <CardDescription>
              重建完成时间：{fmtDateTime(result.reset_at)}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="overflow-hidden rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>数据集</TableHead>
                    <TableHead className="text-right">重建行数</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {countEntries.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={2} className="py-8 text-center text-sm text-muted-foreground">
                        —
                      </TableCell>
                    </TableRow>
                  ) : (
                    countEntries.map(([key, value]) => (
                      <TableRow key={key}>
                        <TableCell className="font-mono text-xs">{key}</TableCell>
                        <TableCell className="text-right text-sm">
                          {Number(value).toLocaleString('zh-CN')}
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </div>
          </CardContent>
        </Card>
      )}

      {/* 二次确认弹窗 */}
      <Dialog open={confirmOpen} onOpenChange={(o) => !resetting && setConfirmOpen(o)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-destructive">
              <AlertTriangle className="h-4 w-4" />
              确认重置演示环境？
            </DialogTitle>
            <DialogDescription>
              将重建演示数据：删除现有演示行与演示邮箱账号后重新生成。
              该操作不可撤销，且会短暂影响演示相关页面。
            </DialogDescription>
          </DialogHeader>
          <div className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
            此操作将重建演示数据，请确认无误后继续。
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmOpen(false)} disabled={resetting}>
              取消
            </Button>
            <Button variant="destructive" onClick={() => void handleReset()} disabled={resetting}>
              {resetting && <Loader2 className="h-4 w-4 animate-spin" />}
              {resetting ? '重置中…' : '确认重置'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}