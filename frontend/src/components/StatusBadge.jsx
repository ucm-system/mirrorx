import React from 'react';

const STATUS_MAP = {
  active: ['活跃', 'badge-active'],
  queued: ['排队中', 'badge-queued'],
  paused: ['已暂停', 'badge-paused'],
  success: ['成功', 'badge-success'],
  failed: ['失败', 'badge-failed'],
  running: ['执行中', 'badge-running'],
  completed: ['已完成', 'badge-completed'],
  scheduled: ['已调度', 'badge-scheduled'],
};

export default function StatusBadge({ status }) {
  const [label, cls] = STATUS_MAP[status] || [status, ''];
  return <span className={`badge ${cls}`}>{label}</span>;
}
