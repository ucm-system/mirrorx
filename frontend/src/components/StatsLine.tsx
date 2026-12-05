/** Compact inline task counts; deliberately not a card dashboard. */

import { ArrowDownToLineIcon } from 'lucide-react';

import { useAnimatedNumber } from '@/hooks/useAnimatedNumber';
import { formatBytes } from '@/lib/format';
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
    <span className="flex items-baseline gap-1.5 whitespace-nowrap">
      <span className="text-xs text-muted-foreground">{label}</span>
      <b
        className={cn(
          'font-mono text-sm font-semibold tabular-nums',
          className ?? 'text-foreground',
        )}
      >
        {display}
      </b>
    </span>
  );
}

function Divider() {
  return <span aria-hidden className="hidden h-3 w-px bg-border sm:block" />;
}

export function StatsLine({
  stats,
  loading,
  childrenStats,
  parentId,
  serviceState,
}: {
  stats?: StatsResponse | null;
  loading?: boolean;
  childrenStats?: ChildrenStats | null;
  parentId?: string;
  /** Backend health, shown next to the concurrency slots. */
  serviceState?: 'loading' | 'ok' | 'error';
}) {
  if (loading) {
    return (
      <div className="mt-3 flex items-center gap-3" aria-hidden>
        <Skeleton className="h-4 w-72 max-w-full" />
      </div>
    );
  }

  if (childrenStats) {
    const cs = childrenStats;
    return (
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5" aria-label="子任务统计">
        <Stat value={cs.total} label="子任务" />
        <Divider />
        <Stat value={cs.running} label="执行中" className="text-info" />
        <Divider />
        <Stat value={cs.queued} label="排队" className="text-warning" />
        <Divider />
        <Stat value={cs.success} label="成功" className="text-success" />
        <Divider />
        <Stat value={cs.failed} label="失败" className="text-destructive" />
        {parentId ? (
          <span className="ml-auto font-mono text-[11px] text-muted-foreground tabular-nums">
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
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5" aria-label="任务统计">
      <Stat value={stats.total} label="任务" />
      <Divider />
      <Stat value={stats.running} label="同步中" className="text-info" />
      <Divider />
      <Stat value={stats.queued} label="排队" className="text-warning" />
      <Divider />
      <Stat value={stats.success} label="成功" className="text-success" />
      <Divider />
      <Stat value={stats.failed} label="失败" className="text-destructive" />
      <span className="ml-auto flex items-center gap-2 whitespace-nowrap text-xs text-muted-foreground">
        <span
          aria-hidden
          className={cn(
            'size-1.5 rounded-full',
            concurrency.currently_running > 0 ? 'bg-info animate-status-pulse' : 'bg-success',
          )}
        />
        <span className="font-mono tabular-nums">
          槽位 {concurrency.currently_running}/{concurrency.max_concurrent}
        </span>
        {/* 网卡式真实吞吐（/proc/net/dev 采样；非 Linux 下不可用则隐藏） */}
        {stats?.network?.rx_bps != null && stats.network.rx_bps > 0 && (
          <>
            <span aria-hidden className="text-border">·</span>
            <span
              className="flex items-center gap-1 font-mono tabular-nums text-info"
              title="容器网络吞吐（真实速率，含管理流量）"
            >
              <ArrowDownToLineIcon className="size-3" />
              {formatBytes(stats.network.rx_bps)}/s
            </span>
          </>
        )}
        {stats?.network?.tx_bps != null && stats.network.tx_bps > 0 && (
          <span
            className="font-mono tabular-nums text-info"
            title="容器网络吞吐（推送到目标仓库）"
          >
            ↑ {formatBytes(stats.network.tx_bps)}/s
          </span>
        )}
        {serviceState && (
          <>
            <span aria-hidden className="text-border">·</span>
            <span className="flex items-center gap-1.5">
              <span
                aria-hidden
                className={cn(
                  'size-1.5 rounded-full',
                  serviceState === 'error' ? 'bg-destructive' : serviceState === 'loading' ? 'bg-warning' : 'bg-success',
                )}
              />
              {serviceState === 'error' ? '服务不可达' : serviceState === 'loading' ? '检查服务…' : '服务正常'}
            </span>
          </>
        )}
      </span>
    </div>
  );
}
