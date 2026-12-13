import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  Bot,
  BookOpen,
  CheckCircle2,
  Loader2,
  Menu,
  MessageSquarePlus,
  MoreVertical,
  Pencil,
  Send,
  Square,
  Trash2,
} from 'lucide-react';
import { ApiError, getErrorMessage } from '@/api/client';
import * as chatApi from '@/api/chat';
import type { TaskResultOut } from '@/api/personal';
import type { SSEConfirmationRequired } from '@/api/sse';
import { useSSEChat } from '@/hooks/useSSEChat';
import { useTenantConfig } from '@/hooks/useTenantConfig';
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Input } from '@/components/ui/input';
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet';
import { Skeleton } from '@/components/ui/skeleton';
import { Textarea } from '@/components/ui/textarea';
import { toast } from '@/components/ui/toast';
import { CitationCard } from '@/components/shared/CitationCard';
import { ConfirmationCard } from '@/components/shared/ConfirmationCard';
import { QuotaBadge } from '@/components/shared/QuotaBadge';
import { SafeMarkdown } from '@/components/shared/SafeMarkdown';
import { cn } from '@/lib/utils';
import type { Conversation, Message, PageData, QuotaSummary } from '@/types';

/** assistant 气泡附加元数据：done 帧 agents_involved（可选，向后兼容） */
type MessageWithAgents = Message & { agents_involved?: string[] };

const INTENT_LABEL: Record<string, string> = {
  CAMPUS_RAG: '校园知识',
  SERVICE_GUIDE: '办事指南',
  HYBRID: '综合问答',
  GENERAL: '通用对话',
  ACADEMIC: '教务学业',
  CAMPUS_LIFE: '校园生活',
  OUT_OF_SCOPE_PRIVATE: '范围外话题',
};

const STAGE_LABEL: Record<string, string> = {
  classifying: '正在识别问题意图…',
  retrieving_knowledge: '正在检索校园知识库…',
  generating: 'AI 正在生成回答…',
};

const appendUniqueMessages = (existing: Message[], incoming: Message[]): Message[] => {
  const incomingIds = new Set(incoming.map((m) => m.id));
  return [...existing.filter((m) => !incomingIds.has(m.id)), ...incoming];
};

function UserBubble({ content }: { content: string }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-primary px-3.5 py-2 text-sm text-primary-foreground md:max-w-[75%]">
        {content}
      </div>
    </div>
  );
}

function AssistantMessageBody({ message }: { message: MessageWithAgents }) {
  const intent = message.intent_type ? INTENT_LABEL[message.intent_type] : undefined;
  return (
    <div className="max-w-[95%] md:max-w-[85%]">
      <div className="rounded-2xl rounded-bl-sm border bg-muted/40 px-3.5 py-3">
        <SafeMarkdown content={message.content} />
        {message.citations?.length > 0 && (
          <div className="mt-3 space-y-2">
            <p className="text-xs font-medium text-muted-foreground">参考来源</p>
            <div className="grid gap-2 sm:grid-cols-2">
              {message.citations.map((c, i) => (
                <CitationCard key={`${c.document_id}-${i}`} citation={c} index={i} />
              ))}
            </div>
          </div>
        )}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-1.5 px-1 text-[11px] text-muted-foreground">
        {intent && (
          <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal">
            {intent}
          </Badge>
        )}
        {message.model_name && <span>{message.model_name}</span>}
        {message.is_fallback && (
          <Badge variant="secondary" className="h-4 px-1.5 text-[10px] font-normal">
            备用模型接管
          </Badge>
        )}
        {message.agents_involved && message.agents_involved.length > 0 && (
          <Badge variant="outline" className="h-4 px-1.5 text-[10px] font-normal">
            由 {message.agents_involved.join('、')} Agent 协作完成
          </Badge>
        )}
      </div>
    </div>
  );
}

export default function ChatPage() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const { tenant } = useTenantConfig();

  // 会话数据
  const [activeId, setActiveId] = useState<string | null>(null);
  const { data: convPage, isPending: listLoading } = useQuery({
    queryKey: ['conversations'],
    queryFn: () => chatApi.listConversations(1, 50),
  });
  const { data: activeConv, isPending: detailLoading } = useQuery({
    queryKey: ['conversation', activeId],
    queryFn: () => chatApi.getConversation(activeId!),
    enabled: !!activeId,
  });
  const { data: quota } = useQuery({ queryKey: ['my-quota'], queryFn: chatApi.getMyQuota });

  // SSE 流状态机
  const {
    phase,
    streaming,
    toolCalls,
    pendingConfirmation,
    send,
    stop,
    reset,
    clearPendingConfirmation,
    clearTransient: resetTransient,
  } = useSSEChat();
  const sendingRef = useRef(false);

  // 本地过渡态
  const [pendingUser, setPendingUser] = useState<string | null>(null);
  const [localErrors, setLocalErrors] = useState<{ id: string; code: string; message: string }[]>(
    [],
  );
  // REQ-UI-CONFIRM-06：?prompt= 仅预填输入框，不自动发送
  const [input, setInput] = useState(() => searchParams.get('prompt') ?? '');

  /** 已执行的确认结果摘要（卡片确认后确认态被清理，摘要留在消息流中） */
  const [executedConfirmations, setExecutedConfirmations] = useState<
    { taskId: string; label: string; summary: string[]; message: string | null }[]
  >([]);

  // C-CHAT-SSE@1 第 7 条:URL 上下文参数
  const [guideContextId, setGuideContextId] = useState<string | null>(() =>
    searchParams.get('guide_context_id'),
  );
  const autoSentRef = useRef(false);

  // 弹窗
  const [renameDialog, setRenameDialog] = useState<{ open: boolean; id: string; title: string }>({
    open: false,
    id: '',
    title: '',
  });
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null);
  const [mobileListOpen, setMobileListOpen] = useState(false);

  // 自动滚动(仅当用户位于底部附近时跟随)
  const scrollWrapRef = useRef<HTMLDivElement>(null);
  const nearBottomRef = useRef(true);

  const conversations = convPage?.items ?? [];
  const messages = activeConv?.messages ?? [];

  const removeQueryParam = useCallback(
    (key: string) => {
      setSearchParams((prev) => {
        prev.delete(key);
        return prev;
      }, { replace: true });
    },
    [setSearchParams],
  );

  const clearTransient = useCallback(() => {
    // 切换/新建会话时清空流式工具状态、已执行摘要与指南上下文，避免串会话
    resetTransient();
    setPendingUser(null);
    setLocalErrors([]);
    setExecutedConfirmations([]);
    setGuideContextId(null);
    setMobileListOpen(false);
  }, [resetTransient]);

  const handleCardConfirmed = (confirmation: SSEConfirmationRequired, result: TaskResultOut) => {
    const payload = result.result_payload ?? {};
    const summary: string[] = [];
    if (payload.order_no != null) summary.push(`订单号：${String(payload.order_no)}`);
    const data = payload.data;
    const nested =
      data && typeof data === 'object'
        ? (data as Record<string, unknown>).recipient_count
        : undefined;
    const recipientCount = nested ?? payload.recipient_count;
    if (recipientCount != null) summary.push(`通知人数：${String(recipientCount)}`);
    setExecutedConfirmations((prev) => [
      ...prev,
      {
        taskId: confirmation.task_id,
        label: confirmation.title || confirmation.action_type,
        summary,
        message: result.message ?? null,
      },
    ]);
    clearPendingConfirmation();
  };

  const selectConversation = (id: string) => {
    if (id === activeId) {
      setMobileListOpen(false);
      return;
    }
    clearTransient();
    setActiveId(id);
    nearBottomRef.current = true;
  };

  const handleNew = () => {
    clearTransient();
    setActiveId(null);
  };

  const syncListMeta = (id: string, title: string | undefined, at: string, countDelta: number) => {
    queryClient.setQueryData<PageData<Conversation>>(['conversations'], (old) =>
      old
        ? {
            ...old,
            items: old.items.map((c) =>
              c.id === id
                ? {
                    ...c,
                    title: title ?? c.title,
                    last_message_at: at,
                    message_count: c.message_count + countDelta,
                  }
                : c,
            ),
          }
        : old,
    );
  };

  const handleSendError = (err: unknown) => {
    const msg = getErrorMessage(err);
    if (err instanceof ApiError && err.code === 'QUOTA_EXCEEDED') {
      queryClient.invalidateQueries({ queryKey: ['my-quota'] });
      toast({
        variant: 'destructive',
        title: '今日 AI 额度已用尽',
        description: `${msg}。额度将于次日 0 点重置,或联系管理员调整配额。`,
      });
    } else if (err instanceof ApiError && err.code === 'RATE_LIMITED') {
      toast({ variant: 'destructive', title: '操作过于频繁', description: `${msg} 请稍候再试。` });
    } else if (err instanceof ApiError && err.code === 'AI_PROVIDER_UNAVAILABLE') {
      toast({ variant: 'destructive', title: 'AI 服务暂不可用', description: msg });
    } else {
      toast({ variant: 'destructive', title: '发送失败', description: msg });
    }
  };

  const doSend = useCallback(
    async (raw: string, opts?: { autoFromUrl?: boolean }) => {
      const content = raw.trim();
      if (!content || phase === 'streaming' || sendingRef.current) return;
      sendingRef.current = true;
      try {
        let targetConvId = activeId;
        if (!targetConvId) {
          const conv = await chatApi.createConversation();
          targetConvId = conv.id;
          queryClient.setQueryData<PageData<Conversation>>(['conversations'], (old) =>
            old ? { ...old, items: [conv, ...old.items], total: old.total + 1 } : old,
          );
          queryClient.setQueryData<Conversation>(['conversation', conv.id], {
            ...conv,
            messages: [],
          });
          setActiveId(conv.id);
        }
        const convId = targetConvId;
        const now = new Date().toISOString();
        setPendingUser(content);
        setInput('');
        setLocalErrors([]);
        nearBottomRef.current = true;

        const outcome = await send({ conversationId: convId, content, guideContextId });

        const userMsg: Message = {
          id: outcome.meta?.user_message_id ?? `local-user-${Date.now()}`,
          conversation_id: convId,
          role: 'user',
          content,
          citations: [],
          created_at: now,
        };

        if (outcome.status === 'done') {
          const assistantMsg: MessageWithAgents = {
            id: outcome.done.assistant_message_id,
            conversation_id: convId,
            role: 'assistant',
            content: outcome.content || '(模型未返回内容)',
            citations: outcome.citations,
            intent_type: (outcome.meta?.intent_type as Message['intent_type']) ?? undefined,
            model_name: outcome.done.model_name,
            is_fallback: outcome.done.is_fallback,
            agents_involved: outcome.done.agents_involved,
            created_at: now,
          };
          queryClient.setQueryData<Conversation>(['conversation', convId], (old) =>
            old
              ? { ...old, messages: appendUniqueMessages(old.messages ?? [], [userMsg, assistantMsg]) }
              : old,
          );
          syncListMeta(convId, outcome.done.conversation_title, now, 2);
          if (outcome.done.remaining_quota != null) {
            queryClient.setQueryData<QuotaSummary>(['my-quota'], (old) =>
              old
                ? {
                    ...old,
                    remaining_today: outcome.done.remaining_quota as number,
                    used_today: old.used_today + 1,
                  }
                : old,
            );
          }
          reset();
          setPendingUser(null);
          if (opts?.autoFromUrl) removeQueryParam('q');
        } else if (outcome.status === 'interrupted') {
          const partial = outcome.content.trim();
          const stoppedManually = outcome.interruptedReason === 'manual';
          const footerText = stoppedManually
            ? '回答已被手动停止,以上为已生成的部分内容'
            : '回答已中断,以上为已保留的生成内容';
          queryClient.setQueryData<Conversation>(['conversation', convId], (old) => {
            if (!old) return old;
            const incoming: Message[] = [userMsg];
            if (partial) {
              incoming.push({
                id: `local-assistant-${Date.now()}`,
                conversation_id: convId,
                role: 'assistant',
                content: `${partial}\n\n> *(${footerText})*`,
                citations: outcome.citations,
                created_at: now,
              });
            }
            return { ...old, messages: appendUniqueMessages(old.messages ?? [], incoming) };
          });
          syncListMeta(convId, undefined, now, partial ? 2 : 1);
          reset();
          setPendingUser(null);
          if (partial) {
            toast(
              stoppedManually
                ? { title: '已停止回答', description: '已生成的部分内容已保留' }
                : { title: '回答已中断', description: '网络或上游异常,已保留部分内容' },
            );
          }
          if (opts?.autoFromUrl) removeQueryParam('q');
        } else {
          // error 帧:主备全失败,不消耗额度;保留用户消息并展示错误行
          queryClient.setQueryData<Conversation>(['conversation', convId], (old) =>
            old ? { ...old, messages: appendUniqueMessages(old.messages ?? [], [userMsg]) } : old,
          );
          syncListMeta(convId, undefined, now, 1);
          setLocalErrors((prev) => [
            ...prev,
            { id: `err-${Date.now()}`, code: outcome.error.code, message: outcome.error.message },
          ]);
          toast({
            variant: 'destructive',
            title: `AI 回答失败(${outcome.error.code})`,
            description: outcome.error.message,
          });
          reset();
          setPendingUser(null);
        }
      } catch (err) {
        setPendingUser(null);
        handleSendError(err);
      } finally {
        sendingRef.current = false;
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [activeId, phase, send, guideContextId, queryClient, reset, removeQueryParam],
  );

  // C-CHAT-SSE@1 第 7 条:挂载后读取 q 自动发送一次,发送成功后从 URL 移除
  useEffect(() => {
    if (autoSentRef.current) return;
    const q = searchParams.get('q');
    if (!q || !q.trim()) return;
    autoSentRef.current = true;
    void doSend(q, { autoFromUrl: true });
    // 仅挂载时执行一次,避免 q 参数后续变化重复触发
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleScroll = () => {
    const el = scrollWrapRef.current;
    if (!el) return;
    nearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  };

  useEffect(() => {
    const el = scrollWrapRef.current;
    if (el && nearBottomRef.current) el.scrollTop = el.scrollHeight;
  }, [messages.length, streaming?.content, pendingUser, phase, detailLoading, activeId]);

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void doSend(input);
    }
  };

  const handleRename = async () => {
    const { id, title } = renameDialog;
    const trimmed = title.trim();
    if (!id || !trimmed) return;
    try {
      await chatApi.renameConversation(id, trimmed);
      queryClient.setQueryData<PageData<Conversation>>(['conversations'], (old) =>
        old ? { ...old, items: old.items.map((c) => (c.id === id ? { ...c, title: trimmed } : c)) } : old,
      );
      queryClient.setQueryData<Conversation>(['conversation', id], (old) =>
        old ? { ...old, title: trimmed } : old,
      );
      setRenameDialog({ open: false, id: '', title: '' });
      toast({ title: '已重命名' });
    } catch (err) {
      toast({ variant: 'destructive', title: '重命名失败', description: getErrorMessage(err) });
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    const id = deleteTarget.id;
    try {
      await chatApi.deleteConversation(id);
      queryClient.setQueryData<PageData<Conversation>>(['conversations'], (old) =>
        old
          ? {
              ...old,
              items: old.items.filter((c) => c.id !== id),
              total: Math.max(0, old.total - 1),
            }
          : old,
      );
      if (activeId === id) setActiveId(null);
      setDeleteTarget(null);
      toast({ title: '会话已删除' });
    } catch (err) {
      toast({ variant: 'destructive', title: '删除失败', description: getErrorMessage(err) });
    }
  };

  const renderConvList = () => (
    <div className="flex h-full min-h-0 flex-col">
      <div className="p-3">
        <Button className="w-full" onClick={handleNew}>
          <MessageSquarePlus />
          新建对话
        </Button>
      </div>
      <div className="flex-1 space-y-1 overflow-y-auto px-2 pb-3">
        {listLoading ? (
          Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-10 w-full rounded-md" />
          ))
        ) : conversations.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs text-muted-foreground">暂无历史会话</p>
        ) : (
          conversations.map((c) => (
            <div
              key={c.id}
              className={cn(
                'group flex items-center rounded-md pr-1 transition-colors',
                c.id === activeId ? 'bg-accent text-accent-foreground' : 'hover:bg-accent/60',
              )}
            >
              <button
                className="min-w-0 flex-1 truncate px-2 py-2 text-left text-sm"
                onClick={() => selectConversation(c.id)}
                title={c.title}
              >
                {c.title || '未命名对话'}
              </button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 shrink-0 opacity-60 hover:opacity-100"
                    aria-label="会话操作"
                  >
                    <MoreVertical className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
                  <DropdownMenuItem
                    onClick={() => setRenameDialog({ open: true, id: c.id, title: c.title })}
                  >
                    <Pencil className="h-4 w-4" />
                    重命名
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    className="text-destructive focus:text-destructive"
                    onClick={() => setDeleteTarget(c)}
                  >
                    <Trash2 className="h-4 w-4" />
                    删除
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          ))
        )}
      </div>
    </div>
  );

  const renderWelcome = () => (
    <div className="flex flex-col items-center pt-6 text-center md:pt-16">
      <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10">
        <Bot className="h-8 w-8 text-primary" />
      </div>
      <h2 className="mt-4 text-xl font-semibold md:text-2xl">
        {tenant?.welcome_title ?? '你好,我是校园 AI 智能助手'}
      </h2>
      {tenant?.welcome_message && (
        <p className="mt-2 max-w-md text-sm text-muted-foreground">{tenant.welcome_message}</p>
      )}
      {tenant?.suggested_questions?.length ? (
        <div className="mt-6 grid w-full max-w-xl gap-2 sm:grid-cols-2">
          {tenant.suggested_questions.map((q) => (
            <Button
              key={q}
              variant="outline"
              className="h-auto whitespace-normal py-2.5 text-left text-sm leading-snug"
              onClick={() => void doSend(q)}
            >
              {q}
            </Button>
          ))}
        </div>
      ) : null}
    </div>
  );

  const renderStreamingBubble = () => {
    if (phase !== 'streaming' || !streaming) return null;
    return (
      <div className="max-w-[95%] rounded-2xl rounded-bl-sm border bg-muted/40 px-3.5 py-3 md:max-w-[85%]">
        {streaming.content ? (
          <>
            <SafeMarkdown content={streaming.content} />
            <div className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
              <Loader2 className="h-3 w-3 animate-spin" />
              正在生成…
            </div>
          </>
        ) : (
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin text-primary" />
            <span>{STAGE_LABEL[streaming.meta?.stage ?? ''] ?? '正在思考…'}</span>
            {streaming.meta?.intent_type && INTENT_LABEL[streaming.meta.intent_type] && (
              <Badge variant="outline">{INTENT_LABEL[streaming.meta.intent_type]}</Badge>
            )}
          </div>
        )}
        {streaming.citations.length > 0 && (
          <div className="mt-3 space-y-2">
            <p className="text-xs font-medium text-muted-foreground">参考来源</p>
            <div className="grid gap-2 sm:grid-cols-2">
              {streaming.citations.map((c, i) => (
                <CitationCard key={`${c.document_id}-${i}`} citation={c} index={i} />
              ))}
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderToolCalls = () => {
    if (toolCalls.length === 0) return null;
    return (
      <div className="max-w-[95%] rounded-xl border bg-muted/30 px-3 py-2 text-xs text-muted-foreground md:max-w-[85%]">
        <p className="font-medium">工具调用</p>
        <ul className="mt-1 space-y-1">
          {toolCalls.map((t, i) => (
            <li key={`${t.tool_name}-${t.phase}-${i}`} className="flex min-w-0 items-center gap-1.5">
              {t.phase === 'start' ? (
                <Loader2 className="h-3 w-3 shrink-0 animate-spin text-primary" />
              ) : t.ok === false ? (
                <AlertTriangle className="h-3 w-3 shrink-0 text-destructive" />
              ) : (
                <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-600" />
              )}
              <span className="truncate font-medium text-foreground/80">{t.tool_name}</span>
              {t.summary && <span className="truncate">{t.summary}</span>}
              <Badge
                variant="outline"
                className="ml-auto h-4 shrink-0 px-1.5 text-[10px] font-normal"
              >
                {t.phase === 'start' ? '执行中' : t.ok === false ? '失败' : '完成'}
              </Badge>
            </li>
          ))}
        </ul>
      </div>
    );
  };

  const hasStreamedUserInMessages = Boolean(
    streaming?.meta?.user_message_id &&
      messages.some((m) => m.id === streaming.meta!.user_message_id),
  );
  const lastMessage = messages[messages.length - 1];
  const hasPendingAtTail = Boolean(
    pendingUser && lastMessage?.role === 'user' && lastMessage.content === pendingUser,
  );

  const renderMessages = () => (
    <>
      {messages.map((m) =>
        m.role === 'user' ? <UserBubble key={m.id} content={m.content} /> : <AssistantMessageBody key={m.id} message={m} />,
      )}
      {localErrors.map((e) => (
        <div
          key={e.id}
          className="flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-medium">AI 回答失败({e.code})</p>
            <p className="text-destructive/90">{e.message}</p>
          </div>
        </div>
      ))}
      {pendingUser && !hasStreamedUserInMessages && !hasPendingAtTail && (
        <UserBubble content={pendingUser} />
      )}
      {renderToolCalls()}
      {executedConfirmations.map((e) => (
        <div
          key={e.taskId}
          className="flex items-start gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-sm"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
          <div className="min-w-0">
            <p className="font-medium text-emerald-700 dark:text-emerald-400">
              已执行 · {e.label}
            </p>
            {e.summary.length > 0 && (
              <p className="text-xs text-emerald-700/90 dark:text-emerald-400/90">
                {e.summary.join(' · ')}
              </p>
            )}
            {e.message && <p className="text-xs text-muted-foreground">{e.message}</p>}
          </div>
        </div>
      ))}
      {pendingConfirmation && (
        <ConfirmationCard
          key={pendingConfirmation.task_id}
          taskId={pendingConfirmation.task_id}
          actionType={pendingConfirmation.action_type}
          title={pendingConfirmation.title}
          preview={pendingConfirmation.preview}
          nonce={pendingConfirmation.nonce}
          onConfirmed={(result) => handleCardConfirmed(pendingConfirmation, result)}
          onCancel={clearPendingConfirmation}
        />
      )}
      {renderStreamingBubble()}
      {detailLoading && (
        <div className="flex justify-center py-8">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      )}
    </>
  );

  const showWelcome =
    !activeId ||
    (!detailLoading &&
      messages.length === 0 &&
      phase !== 'streaming' &&
      !pendingUser &&
      !pendingConfirmation &&
      executedConfirmations.length === 0);

  return (
    <div className="flex h-[100dvh] overflow-hidden bg-background">
      {/* 桌面侧栏 */}
      <aside className="hidden w-64 shrink-0 flex-col border-r md:flex">
        {renderConvList()}
      </aside>

      {/* 主对话区 */}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between gap-2 border-b px-2 py-2.5 md:px-4">
          <div className="flex min-w-0 items-center gap-1">
            {/* 移动端会话抽屉 */}
            <Sheet open={mobileListOpen} onOpenChange={setMobileListOpen}>
              <SheetTrigger asChild>
                <Button variant="ghost" size="icon" className="md:hidden" aria-label="会话列表">
                  <Menu />
                </Button>
              </SheetTrigger>
              <SheetContent side="left" className="w-72 p-0">
                <SheetHeader className="border-b px-3 py-2.5 text-left">
                  <SheetTitle className="text-base">历史会话</SheetTitle>
                </SheetHeader>
                {renderConvList()}
              </SheetContent>
            </Sheet>
            <Bot className="h-5 w-5 shrink-0 text-primary" />
            <h1 className="truncate text-sm font-semibold md:text-base">
              {tenant?.name ? `${tenant.name} AI 智能助手` : 'AI 智能助手'}
            </h1>
          </div>
        </header>

        {/* 消息滚动区 */}
        <div ref={scrollWrapRef} onScroll={handleScroll} className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-3xl space-y-4 px-3 py-4 md:px-4">
            {showWelcome ? renderWelcome() : renderMessages()}
          </div>
        </div>

        {/* 输入区 */}
        <div className="border-t bg-background px-3 pb-3 pt-2 md:px-4">
          <div className="mx-auto w-full max-w-3xl space-y-2">
            <div className="flex items-center justify-between gap-2">
              {guideContextId ? (
                <Badge
                  variant="outline"
                  className="gap-1"
                  title="回答将结合所选办事指南上下文进行精准检索"
                >
                  <BookOpen className="h-3 w-3" />
                  指南追问模式
                </Badge>
              ) : (
                <span />
              )}
              <QuotaBadge quota={quota ?? null} />
            </div>
            <div className="flex items-end gap-2">
              <Textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="输入你的问题,Enter 发送,Shift+Enter 换行…"
                disabled={phase === 'streaming'}
                rows={2}
                className="min-h-[46px] resize-none"
              />
              {phase === 'streaming' ? (
                <Button
                  variant="destructive"
                  size="icon"
                  className="h-[46px] w-[46px] shrink-0"
                  onClick={stop}
                  aria-label="停止回答"
                >
                  <Square />
                </Button>
              ) : (
                <Button
                  size="icon"
                  className="h-[46px] w-[46px] shrink-0"
                  onClick={() => void doSend(input)}
                  disabled={!input.trim()}
                  aria-label="发送"
                >
                  <Send />
                </Button>
              )}
            </div>
          </div>
        </div>
      </main>

      {/* 重命名弹窗 */}
      <Dialog
        open={renameDialog.open}
        onOpenChange={(open) => setRenameDialog((d) => ({ ...d, open }))}
      >
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>重命名会话</DialogTitle>
            <DialogDescription>为该会话设置一个便于识别的标题</DialogDescription>
          </DialogHeader>
          <Input
            value={renameDialog.title}
            onChange={(e) => setRenameDialog((d) => ({ ...d, title: e.target.value }))}
            maxLength={100}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing) void handleRename();
            }}
            autoFocus
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRenameDialog({ open: false, id: '', title: '' })}>
              取消
            </Button>
            <Button onClick={() => void handleRename()} disabled={!renameDialog.title.trim()}>
              保存
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* 删除确认弹窗 */}
      <Dialog open={!!deleteTarget} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>删除会话</DialogTitle>
            <DialogDescription>
              确定删除「{deleteTarget?.title || '未命名对话'}」吗?该会话及其全部消息将被彻底删除,不可恢复。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteTarget(null)}>
              取消
            </Button>
            <Button variant="destructive" onClick={() => void handleDelete()}>
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}