/** API client for the MirrorX backend. */

const BASE_URL = import.meta.env.VITE_API_URL || '/api';
const TIMEOUT_MS = 30000;

async function request(path, options = {}) {
  const url = `${BASE_URL}${path}`;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), TIMEOUT_MS);

  try {
    const res = await fetch(url, {
      headers: { 'Content-Type': 'application/json', ...options.headers },
      ...options,
      signal: controller.signal,
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.detail || `HTTP ${res.status}`);
    }
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error('Request timed out');
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

// ── Tasks ───────────────────────────────────────────────────

export const api = {
  listTasks: (params = {}) => {
    const qs = new URLSearchParams(
      Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v != null))
    ).toString();
    return request(`/tasks${qs ? '?' + qs : ''}`);
  },
  getTask: (id) => request(`/tasks/${id}`),
  getStats: () => request('/tasks/stats'),
  createTask: (data) => request('/tasks', { method: 'POST', body: JSON.stringify(data) }),
  batchCreateTasks: (tasks) => request('/tasks/batch', { method: 'POST', body: JSON.stringify({ tasks }) }),
  updateTask: (id, data) =>
    request(`/tasks/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteTask: (id) => request(`/tasks/${id}`, { method: 'DELETE' }),

  // ── Actions ────────────────────────────────────────────────
  runTask: (id) => request(`/tasks/${id}/run`, { method: 'POST' }),
  pauseTask: (id) => request(`/tasks/${id}/pause`, { method: 'POST' }),
  resumeTask: (id) => request(`/tasks/${id}/resume`, { method: 'POST' }),
  batchRun: () => request('/tasks/batch-run', { method: 'POST' }),

  // ── Logs ───────────────────────────────────────────────────
  getLogs: (id, limit = 50) => request(`/tasks/${id}/logs?limit=${limit}`),

  // ── Cron ───────────────────────────────────────────────────
  describeCron: (expr) => request(`/tasks/cron/describe?expr=${encodeURIComponent(expr)}`),

  // ── Health ─────────────────────────────────────────────────
  getHealth: () => request('/health'),
};
