/** API type definitions for MirrorX frontend. */

// ── Enums ─────────────────────────────────────────────────────

export type TaskStatus = 'active' | 'paused' | 'completed';
export type TaskType = 'scheduled' | 'once';
export type LogStatus = 'running' | 'success' | 'failed';

// ── Task Types ────────────────────────────────────────────────

export interface SyncTask {
  id: number;
  source_image: string;
  target_image: string;
  schedule: string;
  task_type: TaskType;
  status: TaskStatus;
  src_tls_verify: boolean;
  dest_tls_verify: boolean;
  last_run_time: string | null;
  last_status: string;
  created_at: string;
  updated_at: string;
}

export interface TaskCreate {
  source_image: string;
  target_image: string;
  schedule?: string;
  task_type?: TaskType;
  status?: TaskStatus;
  src_tls_verify?: boolean;
  dest_tls_verify?: boolean;
}

export interface TaskUpdate {
  source_image?: string;
  target_image?: string;
  schedule?: string;
  task_type?: TaskType;
  status?: TaskStatus;
  src_tls_verify?: boolean;
  dest_tls_verify?: boolean;
}

// ── Log Types ─────────────────────────────────────────────────

export interface SyncLog {
  id: number;
  task_id: number;
  started_at: string;
  finished_at: string | null;
  status: LogStatus;
  output: string;
  error: string;
}

// ── API Response Types ────────────────────────────────────────

export interface PaginatedTasks {
  items: SyncTask[];
  total: number;
  skip: number;
  limit: number;
}

export interface ActionResponse {
  message: string;
  task_id: number | null;
  log_id?: number | null;
}

export interface HealthResponse {
  status: string;
  version: string;
}

export interface CronDescribeResponse {
  expression: string;
  description: string;
}

export interface ApiErrorResponse {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
  request_id?: string;
}

// ── API Error ─────────────────────────────────────────────────

export class ApiError extends Error {
  status: number;
  body: ApiErrorResponse | null;

  constructor(status: number, body: ApiErrorResponse | null) {
    super(body?.error?.message || `API error ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }
}