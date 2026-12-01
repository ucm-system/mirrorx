/**
 * 任务台账（V1 双栏 · 左列表）：
 * Tabs（全部/同步中/失败/仓库/定时 + 计数）→ 40px 行（状态点/ID/类型/路由/时间/状态）
 * → 行首 hover 复选框（批量）→ 底部分页。选中指示 = 左缘 2px 电蓝滑块（150ms）。
 */

import {
  ArrowLeftIcon,
  BanIcon,
  ChevronDownIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  FolderOpenIcon,
  ListRestartIcon,
  PlayIcon,
  PlusIcon,
  Trash2Icon,
} from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { fmtCompact } from '@/lib/format';
import { cn } from '@/lib/utils';
import { StatusBadge, TaskTypeBadge } from '@/components/StatusBadge';
import type { SyncTask } from '@/types';

export type LedgerTab = 'all' | 'running' | 'failed' | 'repo' | 'scheduled';

const TABS: { key: LedgerTab; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'running', label: '同步中' },
  { key: 'failed', label: '失败' },
  { key: 'repo', label: '仓库' },
  { key: 'scheduled', label: '定时' },
];

const PAGE_SIZES = [20, 50, 100, 200, 500, 1000];

function statusDotClass(task: SyncTask): string {
  if (task.status === 'paused') return 'bg-paused';
  switch (task.last_status) {
    case 'running':
      return 'bg-info animate-status-pulse';
    case 'failed':
      return 'bg-destructive';
    case 'queued':
      return 'bg-warning';
    case 'success':
      return 'bg-success';
    case 'cancelled':
    case 'completed':
      return 'bg-paused';
    default:
      return 'bg-paused/50';
  }
}

export function TaskLedger({
  tasks,
  loading,
  pageLoading,
  error,
  totalResults,
  filtersActive,
  isChildrenView,
  parentId,
  activeTab,
  onTabChange,
  tabCounts,
  selectedTaskId,
  onSelectTask,
  selectedIds,
  onToggleSelect,
  batchPending,
  onBatchDelete,
  onBatchCancel,
  onClearSelection,
  childActionsPending,
  onForceFullRun,
  onCancelChildren,
  onDeleteChildren,
  onBack,
  onBatchRun,
  batchRunPending,
  onCreateEmpty,
  entrance,
  page,
  pageSize,
  total,
  onPageChange,
  onPageSizeChange,
  onRetry,
}: {
  tasks: SyncTask[];
  loading: boolean;
  pageLoading: boolean;
  error: string | null;
  totalResults: number;
  filtersActive: boolean;
  isChildrenView: boolean;
  parentId: string;
  activeTab: LedgerTab;
  onTabChange: (tab: LedgerTab) => void;
  tabCounts: { all: number; running: number; failed: number };
  selectedTaskId: number | null;
  onSelectTask: (id: number) => void;
  selectedIds: Set<number>;
  onToggleSelect: (id: number) => void;
  batchPending: boolean;
  onBatchDelete: () => void;
  onBatchCancel: () => void;
  onClearSelection: () => void;
  childActionsPending: boolean;
  onForceFullRun: () => void;
  onCancelChildren: () => void;
  onDeleteChildren: () => void;
  onBack: () => void;
  onBatchRun: () => void;
  batchRunPending: boolean;
  /** 空态 CTA：打开新建任务表单 */
  onCreateEmpty: () => void;
  entrance?: boolean;
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: number) => void;
  onRetry: () => void;
}) {
  const totalPages = Math.ceil(total / pageSize);
  const startItem = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const selectedIndex = tasks.findIndex((t) => t.id === selectedTaskId);

  return (
    <section className="relative flex min-h-0 flex-col border-r" aria-label="任务列表">
      {/* Tabs / 子任务视图控制条 */}
      {isChildrenView ? (
        <div className="flex h-10 shrink-0 items-center gap-2 border-b px-4">
          <Button variant="ghost" size="xs" title="返回全部任务" onClick={onBack}>
            <ArrowLeftIcon data-icon="inline-start" />
            返回
          </Button>
          <h1 className="text-[13px] font-semibold">任务 #{parentId} 的子任务</h1>
          <div className="ml-auto">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="xs" disabled={childActionsPending}>
                  <FolderOpenIcon data-icon="inline-start" className="text-muted-foreground" />
                  子任务管理
                  <ChevronDownIcon data-icon="inline-end" className="text-muted-foreground" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuGroup>
                  <DropdownMenuItem
                    title="强制全量重跑（忽略增量，重新同步所有标签）"
                    onSelect={onForceFullRun}
                  >
                    <ListRestartIcon />
                    全量重跑
                  </DropdownMenuItem>
                  <DropdownMenuItem title="取消全部排队子任务" onSelect={onCancelChildren}>
                    <BanIcon />
                    取消全部子任务
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    variant="destructive"
                    title="删除全部子任务（父任务保留）"
                    onSelect={onDeleteChildren}
                  >
                    <Trash2Icon />
                    删除全部子任务
                  </DropdownMenuItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      ) : (
        <div role="tablist" aria-label="任务筛选" className="flex h-10 shrink-0 items-stretch gap-0.5 overflow-x-auto border-b px-4">
          {TABS.map((tab) => {
            const active = activeTab === tab.key;
            const count =
              tab.key === 'all'
                ? tabCounts.all
                : tab.key === 'running'
                  ? tabCounts.running
                  : tab.key === 'failed'
                    ? tabCounts.failed
                    : undefined;
            return (
              <button
                key={tab.key}
                role="tab"
                type="button"
                aria-selected={active}
                onClick={() => onTabChange(tab.key)}
                className={cn(
                  'relative flex items-center whitespace-nowrap px-2.5 text-[13px] transition-colors',
                  active
                    ? 'font-medium text-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {tab.label}
                {count !== undefined && (
                  <span
                    className={cn(
                      'ml-1.5 font-mono text-[11px] tabular-nums',
                      active ? 'text-foreground/80' : 'text-muted-foreground',
                    )}
                  >
                    {count}
                  </span>
                )}
                {active && <span aria-hidden className="absolute inset-x-1.5 bottom-0 h-0.5 bg-primary" />}
              </button>
            );
          })}
          <Button
            variant="ghost"
            size="xs"
            className="ml-auto self-center"
            disabled={batchRunPending}
            onClick={onBatchRun}
            title="运行全部启用的定时/仓库任务"
          >
            <PlayIcon data-icon="inline-start" className="text-muted-foreground" />
            全部运行
          </Button>
        </div>
      )}

      {/* 错误条：API 失败不静默空，保留上次数据 */}
      {error && (
        <div className="m-3 flex items-center justify-between gap-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <span>加载失败：{error}</span>
          <Button variant="ghost" size="xs" onClick={onRetry}>
            重试
          </Button>
        </div>
      )}

      {/* 分页加载时的静态细条（不做循环动画） */}
      {pageLoading && !loading && (
        <div className="h-0.5 shrink-0 bg-primary/40" aria-hidden />
      )}

      {/* 行区 */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {loading ? (
          <div aria-hidden>
            {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
              <div
                key={i}
                className="grid h-10 grid-cols-[18px_16px_56px_48px_minmax(0,1fr)_92px_minmax(96px,auto)] items-center gap-3 border-b px-3"
              >
                <Skeleton className="size-3.5" />
                <Skeleton className="size-2 rounded-full" />
                <Skeleton className="h-3.5 w-10" />
                <Skeleton className="h-3.5 w-8" />
                <Skeleton className="h-3.5 w-full max-w-56" />
                <Skeleton className="h-3.5 w-16" />
                <Skeleton className="h-3.5 w-14" />
              </div>
            ))}
          </div>
        ) : !error && tasks.length === 0 ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-10 text-center">
            <div className="flex size-12 items-center justify-center rounded-md border border-input bg-card text-muted-foreground">
              <PlusIcon className="size-5" />
            </div>
            <div>
              <p className="text-sm font-semibold">
                {filtersActive ? '没有匹配的任务' : totalResults === 0 ? '暂无同步任务' : '当前页无数据'}
              </p>
              {filtersActive ? (
                <p className="mt-1 text-xs text-muted-foreground">调整搜索或筛选条件后重试</p>
              ) : totalResults === 0 ? (
                <p className="mt-1 text-xs text-muted-foreground">
                  将镜像从源仓库同步到目标仓库，支持定时调度与批量导入
                </p>
              ) : null}
            </div>
            {!filtersActive && totalResults === 0 && (
              <Button
                size="sm"
                className="mt-1 h-9 px-5 text-sm font-semibold"
                onClick={onCreateEmpty}
              >
                <PlusIcon data-icon="inline-start" />
                新建第一个同步任务
              </Button>
            )}
          </div>
        ) : (
          !error && (
            <div className="relative">
              {/* 选中指示滑块（左缘 2px 电蓝，150ms 滑动） */}
              {selectedIndex >= 0 && (
                <span
                  aria-hidden
                  className="ledger-slider absolute left-0 top-0 z-10 h-10 w-0.5 bg-primary"
                  style={{ transform: `translateY(${selectedIndex * 40}px)` }}
                />
              )}
              {tasks.map((task, rowIndex) => {
                const isRepoTask = task.task_type === 'repo';
                const src = isRepoTask ? task.source_repo || task.source_image : task.source_image;
                const dst = isRepoTask ? task.target_repo || task.target_image : task.target_image;
                const selected = task.id === selectedTaskId;
                const checked = selectedIds.has(task.id);
                const cs = task.children_stats;
                return (
                  <div
                    key={task.id}
                    role="row"
                    aria-selected={selected}
                    tabIndex={-1}
                    onClick={() => onSelectTask(task.id)}
                    className={cn(
                      'group/row grid h-10 cursor-pointer grid-cols-[18px_16px_56px_48px_minmax(0,1fr)_92px_minmax(96px,auto)] items-center gap-3 border-b px-3 transition-colors duration-150',
                      entrance && rowIndex < 4 && 'entrance',
                      selected ? 'bg-card' : 'hover:bg-card/60',
                    )}
                    style={
                      entrance && rowIndex < 4
                        ? { animationDelay: `${30 * rowIndex}ms` }
                        : undefined
                    }
                  >
                    <span className="flex justify-center">
                      <Checkbox
                        aria-label={`选择任务 ${task.id}`}
                        checked={checked}
                        onClick={(e) => e.stopPropagation()}
                        onCheckedChange={() => onToggleSelect(task.id)}
                        className="opacity-0 transition-opacity group-hover/row:opacity-100 data-[state=checked]:opacity-100"
                      />
                    </span>
                    <span
                      aria-hidden
                      className={cn('size-[7px] rounded-full transition-colors duration-150', statusDotClass(task))}
                    />
                    <span className="font-mono text-xs text-muted-foreground tabular-nums">
                      #{task.id}
                    </span>
                    <TaskTypeBadge taskType={task.task_type} isChild={!!task.parent_id} />
                    <div className="flex min-w-0 items-center gap-1.5 whitespace-nowrap">
                      <span className="min-w-0 truncate text-[13px]">
                        {(() => {
                          const raw = src || '';
                          const slash = raw.lastIndexOf('/');
                          const prefix = slash >= 0 ? raw.slice(0, slash + 1) : '';
                          const fileName = slash >= 0 ? raw.slice(slash + 1) : raw;
                          return (
                            <>
                              {prefix && <span className="text-muted-foreground">{prefix}</span>}
                              <span className="font-medium text-foreground">{fileName || '—'}</span>
                            </>
                          );
                        })()}
                      </span>
                      <span aria-hidden className="shrink-0 text-[11px] text-muted-foreground">
                        →
                      </span>
                      <span className="min-w-0 truncate text-xs text-muted-foreground">{dst || '—'}</span>
                    </div>
                    <span className="font-mono text-xs text-muted-foreground tabular-nums">
                      {fmtCompact(task.last_run_time)}
                    </span>
                    <div className="flex min-w-0 flex-col items-start justify-center leading-tight">
                      {task.status === 'paused' ? (
                        <StatusBadge status="paused" />
                      ) : task.last_status ? (
                        <StatusBadge status={task.last_status} />
                      ) : null}
                      {isRepoTask && !task.parent_id && cs && cs.total > 0 && (
                        <span
                          className={cn(
                            'font-mono text-[11px] tabular-nums',
                            cs.failed > 0 ? 'text-destructive' : 'text-muted-foreground',
                          )}
                        >
                          {cs.success + cs.failed}/{cs.total}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )
        )}
      </div>

      {/* 底部：分页 */}
      <div className="flex shrink-0 items-center justify-between gap-3 border-t px-4 py-2 text-xs text-muted-foreground">
        <span className="font-mono tabular-nums">
          显示 {startItem} / {totalResults}
        </span>
        {total > 0 && totalPages > 1 && (
          <div className="flex items-center gap-1.5">
            <Button
              variant="ghost"
              size="icon-xs"
              title="上一页"
              disabled={page <= 1}
              onClick={() => onPageChange(page - 1)}
            >
              <ChevronLeftIcon />
            </Button>
            <span className="font-mono tabular-nums">
              {page}/{totalPages}
            </span>
            <Button
              variant="ghost"
              size="icon-xs"
              title="下一页"
              disabled={page >= totalPages}
              onClick={() => onPageChange(page + 1)}
            >
              <ChevronRightIcon />
            </Button>
            <Select value={String(pageSize)} onValueChange={(v) => onPageSizeChange(Number(v))}>
              <SelectTrigger aria-label="每页数量" size="sm" className="ml-1 shrink-0">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {PAGE_SIZES.map((size) => (
                  <SelectItem key={size} value={String(size)}>
                    {size} 条/页
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
      </div>

      {/* 选中 >0 时浮出批量条（悬于分页条上方，不遮挡底部操作） */}
      {selectedIds.size > 0 && (
        <div data-batch-bar className="absolute bottom-12 left-1/2 z-20 flex -translate-x-1/2 items-center gap-1.5 rounded-md border border-input bg-popover px-3 py-1.5">
          <span className="mr-0.5 font-mono text-xs font-semibold text-primary tabular-nums">
            已选 {selectedIds.size}
          </span>
          <Button variant="destructive" size="xs" disabled={batchPending} onClick={onBatchDelete}>
            批量删除
          </Button>
          <Button variant="outline" size="xs" disabled={batchPending} onClick={onBatchCancel}>
            批量取消
          </Button>
          <Button variant="ghost" size="xs" onClick={onClearSelection}>
            取消
          </Button>
        </div>
      )}
    </section>
  );
}
