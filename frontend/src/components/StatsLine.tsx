/** 计数条：stats 内联文字化（数字 250ms 缓动，可打断；mono + tabular-nums）。 */

import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import type { ChildrenStats, StatsResponse } from '@/types';

function Stat({
  value,
  label,
  className,
}: {
  value: number;
  label: string;
  className?: string;
}) {
  const display = useAnimatedNumber(value);
  return (
    <span className="flex items-center gap-1">
      <b
        className={cn(
          'font-mono text-[13px] font-semibold tabular-nums',
          className ?? 'text-foreground',
        )}
      >
        {display}
      </b>
      {label}
    </span>
  );
}

export function StatsLine({
  stats,
  loading,
  childrenStats,
  parentId,
}: {
  stats?: StatsResponse | null;
  loading?: boolean;
  childrenStats?: ChildrenStats | null;
  parentId?: string;
}) {
  if (loading) {
    return (
      <div className="flex shrink-0 items-center gap-3 px-5 py-2" aria-hidden>
        <Skeleton className="h-4 w-72" />
      </div>
    );
  }

  if (childrenStats) {
    const cs = childrenStats;
    return (
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 px-5 py-2 text-[13px] text-muted-foreground">
        <Stat value={cs.total} label="子任务" />
        <span className="text-border">·</span>
        <Stat value={cs.running} label="执行中" className="text-info" />
        <span className="text-border">·</span>
        <Stat value={cs.queued} label="排队" className="text-warning" />
        <span className="text-border">·</span>
        <Stat value={cs.success} label="成功" className="text-success" />
        <span className="text-border">·</span>
        <Stat value={cs.failed} label="失败" className="text-destructive" />
        {parentId ? (
          <span className="font-mono text-xs text-muted-foreground tabular-nums">
            父任务 #{parentId}
          </span>
        ) : null}
      </div>
    );
  }

  if (!stats) return null;

  const concurrency = stats.concurrency ?? {
    max_concurrent: 3,
    currently_running: stats.running,
    slots_available: 3 - stats.running,
  };

  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 px-5 py-2 text-[13px] text-muted-foreground">
      <Stat value={stats.total} label="任务" />
      <span className="text-border">·</span>
      <Stat value={stats.running} label="同步中" className="text-info" />
      <span className="text-border">·</span>
      <Stat value={stats.queued} label="排队" className="text-warning" />
      <span className="text-border">·</span>
      <Stat value={stats.success} label="成功" className="text-success" />
      <span className="text-border">·</span>
      <Stat value={stats.failed} label="失败" className="text-destructive" />
      <span className="text-border">·</span>
      <span className="font-mono text-[13px] tabular-nums">
        槽位 {concurrency.currently_running}/{concurrency.max_concurrent}
      </span>
    </div>
  );
}
