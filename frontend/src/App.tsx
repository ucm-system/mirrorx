import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';

import { AppFooter } from '@/components/AppFooter';
import { CommandBar } from '@/components/CommandBar';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Live2dPet } from '@/components/Live2dPet';
import { StatsLine } from '@/components/StatsLine';
import { TaskFormDialog } from '@/components/TaskFormDialog';
import { TaskInspector } from '@/components/TaskInspector';
import { TaskLedger, type LedgerTab } from '@/components/TaskLedger';
import {
  useBatchCancel,
  useBatchDelete,
  useBatchRun,
  useCancelAllChildren,
  useDeleteAllChildren,
  useHealth,
  useRunTask,
  useStats,
  useTask,
  useTasks,
} from '@/hooks/useTasks';
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import type { BatchActionResponse, SyncTask, TaskFilters } from '@/types';

export default function App() {
  // 看板娘偏好（页脚 🐟 按钮 / Shift+L 切换；写入 localStorage 持久化）
  const [live2dOn, setLive2dOn] = useState(() => localStorage.getItem('mirrorx-live2d') !== '0');
  const toggleLive2d = useCallback(() => {
    setLive2dOn((value) => {
      const next = !value;
      localStorage.setItem('mirrorx-live2d', next ? '1' : '0');
      return next;
    });
  }, []);
  const [filters, setFilters] = useState<TaskFilters>({
    search: '',
    result: '',
    taskType: '',
    parentId: '',
  });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [editTask, setEditTask] = useState<SyncTask | null>(null);
  const [pending, setPending] = useState<{
    batch?: boolean;
    children?: boolean;
  }>({});
  const [confirmation, setConfirmation] = useState<{
    title: string;
    description: string;
    confirmLabel: string;
    destructive?: boolean;
    action: () => Promise<void>;
  } | null>(null);
  const [confirmPending, setConfirmPending] = useState(false);

  // ── 抽屉模型：仅显式动作开合（点击行 / enter 打开；× / esc 关闭）──
  const [pinned, setPinned] = useState(false);

  const searchRef = useRef<HTMLInputElement | null>(null);
  const terminalRef = useRef<HTMLDivElement | null>(null);
  const entrancePlayedRef = useRef(false);
  const lastSuccessfulListsRef = useRef(new Map<string, { items: SyncTask[]; total: number }>());

  // 搜索 300ms 防抖；其余过滤条件即时生效
  const debouncedSearch = useDebouncedValue(filters.search, 300);

  const isChildrenView = !!filters.parentId;
  const parentId = filters.parentId ? Number(filters.parentId) : undefined;
  const listParams = useMemo(
    () => ({
      skip: (page - 1) * pageSize,
      limit: pageSize,
      search: debouncedSearch || undefined,
      last_status: filters.result || undefined,
      task_type: filters.taskType || undefined,
      parent_id: parentId,
    }),
    [page, pageSize, debouncedSearch, filters.result, filters.taskType, parentId],
  );

  const statsQuery = useStats();
  const hasGlobalActiveWork = Boolean(
    statsQuery.data && (statsQuery.data.running > 0 || statsQuery.data.queued > 0),
  );
  const tasksQuery = useTasks(listParams, hasGlobalActiveWork);
  const healthQuery = useHealth();

  const listCacheKey = JSON.stringify(listParams);
  const staleList = tasksQuery.error ? lastSuccessfulListsRef.current.get(listCacheKey) : undefined;
  const tasks = tasksQuery.data?.items ?? staleList?.items ?? [];
  const total = tasksQuery.data?.total ?? staleList?.total ?? 0;
  const loading = tasksQuery.isLoading;
  const pageLoading = tasksQuery.isFetching && !tasksQuery.isLoading;
  const error = tasksQuery.error
    ? tasksQuery.error instanceof Error
      ? tasksQuery.error.message
      : '加载任务列表失败'
    : null;

  useEffect(() => {
    if (tasksQuery.isSuccess && !tasksQuery.isPlaceholderData && tasksQuery.data) {
      const cache = lastSuccessfulListsRef.current;
      if (!cache.has(listCacheKey) && cache.size >= 20) {
        const oldestKey = cache.keys().next().value;
        if (oldestKey !== undefined) cache.delete(oldestKey);
      }
      cache.set(listCacheKey, {
        items: tasksQuery.data.items,
        total: tasksQuery.data.total,
      });
    }
  }, [tasksQuery.isSuccess, tasksQuery.isPlaceholderData, tasksQuery.data, listCacheKey]);

  const selectedTask = tasks.find((t) => t.id === selectedTaskId) ?? null;
  // 子任务视图的检查器/计数条切父任务 children_stats 模式（详情接口为 repo 父任务附带）
  const parentDetailQuery = useTask(
    isChildrenView ? parentId ?? null : null,
    isChildrenView && tasks.some((task) => ['queued', 'running'].includes(task.last_status)),
  );
  const parentStats = parentDetailQuery.data?.children_stats ?? null;

  // ── 抽屉内容：跟随选中行；关闭动画期间保留最后内容避免空白 ──────
  const lastDrawerTaskRef = useRef<SyncTask | null>(null);
  useEffect(() => {
    if (selectedTask) lastDrawerTaskRef.current = selectedTask;
  }, [selectedTask]);
  const drawerTask = selectedTask ?? lastDrawerTaskRef.current;
  const drawerOpen = pinned;

  // ── 选中模型：至少 1 行选中，默认首行 ────────────────────────
  useEffect(() => {
    if (tasks.length === 0) {
      if (selectedTaskId !== null) setSelectedTaskId(null);
      return;
    }
    if (selectedTaskId === null || !tasks.some((t) => t.id === selectedTaskId)) {
      setSelectedTaskId(tasks[0].id);
    }
  }, [tasks, selectedTaskId]);

  // 过滤器/翻页变化时清空批量选中（避免跨页幽灵选中）
  useEffect(() => {
    setSelectedIds(new Set());
  }, [filters, page, pageSize]);

  // 删除最后一页全部后自动回退到有效页
  useEffect(() => {
    if (tasksQuery.isSuccess && tasks.length === 0 && page > 1 && total > 0) {
      setPage(Math.max(1, Math.ceil(total / pageSize)));
    }
  }, [tasksQuery.isSuccess, tasks.length, page, total, pageSize]);

  // 首次进入：列表行 30ms 错开淡入（仅首次，StrictMode 不重播）
  const [entrance, setEntrance] = useState(false);
  useEffect(() => {
    if (!loading && !entrancePlayedRef.current) {
      entrancePlayedRef.current = true;
      setEntrance(true);
      const timer = setTimeout(() => setEntrance(false), 450);
      return () => clearTimeout(timer);
    }
  }, [loading]);

  function handleFilterChange(next: TaskFilters) {
    setFilters(next);
    setPage(1);
  }

  function handleTabChange(tab: LedgerTab) {
    handleFilterChange({
      ...filters,
      result: tab === 'running' ? 'running' : tab === 'failed' ? 'failed' : '',
      taskType: tab === 'repo' ? 'repo' : tab === 'scheduled' ? 'scheduled' : '',
    });
  }

  const activeTab: LedgerTab =
    filters.result === 'running'
      ? 'running'
      : filters.result === 'failed'
        ? 'failed'
        : filters.taskType === 'repo'
          ? 'repo'
          : filters.taskType === 'scheduled'
            ? 'scheduled'
            : 'all';

  function toggleSelect(id: number) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleSelectAll() {
    const allSelected = tasks.length > 0 && tasks.every((task) => selectedIds.has(task.id));
    setSelectedIds(allSelected ? new Set() : new Set(tasks.map((task) => task.id)));
  }

  // ── 键盘：⌘K 聚焦搜索；j/k 或 ↑↓ 移动选中（抽屉开着则内容跟随，
  // 关着只移动不打开）；enter 打开抽屉/聚焦输出；esc 关闭抽屉 ──────
  const moveSelection = useCallback(
    (delta: number) => {
      if (tasks.length === 0) return;
      const index = tasks.findIndex((t) => t.id === selectedTaskId);
      const next = Math.min(tasks.length - 1, Math.max(0, (index === -1 ? 0 : index) + delta));
      const nextId = tasks[next].id;
      setSelectedTaskId(nextId);
      requestAnimationFrame(() => {
        document.querySelector(`[data-task-id="${nextId}"]`)?.scrollIntoView({ block: 'nearest' });
      });
    },
    [tasks, selectedTaskId],
  );

  const closeDrawer = useCallback(() => setPinned(false), []);

  // 点外部关闭（非模态组合：列表保持可点）：
  // 抽屉打开期间，点击目标不在抽屉内 / 任务行内 / 批量条内 → 关闭抽屉。
  // 点击其他任务行 = 切换选中并使抽屉内容跟随（选中模型已支持，不重复关闭再打开）。
  useEffect(() => {
    if (!pinned) return;
    function onPointerDown(e: PointerEvent) {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      if (target.closest('[data-slot="task-drawer"]')) return;
      if (target.closest('[role="row"]')) return;
      if (target.closest('[data-batch-bar]')) return;
      if (target.closest('[role="dialog"], [role="menu"], [data-slot="select-content"]')) return;
      setPinned(false);
    }
    document.addEventListener('pointerdown', onPointerDown, true);
    return () => document.removeEventListener('pointerdown', onPointerDown, true);
  }, [pinned]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      if (e.defaultPrevented) return;
      const inOverlay = !!target?.closest(
        '[role="dialog"], [role="menu"], [data-slot="select-content"]',
      );
      const inInteractive = !!target?.closest(
        'input, textarea, select, button, [role="dialog"], [role="menu"], ' +
          '[role="tablist"], [data-terminal], [contenteditable="true"]',
      );

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchRef.current?.focus();
        return;
      }
      if (createOpen || editTask) return;
      if (e.key === 'Escape' && pinned && !inOverlay) {
        e.preventDefault();
        closeDrawer();
        return;
      }
      // Shift+L：输入框内不触发（避免打大写 L 误切），按钮聚焦时仍然生效
      const inField = !!target?.closest('input, textarea, select, [contenteditable="true"]');
      if (e.shiftKey && e.key.toUpperCase() === 'L' && !inField && !inOverlay) {
        e.preventDefault();
        toggleLive2d();
        return;
      }
      if (inInteractive) return;
      if (e.key === 'j' || e.key === 'ArrowDown') {
        e.preventDefault();
        moveSelection(1);
      } else if (e.key === 'k' || e.key === 'ArrowUp') {
        e.preventDefault();
        moveSelection(-1);
      } else if (e.key === 'Enter') {
        e.preventDefault();
        // 打开抽屉；已开则聚焦输出
        if (pinned) {
          terminalRef.current?.focus();
        } else {
          setPinned(true);
        }
      }
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [moveSelection, createOpen, editTask, pinned, closeDrawer, toggleLive2d]);

  function handleRowClick(id: number) {
    setSelectedTaskId(id);
    setPinned(true);
  }

  // ── 批量 / 子任务操作 ────────────────────────────────────────

  const batchDeleteMutation = useBatchDelete();
  const batchRunMutation = useBatchRun();
  const batchCancelMutation = useBatchCancel();
  const cancelChildrenMutation = useCancelAllChildren();
  const deleteChildrenMutation = useDeleteAllChildren();
  const runTaskMutation = useRunTask();

  function formatBatchResult(result: BatchActionResponse, verb: string): string {
    return `已${verb} ${result.succeeded} 个任务${
      result.failed ? `，${result.failed} 个失败` : ''
    }`;
  }

  async function handleConfirm() {
    if (!confirmation) return;
    setConfirmPending(true);
    try {
      await confirmation.action();
      setConfirmation(null);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setConfirmPending(false);
    }
  }

  function handleBatchDelete() {
    const ids = [...selectedIds];
    if (ids.length === 0) return;
    setConfirmation({
      title: `删除 ${ids.length} 个任务？`,
      description: '此操作不可撤销。仓库同步父任务会级联取消并删除其全部子任务。',
      confirmLabel: '确认删除',
      destructive: true,
      action: async () => {
        setPending((p) => ({ ...p, batch: true }));
        try {
          const result = await batchDeleteMutation.mutateAsync(ids);
          if (result.failed > 0) toast.error(formatBatchResult(result, '删除'));
          else toast.success(formatBatchResult(result, '删除'));
          setSelectedIds(new Set());
        } finally {
          setPending((p) => ({ ...p, batch: false }));
        }
      },
    });
  }

  function handleBatchCancel() {
    const ids = [...selectedIds];
    if (ids.length === 0) return;
    setConfirmation({
      title: `取消 ${ids.length} 个任务？`,
      description: '排队任务会被移除，正在运行的同步及其 skopeo 子进程会被终止。',
      confirmLabel: '确认取消任务',
      action: async () => {
        setPending((p) => ({ ...p, batch: true }));
        try {
          const result = await batchCancelMutation.mutateAsync(ids);
          if (result.failed > 0) toast.error(formatBatchResult(result, '取消'));
          else toast.success(formatBatchResult(result, '取消'));
          setSelectedIds(new Set());
        } finally {
          setPending((p) => ({ ...p, batch: false }));
        }
      },
    });
  }

  async function handleBatchRun() {
    const ids = [...selectedIds];
    if (ids.length === 0) return;
    setPending((p) => ({ ...p, batch: true }));
    try {
      const result = await batchRunMutation.mutateAsync(ids);
      if (result.failed > 0) toast.error(formatBatchResult(result, '入队'));
      else toast.success(formatBatchResult(result, '入队'));
      setSelectedIds(new Set());
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '批量运行失败');
    } finally {
      setPending((p) => ({ ...p, batch: false }));
    }
  }

  async function handleForceFullRun() {
    if (!filters.parentId) return;
    setPending((p) => ({ ...p, children: true }));
    try {
      await runTaskMutation.mutateAsync({
        id: Number(filters.parentId),
        forceFull: true,
      });
      toast.success('全量重跑已入队');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setPending((p) => ({ ...p, children: false }));
    }
  }

  function handleCancelChildren() {
    if (!filters.parentId) return;
    const id = Number(filters.parentId);
    setConfirmation({
      title: `取消任务 #${id} 的全部活动子任务？`,
      description: '排队子任务会被移除，正在运行的子任务及其同步进程会被终止；执行记录保留。',
      confirmLabel: '取消全部子任务',
      action: async () => {
        setPending((p) => ({ ...p, children: true }));
        try {
          await cancelChildrenMutation.mutateAsync(id);
          toast.success('已取消全部活动子任务');
        } finally {
          setPending((p) => ({ ...p, children: false }));
        }
      },
    });
  }

  function handleDeleteChildren() {
    if (!filters.parentId) return;
    const id = Number(filters.parentId);
    setConfirmation({
      title: `删除任务 #${id} 的全部子任务？`,
      description: '全部子任务及其执行日志都会被删除，父任务保留。此操作不可撤销。',
      confirmLabel: '删除全部子任务',
      destructive: true,
      action: async () => {
        setPending((p) => ({ ...p, children: true }));
        try {
          await deleteChildrenMutation.mutateAsync(id);
          toast.success('已删除全部子任务');
        } finally {
          setPending((p) => ({ ...p, children: false }));
        }
      },
    });
  }

  function handleViewChildren(id: number) {
    // 视图上下文切换：收起抽屉
    setPinned(false);
    handleFilterChange({ ...filters, parentId: String(id) });
  }

  const version = healthQuery.data?.version;
  const serviceState = healthQuery.isPending ? 'loading' : healthQuery.isError ? 'error' : 'ok';

  return (
    <div className="flex h-dvh min-h-0 flex-col overflow-hidden bg-background">
      <CommandBar
        version={version}
        search={filters.search}
        onSearchChange={(search) => handleFilterChange({ ...filters, search })}
        searchRef={searchRef}
        onCreate={() => setCreateOpen(true)}
        createDisabled={loading}
      />

      <main className="mx-auto flex w-full max-w-[1600px] min-h-0 flex-1 flex-col px-3 pb-3 sm:px-5 sm:pb-4">
        <div className="shrink-0 px-1 py-2.5 sm:py-3">
          <StatsLine
            stats={statsQuery.data}
            loading={statsQuery.isLoading}
            childrenStats={isChildrenView ? parentStats : null}
            parentId={filters.parentId || undefined}
            serviceState={serviceState}
          />
        </div>

        <div className="relative min-h-0 flex-1 overflow-hidden rounded-xl border bg-card shadow-sm">
          <TaskLedger
          tasks={tasks}
          loading={loading}
          pageLoading={pageLoading}
          error={error}
          totalResults={total}
          filtersActive={!!(filters.search || filters.result || filters.taskType || filters.parentId)}
          isChildrenView={isChildrenView}
          parentId={filters.parentId}
          activeTab={activeTab}
          onTabChange={handleTabChange}
          tabCounts={{
            all: statsQuery.data?.total ?? 0,
            running: statsQuery.data?.running ?? 0,
            failed: statsQuery.data?.failed ?? 0,
          }}
          selectedTaskId={selectedTaskId}
          onSelectTask={handleRowClick}
          selectedIds={selectedIds}
          onToggleSelect={toggleSelect}
          batchPending={!!pending.batch}
          onBatchDelete={handleBatchDelete}
          onBatchCancel={handleBatchCancel}
          onClearSelection={() => setSelectedIds(new Set())}
          childActionsPending={!!pending.children}
          onForceFullRun={handleForceFullRun}
          onCancelChildren={handleCancelChildren}
          onDeleteChildren={handleDeleteChildren}
          onBack={() => {
            setPinned(false);
            handleFilterChange({ ...filters, parentId: '' });
          }}
          onToggleSelectAll={toggleSelectAll}
          onBatchRun={handleBatchRun}
          onCreateEmpty={() => setCreateOpen(true)}
          entrance={entrance}
          page={page}
          pageSize={pageSize}
          total={total}
          onPageChange={setPage}
          onPageSizeChange={(size) => {
            setPageSize(size);
            setPage(1);
          }}
          onRetry={() => tasksQuery.refetch()}
        />
        </div>
      </main>

      <TaskInspector
        task={drawerTask}
        open={drawerOpen}
        pinned={pinned}
        isChildrenView={isChildrenView}
        parentChildrenStats={isChildrenView ? parentStats : null}
        parentId={filters.parentId}
        terminalRef={terminalRef}
        onViewChildren={handleViewChildren}
        onEdit={(task) => setEditTask(task)}
        onClose={closeDrawer}
        onDeleted={() => {
          lastDrawerTaskRef.current = null;
          setSelectedTaskId(null);
          setPinned(false);
        }}
      />

      <AppFooter
        version={version}
        live2dOn={live2dOn}
        onToggleLive2d={toggleLive2d}
      />

      <Live2dPet enabled={live2dOn} />

      <TaskFormDialog
        open={createOpen || !!editTask}
        task={editTask}
        onOpenChange={(open) => {
          if (!open) {
            setCreateOpen(false);
            setEditTask(null);
          }
        }}
        onSaved={() => {
          setCreateOpen(false);
          setEditTask(null);
        }}
      />

      <ConfirmDialog
        open={!!confirmation}
        title={confirmation?.title ?? ''}
        description={confirmation?.description ?? ''}
        confirmLabel={confirmation?.confirmLabel}
        destructive={confirmation?.destructive}
        pending={confirmPending}
        onConfirm={() => void handleConfirm()}
        onOpenChange={(open) => {
          if (!open) setConfirmation(null);
        }}
      />
    </div>
  );
}
