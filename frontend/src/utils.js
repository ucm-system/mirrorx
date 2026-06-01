/** Shared utility functions. */

export function fmt(dateStr) {
  if (!dateStr) return '-';
  return new Date(dateStr).toLocaleString();
}

export function truncate(str, len = 38) {
  if (!str) return '';
  return str.length > len ? str.slice(0, len) + '\u2026' : str;
}
