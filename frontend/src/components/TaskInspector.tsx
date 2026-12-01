/**
 * 检查器抽屉（C2 · 右侧滑入）：
 * 头部（状态点+ID+名称+类型签 + 最大化/还原 + 关闭）→ 元数据表（调度[cron 描述]/
 * 标签过滤/TLS/子任务/本次开始）→ Tabs「执行输出｜最近执行」（终端独占高度：
 * running=实时 SSE（/logs/stream + 5s /logs 兜底）；历史=持久化 output + 状态小结行）
 * → 操作行（既有 mutations）。无层传输进度：后端无逐层数据，终端即承载该信息。
 */

import { useEffect, useRef, useState, type RefObject } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { CheckIcon, CopyIcon, Maximize2Icon, Minimize2Icon, XIcon } from 'lucide-react';

import { apiClient } from '@/api/client';
import { Button } from '@/components/ui/button';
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
import { fmtCompact, fmtDuration } from '@/lib/format';
import { cn } from '@/lib/utils';
import { StatusBadge, TaskTypeBadge } from '@/components/StatusBadge';
import type { SyncLog, SyncTask } from '@/types';

const BASE_URL = import.meta.env.VITE_API_URL || '/api';

/** 保留旧行为：运行中条目排最前，其余按开始时间倒序。 */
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
};

/**
 * 双 Tab 日志区：
 * - 「执行输出」（默认）：选中"运行中"条目 → 实时 SSE；历史条目（默认最近一次）→
 *   该次执行的持久化 output（只读，附状态小结行）
 * - 「最近执行」：≤10 条历史（状态点/时间/耗时/error 截断）；点击 → 自动切到执行输出
 */
function InspectorLogs({
  taskId,
  containerRef,
  maximized,
}: {
  taskId: number;
  containerRef: RefObject<HTMLDivElement | null>;
  maximized: boolean;
}) {
  const queryClient = useQueryClient();
  const logsQuery = useTaskLogs(taskId);
  const logs = logsQuery.data ?? [];
  const sortedLogs = sortLogs(logs);
  const [logTab, setLogTab] = useState<'output' | 'recent'>('output');
  const [selectedLogId, setSelectedLogId] = useState<number | null>(null);
  const [liveOutput, setLiveOutput] = useState<string[]>([]);
  const [isDone, setIsDone] = useState(false);
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // 选中条目：null = 最近一次；切任务时重置
  useEffect(() => {
    setSelectedLogId(null);
    setLogTab('output');
  }, [taskId]);
  const selectedLog =
    sortedLogs.find((l) => l.id === selectedLogId) ?? sortedLogs[0] ?? null;
  const liveMode = selectedLog?.status === 'running';

  // SSE：连接实时日志流
  useEffect(() => {
    const es = new EventSource(`${BASE_URL}/tasks/${taskId}/logs/stream`);
    setLiveOutput([]);
    setIsDone(false);

    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as { line?: string; done?: boolean };
        if (data.done) {
          es.close();
          setIsDone(true);
          queryClient.invalidateQueries({ queryKey: taskKeys.logs(taskId) });
        } else {
          setLiveOutput((prev) => [...prev, data.line ?? '']);
        }
      } catch {
        // 忽略无法解析的事件
      }
    };

    es.onerror = () => {
      es.close();
      setIsDone(true);
    };

    return () => {
      es.close();
    };
  }, [taskId, queryClient]);

  // 自动滚动到底部
  const scrollRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [liveOutput, selectedLogId, logTab]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  async function handleCopy(text: string) {
    try {
      await copyText(text);
      setCopied(true);
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => setCopied(false), 1500);
    } catch {
      // 环境不支持复制（非 HTTPS / 非 localhost）
    }
  }

  const hasLive = liveOutput.length > 0;
  const liveLines = hasLive
    ? liveOutput
    : selectedLog?.output
      ? selectedLog.output.split('\n')
      : [];
  const historyLines = selectedLog?.output ? selectedLog.output.split('\n') : [];
  const lines = liveMode ? liveLines : historyLines;
  const copyValue = liveMode
    ? hasLive
      ? liveOutput.join('\n')
      : (selectedLog?.output ?? '')
    : (selectedLog?.output ?? '');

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
      onValueChange={(v) => setLogTab(v as 'output' | 'recent')}
      className="flex min-h-0 flex-1 flex-col px-4 pb-3 pt-2"
    >
      <TabsList className="shrink-0">
        <TabsTrigger value="output" className="flex-1">
          执行输出
        </TabsTrigger>
        <TabsTrigger value="recent" className="flex-1">
          最近执行
          {sortedLogs.length > 0 && (
            <span
              className={cn(
                'ml-1.5 font-mono text-[11px] tabular-nums',
                logTab === 'recent' ? 'text-foreground/80' : 'text-muted-foreground',
              )}
            >
              {sortedLogs.length}
            </span>
          )}
        </TabsTrigger>
      </TabsList>

      {/* 执行输出：终端独占剩余全部高度 */}
      <TabsContent value="output" className="mt-2 flex min-h-0 flex-1 flex-col">
        <div className="mb-2 flex shrink-0 items-center text-[11.5px] font-semibold tracking-[0.06em] text-muted-foreground">
          {liveMode ? '实时输出' : '执行输出'}
          <span className="ml-auto flex items-center gap-2 font-normal">
            <span className="font-mono">skopeo</span>
            {copyValue && (
              <Button
                variant="outline"
                size="xs"
                title="复制输出"
                onClick={() => handleCopy(copyValue)}
              >
                {copied ? <CheckIcon /> : <CopyIcon />}
                {copied ? '已复制' : '复制'}
              </Button>
            )}
          </span>
        </div>
        <div
          ref={containerRef}
          tabIndex={-1}
          aria-label="实时输出终端"
          className={cn(
            'min-h-32 flex-1 overflow-y-auto rounded-md border bg-[#0a0b0e] p-2.5 font-mono text-[13px] leading-[1.75] text-[#c9d2e0] outline-none focus-visible:ring-2 focus-visible:ring-ring/50',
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
            <span className="text-[#79818f]">
              {liveMode ? '等待输出...' : '暂无输出'}
            </span>
          ) : (
            <>
              {lines.map((line, i) => (
                <div
                  key={i}
                  className={cn(
                    maximized ? 'whitespace-pre' : 'break-all whitespace-pre-wrap',
                  )}
                >
                  {line}
                </div>
              ))}
              {liveMode && !isDone && hasLive && (
                <span aria-hidden className="ml-0.5 inline-block h-3.5 w-1.5 bg-primary align-text-bottom" />
              )}
              {liveMode && isDone && hasLive && (
                <div className="mt-1.5 border-t border-border pt-1 font-semibold text-success">
                  同步完成
                </div>
              )}
              {!liveMode && selectedLog && (
                <div
                  className={cn(
                    'mt-1.5 border-t border-border pt-1 font-semibold',
                    summaryColor,
                  )}
                >
                  {(STATUS_SUMMARY[selectedLog.status] ?? selectedLog.status) +
                    (summaryMeta ? ` · ${summaryMeta}` : '')}
                </div>
              )}
            </>
          )}
        </div>
      </TabsContent>

      {/* 最近执行：≤10 条，点击 → 切到执行输出 Tab */}
      <TabsContent value="recent" className="mt-2 min-h-0 flex-1 overflow-y-auto">
        {sortedLogs.length === 0 ? (
          <p className="py-8 text-center text-xs text-muted-foreground">暂无执行记录</p>
        ) : (
          <div className="flex flex-col">
            {sortedLogs.slice(0, 10).map((log) => {
              const active = selectedLog?.id === log.id;
              return (
                <button
                  key={log.id}
                  type="button"
                  onClick={() => {
                    setSelectedLogId(log.id);
                    setLogTab('output');
                  }}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-sm border-b border-border/60 px-1 py-2 text-left transition-colors hover:bg-accent',
                    active && 'bg-accent',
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
                    <span
                      className="min-w-0 flex-1 truncate text-right text-[11px] text-destructive"
                      title={log.error}
                    >
                      {log.error}
                    </span>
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
}: {
  task: SyncTask | null;
  /** 抽屉开合状态（显式动作：点击行 / enter 打开；× / esc / 点外部关闭） */
  open: boolean;
  /** 钉住：显示关闭按钮，Esc/点外部关闭，j/k 跟随 */
  pinned: boolean;
  isChildrenView: boolean;
  parentChildrenStats: SyncTask['children_stats'];
  parentId: string;
  terminalRef: RefObject<HTMLDivElement | null>;
  onViewChildren: (id: number) => void;
  onEdit: (task: SyncTask) => void;
  onClose: () => void;
}) {
  const runMutation = useRunTask();
  const cancelMutation = useCancelTask();
  const pauseMutation = usePauseTask();
  const resumeMutation = useResumeTask();
  const deleteMutation = useDeleteTask();
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  // 最大化：仅组件内状态，关抽屉时重置
  const [maximized, setMaximized] = useState(false);
  useEffect(() => {
    if (!open) setMaximized(false);
  }, [open]);

  function isBusy(key: string) {
    return !!busy[key];
  }

  async function act(key: string, fn: () => Promise<unknown>): Promise<unknown> {
    setBusy((prev) => ({ ...prev, [key]: true }));
    try {
      return await fn();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败');
      return undefined;
    } finally {
      setBusy((prev) => ({ ...prev, [key]: false }));
    }
  }

  async function handleRun(task: SyncTask, forceFull = false) {
    const res = await act(`run-${task.id}`, () =>
      runMutation.mutateAsync({ id: task.id, forceFull }),
    );
    if (res) toast.success(forceFull ? '全量重跑已开始' : '同步已开始');
  }

  async function handleCancel(task: SyncTask) {
    if (!confirm(`确定取消任务 #${task.id}？正在执行的同步会被终止。`)) return;
    const res = await act(`cancel-${task.id}`, () => cancelMutation.mutateAsync(task.id));
    if (res) toast.success(`任务 #${task.id} 已取消`);
  }

  async function handlePause(task: SyncTask) {
    const res = await act(`pause-${task.id}`, () => pauseMutation.mutateAsync(task.id));
    if (res) toast.success('已暂停');
  }

  async function handleResume(task: SyncTask) {
    const res = await act(`resume-${task.id}`, () => resumeMutation.mutateAsync(task.id));
    if (res) toast.success('已恢复');
  }

  async function handleDelete(task: SyncTask) {
    if (!confirm(`确定删除任务 #${task.id}？此操作不可撤销。`)) return;
    const res = await act(`delete-${task.id}`, () => deleteMutation.mutateAsync(task.id));
    if (res) toast.success(`任务 #${task.id} 已删除`);
  }

  const isRepoParent = !!task && task.task_type === 'repo' && !task.parent_id;
  const canRun =
    !!task &&
    task.status !== 'paused' &&
    !(task.status === 'completed' && task.task_type === 'once') &&
    !['running', 'queued'].includes(task.last_status);
  const name = task
    ? (task.source_repo || task.source_image || '').split('/').pop() || `任务 #${task.id}`
    : '';
  const src = task ? (task.source_repo || task.source_image || '—') : '';
  const dst = task ? (task.target_repo || task.target_image || '—') : '';

  return (
    <aside
      data-state={open ? 'open' : 'closed'}
      data-maximized={maximized}
      data-slot="task-drawer"
      aria-label="任务检查器"
      aria-hidden={!open}
      inert={!open}
      className={cn(
        'fixed right-0 bottom-0 top-[52px] z-30 flex w-full min-h-0 flex-col border-l bg-card transition-[transform,width]',
        open
          ? 'translate-x-0 duration-[250ms]'
          : 'pointer-events-none translate-x-full duration-150',
        maximized ? 'sm:w-[min(85vw,1100px)]' : 'sm:w-[560px]',
      )}
    >
      {!task ? (
        <div className="flex flex-1 items-center justify-center px-6 text-center text-muted-foreground">
          {isChildrenView ? '选择左侧子任务查看详情' : '选择左侧任务查看详情'}
        </div>
      ) : (
        <>
          {/* 头部：状态 + 名称 + 最大化/还原 + 关闭（钉住时）+ 类型签 */}
          <div className="border-b px-4 pb-3 pt-4">
            <div className="flex items-center gap-2 text-sm font-semibold">
              {task.status === 'paused' ? (
                <StatusBadge status="paused" />
              ) : task.last_status ? (
                <StatusBadge status={task.last_status} />
              ) : null}
              <span className="font-mono tabular-nums">#{task.id}</span>
              <span className="truncate">· {name}</span>
              <span className="ml-auto flex shrink-0 items-center gap-1">
                <Button
                  variant="ghost"
                  size="icon-xs"
                  title={maximized ? '还原宽度' : '最大化抽屉'}
                  aria-label={maximized ? '还原抽屉宽度' : '最大化抽屉'}
                  onClick={() => setMaximized((m) => !m)}
                >
                  {maximized ? <Minimize2Icon /> : <Maximize2Icon />}
                </Button>
                {pinned && (
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    title="关闭检查器"
                    aria-label="关闭检查器"
                    onClick={onClose}
                  >
                    <XIcon />
                  </Button>
                )}
                <TaskTypeBadge taskType={task.task_type} isChild={!!task.parent_id} variant="tag" />
              </span>
            </div>
            <div className="mt-1 truncate font-mono text-xs text-muted-foreground">
              {src} → {dst}
            </div>
          </div>

          {/* 元数据表 */}
          <div className="border-b px-4 py-3">
            <MetaRows task={task} />
            {isChildrenView && (
              <div className="mt-2 border-t border-border pt-2">
                <ParentStatsRows
                  parentId={parentId}
                  childrenStats={parentChildrenStats}
                />
              </div>
            )}
          </div>

          {/* 最近执行 + 终端（Tabs：执行输出｜最近执行） */}
          <InspectorLogs taskId={task.id} containerRef={terminalRef} maximized={maximized} />

          {/* 操作行 */}
          <div className="flex flex-wrap gap-2 border-t px-4 py-3">
            {canRun && (
              <Button
                size="sm"
                className="min-w-16 flex-1"
                title="执行同步"
                disabled={isBusy(`run-${task.id}`)}
                onClick={() => handleRun(task)}
              >
                运行
              </Button>
            )}
            {(task.last_status === 'running' || task.last_status === 'queued') && (
              <Button
                variant="outline"
                size="sm"
                className="min-w-16 flex-1"
                title="取消"
                disabled={isBusy(`cancel-${task.id}`)}
                onClick={() => handleCancel(task)}
              >
                取消
              </Button>
            )}
            {task.status === 'active' && task.task_type !== 'once' && (
              <Button
                variant="outline"
                size="sm"
                className="min-w-16 flex-1"
                title="暂停"
                disabled={isBusy(`pause-${task.id}`)}
                onClick={() => handlePause(task)}
              >
                暂停
              </Button>
            )}
            {task.status === 'paused' && (
              <Button
                size="sm"
                className="min-w-16 flex-1"
                title="恢复"
                disabled={isBusy(`resume-${task.id}`)}
                onClick={() => handleResume(task)}
              >
                恢复
              </Button>
            )}
            {isRepoParent && (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  className="min-w-16 flex-1"
                  title="强制全量重跑（忽略增量，重新同步所有标签）"
                  disabled={isBusy(`run-${task.id}`)}
                  onClick={() => handleRun(task, true)}
                >
                  强制全量
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  className="min-w-16 flex-1"
                  title="进入子任务视图"
                  onClick={() => onViewChildren(task.id)}
                >
                  子任务视图
                </Button>
              </>
            )}
            <Button
              variant="outline"
              size="sm"
              className="min-w-16 flex-1"
              title="编辑"
              onClick={() => onEdit(task)}
            >
              编辑
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="min-w-16 flex-1"
              title="删除"
              disabled={isBusy(`delete-${task.id}`)}
              onClick={() => handleDelete(task)}
            >
              删除
            </Button>
          </div>
        </>
      )}
    </aside>
  );
}

function MetaRow({ k, v, dim, mono }: { k: string; v: React.ReactNode; dim?: boolean; mono?: boolean }) {
  return (
    <>
      <span className="text-xs text-muted-foreground">{k}</span>
      <span
        className={cn(
          'truncate text-xs',
          mono && 'font-mono tabular-nums',
          dim ? 'text-muted-foreground' : 'text-foreground',
        )}
      >
        {v}
      </span>
    </>
  );
}

/** 元数据表：调度（cron 防抖描述）/ 标签过滤 / TLS / 子任务 / 本次开始 */
function MetaRows({ task }: { task: SyncTask }) {
  const [cronDesc, setCronDesc] = useState<string | null>(null);
  const schedule = task.schedule?.trim() ?? '';

  // cron 描述（防抖 300ms，走 /api/tasks/cron/describe）
  useEffect(() => {
    if (!schedule) {
      setCronDesc(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = await apiClient.describeCron(schedule);
        setCronDesc(res.description);
      } catch {
        setCronDesc(null);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [schedule]);

  const cs = task.children_stats;

  return (
    <div className="grid grid-cols-[64px_minmax(0,1fr)] items-baseline gap-x-3 gap-y-2">
      <MetaRow
        k="调度"
        mono={!!schedule}
        v={schedule ? (cronDesc ? `${schedule} · ${cronDesc}` : schedule) : '—'}
      />
      <MetaRow k="标签过滤" mono={!!task.tag_filter} v={task.tag_filter || '—'} />
      <MetaRow
        k="TLS"
        dim
        v={`源 ${task.src_tls_verify ? '校验' : '跳过'} · 目标 ${task.dest_tls_verify ? '校验' : '跳过'}`}
      />
      <MetaRow
        k="子任务"
        mono={!!cs}
        v={
          task.task_type === 'repo' && !task.parent_id
            ? cs
              ? `${cs.total} 个 · ${cs.success} 成功 / ${cs.failed} 失败`
              : '—'
            : '—'
        }
      />
      <MetaRow k="本次开始" mono v={fmtCompact(task.last_run_time)} />
    </div>
  );
}

/** 子任务视图：父任务 children_stats 汇总 */
function ParentStatsRows({
  parentId,
  childrenStats,
}: {
  parentId: string;
  childrenStats: SyncTask['children_stats'];
}) {
  const cs = childrenStats;
  return (
    <div className="grid grid-cols-[64px_minmax(0,1fr)] items-baseline gap-x-3 gap-y-2">
      <MetaRow k="父任务" mono v={`#${parentId}`} />
      <MetaRow
        k="子任务"
        mono={!!cs}
        v={
          cs
            ? `${cs.total} 个 · ${cs.running} 执行中 / ${cs.queued} 排队 / ${cs.success} 成功 / ${cs.failed} 失败`
            : '—'
        }
      />
    </div>
  );
}
