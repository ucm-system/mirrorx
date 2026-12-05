/** Typed API client for the MirrorX backend. */

import type {
  ActionResponse,
  BatchActionResponse,
  BatchCreateResponse,
  CronDescribeResponse,
  HealthResponse,
  ListTasksParams,
  PaginatedTasks,
  StatsResponse,
  SyncLog,
  SyncTask,
  TaskCreate,
  TaskUpdate,
} from '@/types';

const BASE_URL = import.meta.env.VITE_API_URL || '/api';
const TIMEOUT_MS = 30000;

// ── Request Helper ─────────────────────────────────────────────

/** Preserve the original detail for callers while deriving a readable message. */
function extractDetail(body: unknown): unknown {
  if (body !== null && typeof body === 'object' && 'detail' in body) {
    return (body as { detail: unknown }).detail;
  }
  return body;
}

function validationMessage(detail: unknown[]): string {
  return detail
    .map((item) => {
      if (item && typeof item === 'object') {
        const value = item as { loc?: unknown[]; msg?: unknown; message?: unknown };
        const field = value.loc?.filter((part) => part !== 'body').join('.');
        const message = value.msg ?? value.message;
        if (typeof message === 'string') return field ? `${field}: ${message}` : message;
      }
      return String(item);
    })
    .join('；');
}

function errorMessage(status: number, body: unknown, detail: unknown): string {
  if (status === 429) return '请求过于频繁，请稍后重试';
  if (body && typeof body === 'object') {
    if ('error' in body) {
      const error = (body as { error: unknown }).error;
      if (error && typeof error === 'object' && 'message' in error) {
        const message = (error as { message: unknown }).message;
        if (typeof message === 'string' && message) return message;
      }
    }
    if ('message' in body) {
      const message = (body as { message: unknown }).message;
      if (typeof message === 'string' && message) return message;
    }
  }
  if (Array.isArray(detail)) return validationMessage(detail);
  if (typeof detail === 'string' && detail) return detail;
  if (status === 404) return '请求的资源不存在或已被删除';
  if (status >= 500) return '服务器暂时不可用，请稍后重试';
  return `请求失败（HTTP ${status}）`;
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;
  readonly code?: string;
  readonly requestId?: string;

  constructor(
    status: number,
    detail: unknown,
    message?: string,
    options: { code?: string; requestId?: string } = {},
  ) {
    super(message ?? (typeof detail === 'string' && detail ? detail : `HTTP ${status}`));
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = options.code;
    this.requestId = options.requestId;
  }
}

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
      const body: unknown = await res.json().catch(() => null);
      const detail = extractDetail(body);
      const domainError =
        body && typeof body === 'object' && 'error' in body
          ? (body as { error: { code?: unknown } }).error
          : null;
      const requestId =
        body && typeof body === 'object' && 'request_id' in body
          ? (body as { request_id?: unknown }).request_id
          : undefined;
      throw new ApiError(res.status, detail, errorMessage(res.status, body, detail), {
        code: typeof domainError?.code === 'string' ? domainError.code : undefined,
        requestId:
          res.headers.get('X-Request-ID') ??
          (typeof requestId === 'string' ? requestId : undefined),
      });
    }

    const text = await res.text();
    return text ? (JSON.parse(text) as T) : (null as unknown as T);
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err instanceof Error && err.name === 'AbortError') {
      throw new ApiError(408, 'Request timed out', '请求超时，请稍后重试');
    }
    throw new ApiError(0, 'Cannot connect to server', '无法连接服务器，请检查网络或服务状态');
  } finally {
    clearTimeout(timeoutId);
  }
}

// ── API Client ────────────────────────────────────────────────

export const apiClient = {
  // ── Tasks ─────────────────────────────────────────────────────
  listTasks: (params: ListTasksParams = {}): Promise<PaginatedTasks> => {
    const search = new URLSearchParams();
    if (params.skip !== undefined) search.set('skip', String(params.skip));
    if (params.limit !== undefined) search.set('limit', String(params.limit));
    if (params.search) search.set('search', params.search);
    if (params.last_status) search.set('last_status', params.last_status);
    if (params.task_type) search.set('task_type', params.task_type);
    if (params.parent_id !== undefined) {
      search.set('parent_id', String(params.parent_id));
    }
    const qs = search.toString();
    return request(`/tasks${qs ? `?${qs}` : ''}`);
  },

  getTask: (id: number): Promise<SyncTask> => request(`/tasks/${id}`),

  getStats: (): Promise<StatsResponse> => request('/tasks/stats'),

  createTask: (data: TaskCreate): Promise<SyncTask> =>
    request('/tasks', { method: 'POST', body: JSON.stringify(data) }),

  batchCreateTasks: (tasks: TaskCreate[]): Promise<BatchCreateResponse> =>
    request('/tasks/batch', {
      method: 'POST',
      body: JSON.stringify({ tasks }),
    }),

  updateTask: (id: number, data: TaskUpdate): Promise<SyncTask> =>
    request(`/tasks/${id}`, { method: 'PUT', body: JSON.stringify(data) }),

  deleteTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}`, { method: 'DELETE' }),

  // ── Actions ───────────────────────────────────────────────────
  runTask: (id: number, opts: { forceFull?: boolean } = {}): Promise<ActionResponse> =>
    request(`/tasks/${id}/run?force_full=${opts.forceFull ? 'true' : 'false'}`, {
      method: 'POST',
    }),

  cancelTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/cancel`, { method: 'POST' }),

  batchRun: (ids: number[]): Promise<BatchActionResponse> =>
    request('/tasks/batch-run', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  batchDelete: (ids: number[]): Promise<BatchActionResponse> =>
    request('/tasks/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  batchCancel: (ids: number[]): Promise<BatchActionResponse> =>
    request('/tasks/batch-cancel', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  cancelAllChildren: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/children/cancel`, { method: 'POST' }),

  deleteAllChildren: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/children/delete`, { method: 'POST' }),

  pauseTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/pause`, { method: 'POST' }),

  resumeTask: (id: number): Promise<ActionResponse> =>
    request(`/tasks/${id}/resume`, { method: 'POST' }),

  // ── Logs ──────────────────────────────────────────────────────
  getLogs: (id: number, limit = 50): Promise<SyncLog[]> =>
    request(`/tasks/${id}/logs?limit=${limit}`),

  // ── Cron ──────────────────────────────────────────────────────
  describeCron: (expr: string): Promise<CronDescribeResponse> =>
    request(`/tasks/cron/describe?expr=${encodeURIComponent(expr)}`),

  // ── Health ────────────────────────────────────────────────────
  getHealth: (): Promise<HealthResponse> => request('/health'),
};
