/** Shared formatting helpers. */

export function fmt(dateStr: string | null | undefined): string {
  if (!dateStr) return '-';
  return new Date(dateStr).toLocaleString();
}

function pad(n: number): string {
  return String(n).padStart(2, '0');
}

/** 台账紧凑时间：当天 → HH:mm:ss；同年 → MM-DD HH:mm；否则全量。 */
export function fmtCompact(dateStr: string | null | undefined): string {
  if (!dateStr) return '—';
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return '—';
  const now = new Date();
  if (d.toDateString() === now.toDateString()) {
    return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }
  const md = `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.getFullYear() === now.getFullYear()) return `${md} ${hm}`;
  return `${d.getFullYear()}-${md} ${hm}`;
}

/** 执行耗时：s / m s / h m；缺数据返回 —。秒位恒补零（如 5m00s）。 */
export function fmtDuration(
  startedAt: string | null | undefined,
  finishedAt: string | null | undefined,
): string {
  if (!startedAt || !finishedAt) return '—';
  const ms = new Date(finishedAt).getTime() - new Date(startedAt).getTime();
  if (!Number.isFinite(ms) || ms < 0) return '—';
  const s = Math.round(ms / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rs = s % 60;
  if (m < 60) return `${m}m${pad(rs)}s`;
  const h = Math.floor(m / 60);
  const rm = m % 60;
  return `${h}h${pad(rm)}m`;
}

/** 字节数紧凑格式：B / KB / MB / GB / TB。 */
export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes || !Number.isFinite(bytes) || bytes <= 0) return '—';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const text = unit === 0 || value >= 100 ? Math.round(value).toString() : value.toFixed(1);
  return `${text} ${units[unit]}`;
}

/**
 * ETA 估算：层数比例 × 已耗时外推剩余时间。
 * skopeo 非 TTY 输出只暴露"层已开始"，进度本身是估算值，因此调用方需带"约"。
 * 返回紧凑格式（如 "2m30s" / ">30m" / "估算中…"），供行内固定宽度槽位使用。
 */
export function formatEta(
  percent: number,
  startedAt: string | null | undefined,
): string {
  if (!startedAt || percent <= 0) return '估算中…';
  const elapsedMs = Date.now() - new Date(startedAt).getTime();
  if (!Number.isFinite(elapsedMs) || elapsedMs <= 0) return '估算中…';
  const remainingSec = Math.round((elapsedMs / 1000 / percent) * (100 - percent));
  if (remainingSec > 30 * 60) return '>30m';
  return formatSeconds(remainingSec);
}

/**
 * 用于进度条和 ETA 的有效百分比。
 *
 * 后端按已开始层的字节权重计算 percent；若该值上报为 0 但 layers_done
 * 已有进展（例如 digest 映射失败），则回退到层数比例，避免界面一直停在
 * 0% 和"估算中…"。回退值沿用后端的 99 上限，完成前不显示 100%。
 */
export function effectiveProgressPercent(progress: {
  percent: number;
  layers_done: number;
  layers_total: number;
}): number {
  const percent = Number.isFinite(progress.percent) ? progress.percent : 0;
  if (percent > 0) return Math.min(100, percent);
  if (progress.layers_total > 0 && progress.layers_done > 0) {
    return Math.min(99, Math.round((progress.layers_done / progress.layers_total) * 100));
  }
  return 0;
}

function formatSeconds(totalSeconds: number): string {
  const s = Math.max(1, Math.round(totalSeconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rs = s % 60;
  if (m < 60) return rs > 0 ? `${m}m${pad(rs)}s` : `${m}m`;
  const h = Math.floor(m / 60);
  const rm = m % 60;
  return rm > 0 ? `${h}h${pad(rm)}m` : `${h}h`;
}
