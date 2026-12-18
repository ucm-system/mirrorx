/** Responsive task ledger with dense desktop rows and readable mobile cards. */

import {
  ArrowLeftIcon,
  BanIcon,
  ChevronDownIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CopyIcon,
  FolderOpenIcon,
  InfoIcon,
  ListRestartIcon,
  PlusIcon,
  TimerIcon,
  Trash2Icon,
} from 'lucide-react';
import { toast } from 'sonner';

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
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from '@/components/ui/hover-card';
import { effectiveProgressPercent, fmtCompact, formatBytes, formatEta } from '@/lib/format';
import { copyText } from '@/lib/clipboard';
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

function ImageRoute({ task, src, dst }: { task: SyncTask; src: string; dst: string }) {
  async function handleCopy() {
    try {
      await copyText(dst || '');
      toast.success('目标镜像地址已复制');
    } catch {
      toast.error('复制失败，请检查浏览器剪贴板权限');
    }
  }

  const copyButton = (
    <Button
      type="button"
      variant="ghost"
      size="icon-xs"
      aria-label={`复制任务 ${task.id} 的目标镜像地址`}
      title="复制目标镜像地址"
      onClick={(event) => {
        event.stopPropagation();
        void handleCopy();
      }}
      className="shrink-0 text-muted-foreground hover:text-foreground md:-mr-1 md:opacity-0 md:group-hover/row:opacity-100 md:focus:opacity-100"
    >
      <CopyIcon />
    </Button>
  );

  return (
    <div className="min-w-0" title={`${src || '—'}\n${dst || '—'}`}>
      <div className="flex items-start gap-1 md:hidden">
        <div className="min-w-0 flex-1 space-y-1.5 text-xs leading-5">
          <div className="flex gap-2">
            <span className="shrink-0 text-muted-foreground">源</span>
            <span className="min-w-0 break-all font-medium">{src || '—'}</span>
          </div>
          <div className="flex gap-2">
            <span className="shrink-0 text-muted-foreground">目标</span>
            <span className="min-w-0 break-all text-muted-foreground">{dst || '—'}</span>
          </div>
        </div>
        {copyButton}
      </div>

      <div className="hidden min-w-0 items-center gap-1.5 whitespace-nowrap md:flex">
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
        <span aria-hidden className="shrink-0 text-[11px] text-muted-foreground">→</span>
        <span className="min-w-0 truncate text-xs text-muted-foreground">{dst || '—'}</span>
        {copyButton}
      </div>
    </div>
  );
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
  onBatchRun,
  onBatchCancel,
  onClearSelection,
  childActionsPending,
  onForceFullRun,
  onCancelChildren,
  onDeleteChildren,
  onBack,
  onToggleSelectAll,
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
  onBatchRun: () => void;
  onBatchCancel: () => void;
  onClearSelection: () => void;
  childActionsPending: boolean;
  onForceFullRun: () => void;
  onCancelChildren: () => void;
  onDeleteChildren: () => void;
  onBack: () => void;
  /** Toggle selection of every row on the current page. */
  onToggleSelectAll: () => void;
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
  const endItem = Math.min(page * pageSize, total);
  const allSelected = tasks.length > 0 && tasks.every((task) => selectedIds.has(task.id));
  const someSelected = !allSelected && tasks.some((task) => selectedIds.has(task.id));

  return (
    <section className="relative flex h-full min-h-0 flex-col bg-card" aria-label="任务列表" aria-busy={loading}>
      {isChildrenView ? (
        <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-2 border-b px-3 py-1.5 sm:px-4">
          <Button variant="ghost" size="xs" title="返回全部任务" onClick={onBack}>
            <ArrowLeftIcon data-icon="inline-start" />
            返回
          </Button>
          <h2 className="text-[13px] font-semibold">任务 #{parentId} 的子任务</h2>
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
                  <DropdownMenuItem title="强制全量重跑（忽略增量，重新同步所有标签）" onSelect={onForceFullRun}>
                    <ListRestartIcon />
                    全量重跑
                  </DropdownMenuItem>
                  <DropdownMenuItem title="取消全部排队子任务" onSelect={onCancelChildren}>
                    <BanIcon />
                    取消全部子任务
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem variant="destructive" title="删除全部子任务（父任务保留）" onSelect={onDeleteChildren}>
                    <Trash2Icon />
                    删除全部子任务
                  </DropdownMenuItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
      ) : (
        <Tabs value={activeTab} onValueChange={(value) => onTabChange(value as LedgerTab)} className="shrink-0 gap-0">
          <div className="flex min-h-11 items-center border-b">
            <TabsList variant="line" className="h-11 min-w-0 flex-1 justify-start gap-0 overflow-x-auto rounded-none px-2 py-0">
              {TABS.map((tab) => {
                const count = tab.key === 'all' ? tabCounts.all : tab.key === 'running' ? tabCounts.running : tab.key === 'failed' ? tabCounts.failed : undefined;
                return (
                  <TabsTrigger
                    key={tab.key}
                    value={tab.key}
                    className="h-11 flex-none rounded-none px-2.5 text-[13px] after:bottom-0 after:bg-primary data-active:font-medium"
                  >
                    {tab.label}
                    {count !== undefined && (
                      <span className="font-mono text-[11px] text-muted-foreground tabular-nums">{count}</span>
                    )}
                  </TabsTrigger>
                );
              })}
            </TabsList>
          </div>
        </Tabs>
      )}

      {error && (
        <div role="alert" className="m-3 mb-0 flex items-center justify-between gap-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <span>刷新失败：{error}{tasks.length > 0 ? '（当前显示上次成功加载的数据）' : ''}</span>
          <Button variant="ghost" size="xs" onClick={onRetry}>重试</Button>
        </div>
      )}

      {pageLoading && !loading && <div className="h-0.5 shrink-0 bg-primary/50" aria-hidden />}

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        {loading ? (
          <div aria-hidden className="p-3">
            {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
              <div key={i} className="flex h-16 items-center gap-3 border-b md:h-12">
                <Skeleton className="size-3.5" />
                <Skeleton className="size-2 rounded-full" />
                <Skeleton className="h-3.5 flex-1" />
                <Skeleton className="h-3.5 w-16" />
              </div>
            ))}
          </div>
        ) : tasks.length === 0 ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-12 text-center">
            <div className="flex size-11 items-center justify-center rounded-lg border bg-muted/50 text-muted-foreground">
              <PlusIcon className="size-5" />
            </div>
            <div>
              <p className="text-sm font-semibold">
                {error ? '任务列表加载失败' : filtersActive ? '没有匹配的任务' : totalResults === 0 ? '暂无同步任务' : '当前页无数据'}
              </p>
              <p className="mt-1.5 max-w-md text-xs leading-5 text-muted-foreground">
                {error ? '请检查后端连接后重试。' : filtersActive ? '调整搜索或筛选条件后重试。' : totalResults === 0 ? '创建单次、定时或仓库同步任务，镜像将通过队列安全传输。' : '返回上一页或调整每页数量。'}
              </p>
            </div>
            {error ? (
              <Button size="sm" variant="outline" onClick={onRetry}>重新加载</Button>
            ) : !filtersActive && totalResults === 0 ? (
              <Button size="sm" className="mt-1" onClick={onCreateEmpty}>
                <PlusIcon data-icon="inline-start" />
                新建第一个同步任务
              </Button>
            ) : null}
          </div>
        ) : (
          <div role="table" aria-label="同步任务" aria-rowcount={total} className="relative">
            <div role="rowgroup" className="hidden md:block">
              <div role="row" className="grid h-9 grid-cols-[28px_14px_64px_64px_minmax(0,1fr)_100px_232px] items-center gap-2 border-b bg-muted/40 px-3 text-[11px] font-medium text-muted-foreground">
                <span role="columnheader" className="flex justify-center">
                  <Checkbox
                    aria-label="全选当前页任务"
                    checked={someSelected ? 'indeterminate' : allSelected}
                    onCheckedChange={() => onToggleSelectAll()}
                  />
                </span>
                <span role="columnheader" />
                <span role="columnheader">编号</span>
                <span role="columnheader">类型</span>
                <span role="columnheader">镜像路由</span>
                <span role="columnheader">最近运行</span>
                <span role="columnheader">状态 / 进度</span>
              </div>
            </div>
            <div role="rowgroup">
              {tasks.map((task, rowIndex) => {
                const isRepoTask = task.task_type === 'repo';
                const src = isRepoTask ? task.source_repo || task.source_image : task.source_image;
                const dst = isRepoTask ? task.target_repo || task.target_image : task.target_image;
                const selected = task.id === selectedTaskId;
                const checked = selectedIds.has(task.id);
                const cs = task.children_stats;
                const isRepoParent = isRepoTask && !task.parent_id;
                const isRunning = task.last_status === 'running';
                const progress = isRunning ? task.sync_progress : undefined;
                const progressPercent = progress ? effectiveProgressPercent(progress) : 0;
                const parentTotal = isRepoParent && cs ? cs.total : 0;
                const parentDone = isRepoParent && cs ? cs.success + cs.failed + cs.cancelled : 0;
                const parentPercent = parentTotal > 0
                  ? Math.min(99, Math.round((parentDone / parentTotal) * 100))
                  : 0;
                const statusBadge = task.status === 'paused'
                  ? <StatusBadge status="paused" />
                  : task.last_status
                    ? <StatusBadge status={task.last_status} />
                    : <span className="text-xs text-muted-foreground">未运行</span>;
                return (
                  <div
                    key={task.id}
                    role="row"
                    aria-selected={selected}
                    data-task-id={task.id}
                    tabIndex={0}
                    onClick={() => onSelectTask(task.id)}
                    onKeyDown={(event) => {
                      if (event.target !== event.currentTarget) return;
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        onSelectTask(task.id);
                      }
                    }}
                    className={cn(
                      'group/row relative grid cursor-pointer grid-cols-[28px_14px_minmax(0,1fr)_auto] items-center gap-x-2 gap-y-2 border-b px-3 py-3 outline-none transition-colors duration-150 last:border-b-0 focus-visible:bg-accent/70 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/50 md:h-12 md:grid-cols-[28px_14px_64px_64px_minmax(0,1fr)_100px_232px] md:gap-2 md:py-0',
                      entrance && rowIndex < 4 && 'entrance',
                      selected ? 'bg-accent/60' : 'hover:bg-accent/40',
                    )}
                    style={entrance && rowIndex < 4 ? { animationDelay: `${30 * rowIndex}ms` } : undefined}
                  >
                    {selected && <span aria-hidden className="absolute inset-y-0 left-0 w-0.5 bg-primary" />}
                    <span role="cell" className="col-start-1 flex justify-center md:col-auto">
                      <Checkbox
                        aria-label={`选择任务 ${task.id}`}
                        checked={checked}
                        onClick={(event) => event.stopPropagation()}
                        onCheckedChange={() => onToggleSelect(task.id)}
                        className="opacity-100 transition-opacity md:opacity-0 md:group-hover/row:opacity-100 md:focus:opacity-100 md:data-[state=checked]:opacity-100"
                      />
                    </span>
                    <span role="cell" className="col-start-2 flex justify-center md:col-auto">
                      <span aria-hidden className={cn('size-[7px] rounded-full transition-colors', statusDotClass(task))} />
                    </span>
                    <span role="cell" className="col-start-3 font-mono text-xs text-muted-foreground tabular-nums md:col-auto">#{task.id}</span>
                    <span role="cell" className="col-start-4 justify-self-end md:col-auto md:justify-self-auto">
                      <TaskTypeBadge taskType={task.task_type} isChild={!!task.parent_id} />
                    </span>
                    <span role="cell" className="col-start-3 col-end-5 min-w-0 md:col-auto md:min-w-auto">
                      <ImageRoute task={task} src={src || ''} dst={dst || ''} />
                    </span>
                    <span role="cell" className="col-start-3 font-mono text-[11px] text-muted-foreground tabular-nums md:col-auto md:text-xs">
                      {fmtCompact(task.last_run_time)}
                    </span>
                    <span role="cell" className="col-start-4 flex min-w-0 items-center justify-end md:col-auto md:justify-start">
                      <span className="flex w-[60px] shrink-0 items-center truncate">
                        {statusBadge}
                      </span>
                      <span className="flex w-[74px] shrink-0 items-center justify-end gap-1.5 md:justify-start">
                        {progress ? (
                          <>
                            <span data-progress-bar={task.id} aria-hidden className="h-1 w-10 shrink-0 overflow-hidden rounded-full bg-border">
                              <span
                                className="progress-fill-syncing block h-full rounded-full transition-[width] duration-300"
                                style={{ width: `${Math.min(progressPercent, 100)}%` }}
                              />
                            </span>
                            <span className="min-w-[26px] text-right font-mono text-[11px] text-info tabular-nums">
                              {progressPercent}%
                            </span>
                          </>
                        ) : parentTotal > 0 ? (
                          <>
                            <span data-progress-bar={task.id} aria-hidden className="h-1 w-10 shrink-0 overflow-hidden rounded-full bg-border">
                              <span
                                className={cn(
                                  'block h-full rounded-full transition-[width] duration-300',
                                  isRunning ? 'bg-info' : task.last_status === 'success' ? 'bg-success' : 'bg-muted-foreground/40',
                                )}
                                style={{ width: `${parentPercent}%` }}
                              />
                            </span>
                            <span className="min-w-[26px] max-w-[40px] truncate text-right font-mono text-[11px] text-muted-foreground tabular-nums">
                              {parentDone}/{parentTotal}
                            </span>
                          </>
                        ) : null}
                      </span>
                      <span data-eta={task.id} className="flex w-[54px] shrink-0 items-center gap-1 text-[11px] text-muted-foreground">
                        {progress ? (
                          <>
                            <TimerIcon className="size-3 shrink-0" />
                            <span className="truncate">{formatEta(progressPercent, task.last_run_time)}</span>
                          </>
                        ) : null}
                      </span>
                      {progress ? (
                        <HoverCard openDelay={150} closeDelay={100}>
                          <HoverCardTrigger asChild>
                            <button
                              type="button"
                              data-progress-trigger={task.id}
                              title="同步详情（估算）"
                              aria-label={`任务 ${task.id} 同步详情`}
                              className="rounded-sm p-0.5 text-muted-foreground transition-colors hover:bg-info/10 hover:text-info focus-visible:outline-2 focus-visible:outline-info"
                            >
                              <InfoIcon className="block size-3.5" />
                            </button>
                          </HoverCardTrigger>
                          <HoverCardContent align="end" className="w-64 p-3">
                            <div className="text-xs">
                              <div className="border-b border-border pb-1.5 text-[12px] font-semibold">同步详情</div>
                              <div className="mt-1.5 space-y-1">
                                <div className="flex justify-between gap-3">
                                  <span className="text-muted-foreground">层数</span>
                                  <span className="font-mono tabular-nums">{progress.layers_done}/{progress.layers_total} 层</span>
                                </div>
                                <div className="flex justify-between gap-3">
                                  <span className="text-muted-foreground">大小</span>
                                  <span className="font-mono tabular-nums">{formatBytes(progress.size_bytes)}</span>
                                </div>
                                {progress.rate_bytes_per_sec ? (
                                  <div className="flex justify-between gap-3">
                                    <span className="text-muted-foreground">速率</span>
                                    <span className="font-mono tabular-nums">≈ {formatBytes(progress.rate_bytes_per_sec)}/s</span>
                                  </div>
                                ) : null}
                              </div>
                              {progress.architectures.length > 0 && (
                                <div className="mt-2 border-t border-dashed border-border pt-1.5">
                                  <div className="mb-1 text-muted-foreground">架构</div>
                                  <div className="flex flex-wrap gap-1">
                                    {progress.architectures.map((arch) => (
                                      <span key={arch} className="rounded-sm border border-info/30 bg-info/10 px-1.5 py-px text-[10px] text-info">
                                        {arch.replace(/^linux\//, '')}
                                      </span>
                                    ))}
                                  </div>
                                </div>
                              )}
                            </div>
                          </HoverCardContent>
                        </HoverCard>
                      ) : null}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      <div className="flex min-h-11 shrink-0 flex-wrap items-center justify-between gap-2 border-t bg-muted/20 px-3 py-1.5 text-xs text-muted-foreground sm:px-4">
        <span className="font-mono tabular-nums">{startItem}–{endItem} / {totalResults}</span>
        {total > 0 && (
          <div className="flex items-center gap-1.5">
            {totalPages > 1 && (
              <>
                <Button variant="ghost" size="icon-xs" aria-label="上一页" title="上一页" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
                  <ChevronLeftIcon />
                </Button>
                <span className="font-mono tabular-nums">{page}/{totalPages}</span>
                <Button variant="ghost" size="icon-xs" aria-label="下一页" title="下一页" disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}>
                  <ChevronRightIcon />
                </Button>
              </>
            )}
            <Select value={String(pageSize)} onValueChange={(value) => onPageSizeChange(Number(value))}>
              <SelectTrigger aria-label="每页数量" size="sm" className="ml-1 shrink-0">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {PAGE_SIZES.map((size) => <SelectItem key={size} value={String(size)}>{size} 条/页</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
        )}
      </div>

      {selectedIds.size > 0 && (
        <div data-batch-bar className="absolute bottom-14 left-1/2 z-20 flex max-w-[calc(100%-1.5rem)] -translate-x-1/2 flex-wrap items-center justify-center gap-1.5 rounded-lg border bg-popover px-3 py-2 shadow-lg">
          <span className="mr-0.5 font-mono text-xs font-semibold text-primary tabular-nums">已选 {selectedIds.size}</span>
          <Button size="xs" disabled={batchPending} onClick={onBatchRun} title="入队选中的任务">批量运行</Button>
          <Button variant="outline" size="xs" disabled={batchPending} onClick={onBatchCancel}>批量取消</Button>
          <Button variant="destructive" size="xs" disabled={batchPending} onClick={onBatchDelete}>批量删除</Button>
          <Button variant="ghost" size="xs" onClick={onClearSelection}>取消选择</Button>
        </div>
      )}
    </section>
  );
}
