/** Task inspector: metadata, actions, persisted history, and live SSE output. */

import { useEffect, useState, type RefObject } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  ArrowDownIcon,
  CheckIcon,
  CopyIcon,
  Maximize2Icon,
  Minimize2Icon,
  XIcon,
} from 'lucide-react';

import { apiClient } from '@/api/client';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
  useCancelTask,
  useDeleteTask,
  usePauseTask,
  useResumeTask,
  useRunTask,
  useTaskLogs,
  taskKeys,
} from '@/hooks/useTasks';
import { copyText } from '@/lib/clipboard';
import { effectiveProgressPercent, fmtCompact, fmtDuration, formatBytes, formatEta } from '@/lib/format';
import { cn } from '@/lib/utils';
import { StatusBadge, TaskTypeBadge } from '@/components/StatusBadge';
import type { SyncLog, SyncProgress, SyncTask } from '@/types';

const BASE_URL = import.meta.env.VITE_API_URL || '/api';

/** Keep running entries first, then order newest start time first. */
function sortLogs(logs: SyncLog[]): SyncLog[] {
  return [...logs].sort((a, b) => {
    if (a.status === 'running') return -1;
    if (b.status === 'running') return 1;
    return new Date(b.started_at).getTime() - new Date(a.started_at).getTime();
  });
}

const STATUS_SUMMARY: Record<string, string> = {
  running: '运行中',
  success: '成功',
  failed: '失败',
  cancelled: '已取消',
};

type StreamState = 'idle' | 'connecting' | 'connected' | 'done' | 'error';

function InspectorLogs({
  taskId,
  containerRef,
  maximized,
  active,
  taskActive,
}: {
  taskId: number;
  containerRef: RefObject<HTMLDivElement | null>;
  maximized: boolean;
  active: boolean;
  taskActive: boolean;
}) {
  const queryClient = useQueryClient();
  const logsQuery = useTaskLogs(taskId);
  const refetchLogs = logsQuery.refetch;
  const logs = logsQuery.data ?? [];
  const sortedLogs = sortLogs(logs);
  const [logTab, setLogTab] = useState<'output' | 'recent'>('output');
  const [selectedLogId, setSelectedLogId] = useState<number | null>(null);
  const [liveOutput, setLiveOutput] = useState<string[]>([]);
  const [liveProgress, setLiveProgress] = useState<SyncProgress | null>(null);
  const [streamState, setStreamState] = useState<StreamState>('idle');
  const [autoScroll, setAutoScroll] = useState(true);
  const [copied, setCopied] = useState(false);
  const [copyTimer, setCopyTimer] = useState<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    setSelectedLogId(null);
    setLogTab('output');
    setLiveProgress(null);
  }, [taskId]);

  const selectedLog = sortedLogs.find((log) => log.id === selectedLogId) ?? sortedLogs[0] ?? null;
  const runningLog = selectedLog?.status === 'running';
  const selectedId = selectedLog?.id;

  // A queued task may have no running log yet. Poll while the inspector is
  // open so the first running log appears and can then activate SSE below.
  useEffect(() => {
    if (!active || !taskActive) return;
    const timer = setInterval(() => void refetchLogs(), 5000);
    return () => clearInterval(timer);
  }, [active, taskActive, taskId, refetchLogs]);

  // Only an open inspector viewing a running log needs an SSE connection.
  useEffect(() => {
    setLiveOutput([]);
    if (!active || !runningLog) {
      setStreamState('idle');
      return;
    }

    const eventSource = new EventSource(`${BASE_URL}/tasks/${taskId}/logs/stream`);
    setStreamState('connecting');
    setLiveProgress(null);
    eventSource.onopen = () => setStreamState('connected');
    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as {
          line?: string;
          done?: boolean;
          progress?: SyncProgress;
        };
        if (data.done) {
          eventSource.close();
          setStreamState('done');
          queryClient.invalidateQueries({ queryKey: taskKeys.logs(taskId) });
        } else {
          setLiveOutput((previous) => [...previous, data.line ?? '']);
          if (data.progress) setLiveProgress(data.progress);
        }
      } catch {
        // Ignore malformed events; polling still provides persisted output.
      }
    };
    eventSource.onerror = () => {
      eventSource.close();
      setStreamState('error');
    };
    return () => eventSource.close();
  }, [taskId, queryClient, active, runningLog, selectedId]);

  useEffect(() => setAutoScroll(true), [taskId, selectedLogId, logTab]);

  useEffect(() => {
    const element = containerRef.current;
    if (element && autoScroll) element.scrollTop = element.scrollHeight;
  }, [liveOutput, selectedLogId, logTab, autoScroll, containerRef]);

  useEffect(() => {
    return () => {
      if (copyTimer) clearTimeout(copyTimer);
    };
  }, [copyTimer]);

  async function handleCopy(text: string) {
    try {
      await copyText(text);
      setCopied(true);
      if (copyTimer) clearTimeout(copyTimer);
      setCopyTimer(setTimeout(() => setCopied(false), 1500));
    } catch {
      toast.error('复制失败，请检查浏览器剪贴板权限');
    }
  }

  const hasLive = liveOutput.length > 0;
  const liveLines = hasLive
    ? liveOutput
    : selectedLog?.output
      ? selectedLog.output.split('\n')
      : [];
  const historyLines = selectedLog?.output ? selectedLog.output.split('\n') : [];
  const lines = runningLog ? liveLines : historyLines;
  const livePercent = liveProgress ? effectiveProgressPercent(liveProgress) : 0;
  const copyValue = runningLog && hasLive ? liveOutput.join('\n') : (selectedLog?.output ?? '');
  const summaryMeta = selectedLog
    ? `${fmtCompact(selectedLog.started_at)} → ${fmtCompact(selectedLog.finished_at)} · ${fmtDuration(selectedLog.started_at, selectedLog.finished_at)}`
    : '';
  const summaryColor =
    selectedLog?.status === 'success'
      ? 'text-success'
      : selectedLog?.status === 'failed'
        ? 'text-destructive'
        : 'text-info';

  return (
    <Tabs
      value={logTab}
      onValueChange={(value) => setLogTab(value as 'output' | 'recent')}
      className="flex min-h-0 flex-1 flex-col px-4 pb-3 pt-2"
    >
      <TabsList className="shrink-0">
        <TabsTrigger value="output" className="flex-1">执行输出</TabsTrigger>
        <TabsTrigger value="recent" className="flex-1">
          最近执行
          {sortedLogs.length > 0 && (
            <span className={cn('ml-1.5 font-mono text-[11px] tabular-nums', logTab === 'recent' ? 'text-foreground/80' : 'text-muted-foreground')}>
              {sortedLogs.length}
            </span>
          )}
        </TabsTrigger>
      </TabsList>

      <TabsContent value="output" className="mt-2 flex min-h-0 flex-1 flex-col">
        <div className="mb-2 flex min-h-7 shrink-0 items-center gap-2 text-[11.5px] font-semibold tracking-[0.04em] text-muted-foreground">
          <span>{runningLog ? '实时输出' : '执行输出'}</span>
          {runningLog && streamState === 'connected' && <span className="font-normal text-info">已连接</span>}
          {runningLog && streamState === 'error' && <span className="font-normal text-warning">已断线</span>}
          {runningLog && liveProgress && (
            <span className="font-normal text-info tabular-nums">
              {livePercent}% · {formatEta(livePercent, selectedLog?.started_at)}
              {liveProgress.rate_bytes_per_sec ? (
                <> · ↓ {formatBytes(liveProgress.rate_bytes_per_sec)}/s</>
              ) : null}
            </span>
          )}
          <span className="ml-auto flex items-center gap-1.5 font-normal">
            {!autoScroll && lines.length > 0 && (
              <Button
                variant="ghost"
                size="xs"
                onClick={() => {
                  const element = containerRef.current;
                  if (element) element.scrollTop = element.scrollHeight;
                  setAutoScroll(true);
                }}
              >
                <ArrowDownIcon />
                回到底部
              </Button>
            )}
            <span className="font-mono">skopeo</span>
            {copyValue && (
              <Button variant="outline" size="xs" title="复制输出" onClick={() => void handleCopy(copyValue)}>
                {copied ? <CheckIcon /> : <CopyIcon />}
                {copied ? '已复制' : '复制'}
              </Button>
            )}
          </span>
        </div>
        <div
          ref={containerRef}
          tabIndex={0}
          data-terminal
          role="log"
          aria-label="实时输出终端"
          onScroll={(event) => {
            const element = event.currentTarget;
            setAutoScroll(element.scrollHeight - element.scrollTop - element.clientHeight < 32);
          }}
          className={cn(
            'min-h-32 flex-1 overflow-auto rounded-lg border bg-[#0a0b0e] p-3 font-mono text-[12.5px] leading-[1.75] text-[#c9d2e0] outline-none focus-visible:ring-2 focus-visible:ring-ring/50',
            maximized && 'overflow-x-auto',
          )}
        >
          {logsQuery.isLoading ? (
            <div className="flex flex-col gap-1.5" aria-hidden>
              <Skeleton className="h-3 w-4/5 opacity-40" />
              <Skeleton className="h-3 w-3/5 opacity-40" />
              <Skeleton className="h-3 w-2/3 opacity-40" />
            </div>
          ) : lines.length === 0 ? (
            <span className="text-[#8b95a7]">
              {runningLog
                ? streamState === 'connecting'
                  ? '正在连接实时输出…'
                  : streamState === 'error'
                    ? '实时连接不可用，等待持久化日志更新…'
                    : '等待输出…'
                : '暂无输出'}
            </span>
          ) : (
            <>
              {lines.map((line, index) => (
                <div key={index} className={cn(maximized ? 'whitespace-pre' : 'break-all whitespace-pre-wrap')}>{line}</div>
              ))}
              {runningLog && streamState === 'done' && (
                <div className="mt-1.5 border-t border-border pt-1 font-semibold text-info">实时输出已结束</div>
              )}
              {!runningLog && selectedLog && (
                <div className={cn('mt-1.5 border-t border-border pt-1 font-semibold', summaryColor)}>
                  {(STATUS_SUMMARY[selectedLog.status] ?? selectedLog.status) + (summaryMeta ? ` · ${summaryMeta}` : '')}
                </div>
              )}
            </>
          )}
          {runningLog && streamState === 'error' && (
            <div className="mt-2 border-t border-[#3d3320] pt-2 text-[#d8ad57]">
              实时连接已断开。当前保留已接收内容，持久化日志仍会每 5 秒刷新。
            </div>
          )}
        </div>
      </TabsContent>

      <TabsContent value="recent" className="mt-2 min-h-0 flex-1 overflow-y-auto">
        {sortedLogs.length === 0 ? (
          <p className="py-8 text-center text-xs text-muted-foreground">暂无执行记录</p>
        ) : (
          <div className="flex flex-col">
            {sortedLogs.slice(0, 10).map((log) => {
              const activeLog = selectedLog?.id === log.id;
              return (
                <button
                  key={log.id}
                  type="button"
                  onClick={() => {
                    setSelectedLogId(log.id);
                    setLogTab('output');
                  }}
                  className={cn(
                    'flex w-full flex-wrap items-center gap-2 rounded-md border-b border-border/60 px-2 py-2.5 text-left transition-colors hover:bg-accent',
                    activeLog && 'bg-accent',
                  )}
                >
                  <StatusBadge status={log.status} />
                  <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                    {fmtCompact(log.started_at)} → {fmtCompact(log.finished_at)}
                  </span>
                  <span className="ml-auto shrink-0 font-mono text-[11px] text-muted-foreground tabular-nums">
                    {fmtDuration(log.started_at, log.finished_at)}
                  </span>
                  {log.error && (
                    <span className="w-full truncate text-xs text-destructive" title={log.error}>{log.error}</span>
                  )}
                </button>
              );
            })}
          </div>
        )}
      </TabsContent>
    </Tabs>
  );
}

export function TaskInspector({
  task,
  open,
  pinned,
  isChildrenView,
  parentChildrenStats,
  parentId,
  terminalRef,
  onViewChildren,
  onEdit,
  onClose,
  onDeleted,
}: {
  task: SyncTask | null;
  open: boolean;
  pinned: boolean;
  isChildrenView: boolean;
  parentChildrenStats: SyncTask['children_stats'];
  parentId: string;
  terminalRef: RefObject<HTMLDivElement | null>;
  onViewChildren: (id: number) => void;
  onEdit: (task: SyncTask) => void;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const runMutation = useRunTask();
  const cancelMutation = useCancelTask();
  const pauseMutation = usePauseTask();
  const resumeMutation = useResumeTask();
  const deleteMutation = useDeleteTask();
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [maximized, setMaximized] = useState(false);
  const [confirmation, setConfirmation] = useState<{ type: 'cancel' | 'delete'; task: SyncTask } | null>(null);

  useEffect(() => {
    if (!open) setMaximized(false);
  }, [open]);

  function isBusy(key: string) {
    return !!busy[key];
  }

  async function act(key: string, fn: () => Promise<unknown>): Promise<unknown> {
    setBusy((previous) => ({ ...previous, [key]: true }));
    try {
      return await fn();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '操作失败');
      return undefined;
    } finally {
      setBusy((previous) => ({ ...previous, [key]: false }));
    }
  }

  async function handleRun(taskToRun: SyncTask, forceFull = false) {
    const result = await act(`run-${taskToRun.id}`, () => runMutation.mutateAsync({ id: taskToRun.id, forceFull }));
    if (result) toast.success(forceFull ? '全量重跑已入队' : '同步已入队');
  }

  async function handlePause(taskToPause: SyncTask) {
    const result = await act(`pause-${taskToPause.id}`, () => pauseMutation.mutateAsync(taskToPause.id));
    if (result) toast.success('已暂停');
  }

  async function handleResume(taskToResume: SyncTask) {
    const result = await act(`resume-${taskToResume.id}`, () => resumeMutation.mutateAsync(taskToResume.id));
    if (result) toast.success('已恢复');
  }

  async function performConfirmation() {
    if (!confirmation) return;
    const { type, task: targetTask } = confirmation;
    if (type === 'cancel') {
      const result = await act(`cancel-${targetTask.id}`, () => cancelMutation.mutateAsync(targetTask.id));
      if (result) {
        toast.success(`任务 #${targetTask.id} 已取消`);
        setConfirmation(null);
      }
      return;
    }

    const result = await act(`delete-${targetTask.id}`, () => deleteMutation.mutateAsync(targetTask.id));
    if (result) {
      toast.success(`任务 #${targetTask.id} 已删除`);
      setConfirmation(null);
      onDeleted();
    }
  }

  async function handleCopyRoute() {
    if (!task) return;
    try {
      await copyText(dst);
      toast.success('目标镜像地址已复制');
    } catch {
      toast.error('复制失败，请检查浏览器剪贴板权限');
    }
  }

  const isRepoParent = !!task && task.task_type === 'repo' && !task.parent_id;
  const canRun =
    !!task &&
    task.status !== 'paused' &&
    !(task.status === 'completed' && task.task_type === 'once') &&
    !['running', 'queued'].includes(task.last_status);
  const name = task ? (task.source_repo || task.source_image || '').split('/').pop() || `任务 #${task.id}` : '';
  const src = task ? (task.source_repo || task.source_image || '—') : '';
  const dst = task ? (task.target_repo || task.target_image || '—') : '';
  const confirmBusy = confirmation ? isBusy(`${confirmation.type}-${confirmation.task.id}`) : false;

  return (
    <>
      <aside
        data-state={open ? 'open' : 'closed'}
        data-maximized={maximized}
        data-slot="task-drawer"
        aria-label="任务检查器"
        aria-hidden={!open}
        inert={!open}
        className={cn(
          'fixed inset-y-0 right-0 z-40 flex min-h-0 w-full flex-col border-l bg-card shadow-2xl transition-[transform,width]',
          open ? 'translate-x-0 duration-[250ms]' : 'pointer-events-none translate-x-full duration-150',
          maximized ? 'sm:w-[min(85vw,1100px)]' : 'sm:w-[560px]',
        )}
      >
        {!task ? (
          <div className="flex flex-1 items-center justify-center px-6 text-center text-muted-foreground">
            {isChildrenView ? '选择子任务查看详情' : '选择任务查看详情'}
          </div>
        ) : (
          <>
            <div className="border-b px-4 pb-3 pt-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                {task.status === 'paused' ? <StatusBadge status="paused" /> : task.last_status ? <StatusBadge status={task.last_status} /> : null}
                <span className="font-mono tabular-nums">#{task.id}</span>
                <span className="truncate">· {name}</span>
                <span className="ml-auto flex shrink-0 items-center gap-1">
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    title={maximized ? '还原宽度' : '最大化抽屉'}
                    aria-label={maximized ? '还原抽屉宽度' : '最大化抽屉'}
                    onClick={() => setMaximized((value) => !value)}
                  >
                    {maximized ? <Minimize2Icon /> : <Maximize2Icon />}
                  </Button>
                  {pinned && (
                    <Button variant="ghost" size="icon-xs" title="关闭检查器" aria-label="关闭检查器" onClick={onClose}>
                      <XIcon />
                    </Button>
                  )}
                  <TaskTypeBadge taskType={task.task_type} isChild={!!task.parent_id} variant="tag" />
                </span>
              </div>
              <div className="mt-2 flex items-start gap-1.5 rounded-md bg-muted/50 px-2.5 py-2 font-mono text-[11px] leading-5 text-muted-foreground">
                <div className="min-w-0 flex-1 break-all">
                  <div><span className="font-sans">源</span> {src}</div>
                  <div><span className="font-sans">目标</span> {dst}</div>
                </div>
                <Button variant="ghost" size="icon-xs" aria-label="复制目标镜像地址" title="复制目标镜像地址" onClick={() => void handleCopyRoute()}>
                  <CopyIcon />
                </Button>
              </div>
            </div>

            <div className="border-b px-4 py-3">
              <MetaRows task={task} />
              {isChildrenView && (
                <div className="mt-2 border-t border-border pt-2">
                  <ParentStatsRows parentId={parentId} childrenStats={parentChildrenStats} />
                </div>
              )}
            </div>

            <InspectorLogs
              taskId={task.id}
              containerRef={terminalRef}
              maximized={maximized}
              active={open}
              taskActive={['queued', 'running'].includes(task.last_status)}
            />

            <div className="flex flex-wrap gap-2 border-t bg-background/50 px-4 py-3">
              {canRun && (
                <Button size="sm" className="min-w-16 flex-1" title="执行同步" disabled={isBusy(`run-${task.id}`)} onClick={() => void handleRun(task)}>运行</Button>
              )}
              {(task.last_status === 'running' || task.last_status === 'queued') && (
                <Button variant="outline" size="sm" className="min-w-16 flex-1" title="取消" disabled={isBusy(`cancel-${task.id}`)} onClick={() => setConfirmation({ type: 'cancel', task })}>取消</Button>
              )}
              {task.status === 'active' && task.task_type !== 'once' && (
                <Button variant="outline" size="sm" className="min-w-16 flex-1" title="暂停" disabled={isBusy(`pause-${task.id}`)} onClick={() => void handlePause(task)}>暂停</Button>
              )}
              {task.status === 'paused' && (
                <Button variant="outline" size="sm" className="min-w-16 flex-1" title="恢复" disabled={isBusy(`resume-${task.id}`)} onClick={() => void handleResume(task)}>恢复</Button>
              )}
              {isRepoParent && (
                <>
                  <Button variant="outline" size="sm" className="min-w-16 flex-1" title="强制全量重跑" disabled={isBusy(`run-${task.id}`)} onClick={() => void handleRun(task, true)}>强制全量</Button>
                  <Button variant="outline" size="sm" className="min-w-16 flex-1" title="进入子任务视图" onClick={() => onViewChildren(task.id)}>子任务视图</Button>
                </>
              )}
              <Button variant="outline" size="sm" className="min-w-16 flex-1" title="编辑" onClick={() => onEdit(task)}>编辑</Button>
              <Button variant="outline" size="sm" className="min-w-16 flex-1 text-destructive hover:text-destructive" title="删除" disabled={isBusy(`delete-${task.id}`)} onClick={() => setConfirmation({ type: 'delete', task })}>删除</Button>
            </div>
          </>
        )}
      </aside>

      <ConfirmDialog
        open={!!confirmation}
        title={confirmation?.type === 'delete' ? `删除任务 #${confirmation.task.id}？` : `取消任务 #${confirmation?.task.id}？`}
        description={
          confirmation?.type === 'delete'
            ? `任务及其执行日志将被永久删除。${confirmation.task.task_type === 'repo' && !confirmation.task.parent_id ? '全部子任务也会级联取消并删除。' : ''}此操作不可撤销。`
            : '正在运行的同步及其 skopeo 子进程会被终止；排队任务会从队列移除。'
        }
        confirmLabel={confirmation?.type === 'delete' ? '确认删除' : '确认取消任务'}
        destructive={confirmation?.type === 'delete'}
        pending={confirmBusy}
        onConfirm={() => void performConfirmation()}
        onOpenChange={(next) => {
          if (!next) setConfirmation(null);
        }}
      />
    </>
  );
}

function MetaRow({ k, v, dim, mono }: { k: string; v: React.ReactNode; dim?: boolean; mono?: boolean }) {
  return (
    <>
      <span className="text-xs text-muted-foreground">{k}</span>
      <span className={cn('break-words text-xs', mono && 'font-mono tabular-nums', dim ? 'text-muted-foreground' : 'text-foreground')}>{v}</span>
    </>
  );
}

function MetaRows({ task }: { task: SyncTask }) {
  const [cronDesc, setCronDesc] = useState<string | null>(null);
  const schedule = task.schedule?.trim() ?? '';

  useEffect(() => {
    if (!schedule) {
      setCronDesc(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const response = await apiClient.describeCron(schedule);
        setCronDesc(response.description);
      } catch {
        setCronDesc(null);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [schedule]);

  const children = task.children_stats;

  return (
    <div className="grid grid-cols-[64px_minmax(0,1fr)] items-baseline gap-x-3 gap-y-2">
      <MetaRow k="调度" mono={!!schedule} v={schedule ? (cronDesc ? `${schedule} · ${cronDesc}` : schedule) : '—'} />
      <MetaRow k="标签过滤" mono={!!task.tag_filter} v={task.tag_filter || '—'} />
      <MetaRow k="TLS" dim v={`源 ${task.src_tls_verify ? '校验' : '跳过'} · 目标 ${task.dest_tls_verify ? '校验' : '跳过'}`} />
      <MetaRow
        k="子任务"
        mono={!!children}
        v={task.task_type === 'repo' && !task.parent_id ? children ? `${children.total} 个 · ${children.success} 成功 / ${children.failed} 失败` : '—' : '—'}
      />
      {task.sync_progress && (
        <>
          <MetaRow
            k="层数/大小"
            mono
            v={`${task.sync_progress.layers_done}/${task.sync_progress.layers_total} 层 · ${formatBytes(task.sync_progress.size_bytes)}`}
          />
          {task.sync_progress.architectures.length > 0 && (
            <MetaRow
              k="架构"
              dim
              v={task.sync_progress.architectures.map((arch) => arch.replace(/^linux\//, '')).join(' · ')}
            />
          )}
        </>
      )}
      <MetaRow k="本次开始" mono v={fmtCompact(task.last_run_time)} />
    </div>
  );
}

function ParentStatsRows({
  parentId,
  childrenStats,
}: {
  parentId: string;
  childrenStats: SyncTask['children_stats'];
}) {
  const children = childrenStats;
  return (
    <div className="grid grid-cols-[64px_minmax(0,1fr)] items-baseline gap-x-3 gap-y-2">
      <MetaRow k="父任务" mono v={`#${parentId}`} />
      <MetaRow
        k="子任务"
        mono={!!children}
        v={children ? `${children.total} 个 · ${children.running} 执行中 / ${children.queued} 排队 / ${children.success} 成功 / ${children.failed} 失败` : '—'}
      />
    </div>
  );
}
