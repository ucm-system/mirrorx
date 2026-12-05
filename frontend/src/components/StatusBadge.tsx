/**
 * 状态 = 色点 + 语义色文字（状态一律色点/文字，无彩色胶囊堆叠）。
 * 文字用语义 token：Dark 去饱和亮色 / Light 加深色，均 ≥4.5:1。
 * 行状态色点/文字 150ms 过渡；运行中点 pulse（循环动画清单见 index.css）。
 */

import { cn } from '@/lib/utils';

interface StatusMeta {
  label: string;
  color: string;
  pulse?: boolean;
}

const STATUS_MAP: Record<string, StatusMeta> = {
  active: { label: '活跃', color: 'text-success' },
  queued: { label: '排队', color: 'text-warning' },
  paused: { label: '已暂停', color: 'text-paused' },
  success: { label: '成功', color: 'text-success' },
  failed: { label: '失败', color: 'text-destructive' },
  running: { label: '同步中', color: 'text-info', pulse: true },
  cancelled: { label: '已取消', color: 'text-paused' },
  completed: { label: '已完成', color: 'text-paused' },
  scheduled: { label: '已调度', color: 'text-info' },
};

export function StatusBadge({ status }: { status: string }) {
  const meta = STATUS_MAP[status] ?? { label: status, color: 'text-muted-foreground' };
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 text-xs font-medium transition-colors duration-150',
        meta.color,
      )}
    >
      <span
        aria-hidden
        className={cn(
          'size-[7px] shrink-0 rounded-full bg-current transition-colors duration-150',
          meta.pulse && 'animate-status-pulse',
        )}
      />
      {meta.label}
    </span>
  );
}

/** 类型标签：行内纯文字（ink-2）；检查器头部用描边小签（tag）。 */
export function TaskTypeBadge({
  taskType,
  isChild,
  variant = 'text',
}: {
  taskType: string;
  isChild: boolean;
  variant?: 'text' | 'tag';
}) {
  const label = isChild
    ? '子任务'
    : taskType === 'repo'
      ? '仓库'
      : taskType === 'scheduled'
        ? '定时'
        : taskType === 'once'
          ? '单次'
          : taskType;
  if (variant === 'text') {
    return <span className="text-xs text-muted-foreground">{label}</span>;
  }
  return (
    <span className="inline-flex items-center rounded-sm border border-input px-2 py-px text-xs font-normal text-muted-foreground">
      {label}
    </span>
  );
}
