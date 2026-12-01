import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';

import { AppFooter } from '@/components/AppFooter';
import { CommandBar } from '@/components/CommandBar';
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
    batchRun?: boolean;
    children?: boolean;
  }>({});

  // ── 抽屉模型：仅显式动作开合（点击行 / enter 打开；× / esc 关闭）──
  const [pinned, setPinned] = useState(false);

  const searchRef = useRef<HTMLInputElement | null>(null);
  const terminalRef = useRef<HTMLDivElement | null>(null);
  const entrancePlayedRef = useRef(false);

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

  const tasksQuery = useTasks(listParams);
  const statsQuery = useStats();
  const healthQuery = useHealth();

  const tasks = tasksQuery.data?.items ?? [];
  const total = tasksQuery.data?.total ?? 0;
  const loading = tasksQuery.isLoading;
  const pageLoading = tasksQuery.isFetching && !tasksQuery.isLoading;
  const error = tasksQuery.error
    ? tasksQuery.error instanceof Error
      ? tasksQuery.error.message
      : '加载任务列表失败'
    : null;

  const selectedTask = tasks.find((t) => t.id === selectedTaskId) ?? null;
  // 子任务视图的检查器/计数条切父任务 children_stats 模式（详情接口为 repo 父任务附带）
  const parentDetailQuery = useTask(isChildrenView ? parentId ?? null : null);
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

  // ── 键盘：⌘K 聚焦搜索；j/k 或 ↑↓ 移动选中（抽屉开着则内容跟随，
  // 关着只移动不打开）；enter 打开抽屉/聚焦输出；esc 关闭抽屉 ──────
  const moveSelection = useCallback(
    (delta: number) => {
      if (tasks.length === 0) return;
      const index = tasks.findIndex((t) => t.id === selectedTaskId);
      const next = Math.min(tasks.length - 1, Math.max(0, (index === -1 ? 0 : index) + delta));
      setSelectedTaskId(tasks[next].id);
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
      setPinned(false);
    }
    document.addEventListener('pointerdown', onPointerDown, true);
    return () => document.removeEventListener('pointerdown', onPointerDown, true);
  }, [pinned]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const inField =
        !!target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable);
      const inDialog = !!target?.closest('[role="dialog"]');

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        searchRef.current?.focus();
        return;
      }
      if (inField || inDialog || createOpen || editTask) return;
      if (e.key === 'Escape') {
        if (pinned) closeDrawer();
      } else if (e.key === 'j' || e.key === 'ArrowDown') {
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
  }, [moveSelection, createOpen, editTask, pinned, closeDrawer]);

  function handleRowClick(id: number) {
    setSelectedTaskId(id);
    setPinned(true);
  }

  // ── 批量 / 子任务操作 ────────────────────────────────────────

  const batchRunMutation = useBatchRun();
  const batchDeleteMutation = useBatchDelete();
  const batchCancelMutation = useBatchCancel();
  const cancelChildrenMutation = useCancelAllChildren();
  const deleteChildrenMutation = useDeleteAllChildren();
  const runTaskMutation = useRunTask();

  function formatBatchResult(result: BatchActionResponse, verb: string): string {
    return `已${verb} ${result.succeeded} 个任务${
      result.failed ? `，${result.failed} 个失败` : ''
    }`;
  }

  async function handleBatchDelete() {
    const ids = [...selectedIds];
    if (!confirm(`确定删除 ${ids.length} 个任务？仓库同步父任务会级联删除其子任务。`)) return;
    setPending((p) => ({ ...p, batch: true }));
    try {
      const result = await batchDeleteMutation.mutateAsync(ids);
      if (result.failed > 0) toast.error(formatBatchResult(result, '删除'));
      else toast.success(formatBatchResult(result, '删除'));
      setSelectedIds(new Set());
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '批量删除失败');
    } finally {
      setPending((p) => ({ ...p, batch: false }));
    }
  }

  async function handleBatchCancel() {
    const ids = [...selectedIds];
    if (!confirm(`确定取消 ${ids.length} 个任务？`)) return;
    setPending((p) => ({ ...p, batch: true }));
    try {
      const result = await batchCancelMutation.mutateAsync(ids);
      if (result.failed > 0) toast.error(formatBatchResult(result, '取消'));
      else toast.success(formatBatchResult(result, '取消'));
      setSelectedIds(new Set());
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '批量取消失败');
    } finally {
      setPending((p) => ({ ...p, batch: false }));
    }
  }

  async function handleBatchRun() {
    setPending((p) => ({ ...p, batchRun: true }));
    try {
      await batchRunMutation.mutateAsync(undefined);
      toast.success('批量运行已开始');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '批量运行失败');
    } finally {
      setPending((p) => ({ ...p, batchRun: false }));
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
      toast.success('全量重跑已开始');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setPending((p) => ({ ...p, children: false }));
    }
  }

  async function handleCancelChildren() {
    if (!filters.parentId) return;
    setPending((p) => ({ ...p, children: true }));
    try {
      await cancelChildrenMutation.mutateAsync(Number(filters.parentId));
      toast.success('已取消全部排队子任务');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setPending((p) => ({ ...p, children: false }));
    }
  }

  async function handleDeleteChildren() {
    if (!filters.parentId) return;
    if (!confirm(`确定删除任务 #${filters.parentId} 的全部子任务？父任务保留。`)) return;
    setPending((p) => ({ ...p, children: true }));
    try {
      await deleteChildrenMutation.mutateAsync(Number(filters.parentId));
      toast.success('已删除全部子任务');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setPending((p) => ({ ...p, children: false }));
    }
  }

  function handleViewChildren(id: number) {
    // 视图上下文切换：收起抽屉
    setPinned(false);
    handleFilterChange({ ...filters, parentId: String(id) });
  }

  const version = healthQuery.data?.version;

  return (
    <div className="flex h-dvh min-h-0 flex-col overflow-hidden">
      <CommandBar
        version={version}
        search={filters.search}
        onSearchChange={(search) => handleFilterChange({ ...filters, search })}
        searchRef={searchRef}
        onCreate={() => setCreateOpen(true)}
        createDisabled={loading}
      />

      <StatsLine
        stats={statsQuery.data}
        loading={loading}
        childrenStats={isChildrenView ? parentStats : null}
        parentId={filters.parentId || undefined}
      />

      <div className="relative grid min-h-0 flex-1 grid-cols-1">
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
          onBatchRun={handleBatchRun}
          batchRunPending={!!pending.batchRun}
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
        />
      </div>

      <div className="hidden shrink-0 items-center gap-1.5 px-5 py-1.5 text-xs text-muted-foreground lg:flex">
        <kbd className="rounded-sm border border-input bg-card px-1.5 py-0.5 font-mono text-[10.5px]">j</kbd>
        <span>/</span>
        <kbd className="rounded-sm border border-input bg-card px-1.5 py-0.5 font-mono text-[10.5px]">k</kbd>
        <span>切换任务</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border border-input bg-card px-1.5 py-0.5 font-mono text-[10.5px]">enter</kbd>
        <span>打开/聚焦输出</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border border-input bg-card px-1.5 py-0.5 font-mono text-[10.5px]">esc</kbd>
        <span>关闭</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border border-input bg-card px-1.5 py-0.5 font-mono text-[10.5px]">⌘K</kbd>
        <span>搜索</span>
      </div>

      <AppFooter version={version} />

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
    </div>
  );
}
