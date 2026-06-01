/** Typed API client for MirrorX backend. */

import type { SyncTask, SyncLog, PaginatedTasks, ActionResponse, HealthResponse, CronDescribeResponse, TaskCreate, TaskUpdate } from '@/types';

const BASE_URL = import.meta.env.VITE_API_URL || '/api';
const TIMEOUT_MS = 30000;

// ── Request Helper ─────────────────────────────────────────────

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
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
      const body = await res.json().catch(() => null);
      throw new ApiError(res.status, body);
    }

    const text = await res.text();
    // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
    return text ? JSON.parse(text) : (null as unknown as T);
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err instanceof Error && err.name === 'AbortError') {
      throw new ApiError(408, { error: { code: 'TIMEOUT', message: 'Request timed out' } });
    }
    throw new ApiError(0, { error: { code: 'NETWORK_ERROR', message: 'Cannot connect to server' } });
  } finally {
    clearTimeout(timeoutId);
  }
}

// ── API Error ─────────────────────────────────────────────────

export class ApiError extends Error {
  status: number;
  body: { error: { code: string; message: string; details?: Record<string, unknown> } } | null;

  constructor(status: number, body: { error: { code: string; message: string } } | null) {
    super(body?.error?.message || `API error ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }
}

// ── API Client ────────────────────────────────────────────────

export const apiClient = {
  // ── Tasks ─────────────────────────────────────────────────────
  listTasks: (params: Record<string, string | undefined> = {}): Promise<PaginatedTasks> => {
    const filteredParams: Record<string, string> = {};
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== '') {
        filteredParams[key] = value;
      }
    }
    const qs = new URLSearchParams(filteredParams).toString();
    return request(`/tasks${qs ? '?' + qs : ''}`);
  },

  getTask: (id: number): Promise<SyncTask> => request(`/tasks/${id}`),

  createTask: (data: TaskCreate): Promise<SyncTask> =>
    request('/tasks', { method: 'POST', body: JSON.stringify(data) }),

  updateTask: (id: number, data: TaskUpdate): Promise<SyncTask> =>
    request(`/tasks/${id}`, { method: 'PUT', body: JSON.stringify(data) }),

  deleteTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}`, { method: 'DELETE' }),

  // ── Actions ───────────────────────────────────────────────────
  runTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/run`, { method: 'POST' }),

  pauseTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/pause`, { method: 'POST' }),

  resumeTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/resume`, { method: 'POST' }),

  batchRun: (): Promise<ActionResponse> =>
    request('/tasks/batch-run', { method: 'POST' }),

  // ── Logs ──────────────────────────────────────────────────────
  getLogs: (id: number, limit = 50): Promise<SyncLog[]> =>
    request(`/tasks/${id}/logs?limit=${limit}`),

  // ── Cron ──────────────────────────────────────────────────────
  describeCron: (expr: string): Promise<CronDescribeResponse> =>
    request(`/tasks/cron/describe?expr=${encodeURIComponent(expr)}`),

  // ── Health ────────────────────────────────────────────────────
  getHealth: (): Promise<HealthResponse> => request('/health'),
};