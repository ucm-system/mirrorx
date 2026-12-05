/** React Query hooks for task data management. */

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';

import { apiClient } from '@/api/client';
import type {
  ListTasksParams,
  PaginatedTasks,
  StatsResponse,
  SyncLog,
  SyncTask,
  TaskCreate,
  TaskUpdate,
} from '@/types';

// ── Query Keys ────────────────────────────────────────────────

export const taskKeys = {
  all: ['tasks'] as const,
  lists: () => [...taskKeys.all, 'list'] as const,
  list: (params: ListTasksParams) => [...taskKeys.lists(), params] as const,
  detail: (id: number) => [...taskKeys.all, 'detail', id] as const,
  stats: () => [...taskKeys.all, 'stats'] as const,
  logs: (id: number, limit = 50) => [...taskKeys.all, 'logs', id, limit] as const,
};

export const healthKey = ['health'] as const;

/** Whether any task on the page is waiting/running (10s auto refresh). */
function hasActiveWork(items: SyncTask[] | undefined): boolean {
  return (
    !!items?.some(
      (t) => t.last_status === 'running' || t.last_status === 'queued',
    )
  );
}

// ── Queries ───────────────────────────────────────────────────

/** Paginated task list. Keeps previous data while refetching, so an error
 * never blanks the table and paging feels instant. */
export function useTasks(params: ListTasksParams, globalActiveWork = false) {
  return useQuery({
    queryKey: taskKeys.list(params),
    queryFn: () => apiClient.listTasks(params),
    placeholderData: keepPreviousData,
    refetchInterval: (query) =>
      globalActiveWork || hasActiveWork((query.state.data as PaginatedTasks | undefined)?.items)
        ? 10000
        : false,
  });
}

/** Global task statistics; refreshes alongside the list while work is active. */
export function useStats() {
  return useQuery({
    queryKey: taskKeys.stats(),
    queryFn: () => apiClient.getStats(),
    refetchInterval: (query) => {
      const stats = query.state.data as StatsResponse | undefined;
      return stats && (stats.running > 0 || stats.queued > 0) ? 10000 : false;
    },
  });
}

export function useHealth() {
  return useQuery({
    queryKey: healthKey,
    queryFn: () => apiClient.getHealth(),
    staleTime: Infinity,
  });
}

/** Single task（子任务视图取父任务详情：详情接口为 repo 父任务附带 children_stats）。 */
export function useTask(id: number | null, activeWork = false) {
  return useQuery({
    queryKey: taskKeys.detail(id ?? 0),
    queryFn: () => apiClient.getTask(id as number),
    enabled: id !== null && id > 0,
    refetchInterval: activeWork ? 5000 : false,
  });
}

/** Persisted execution logs; polls while an entry is still running. */
export function useTaskLogs(id: number | null, limit = 50) {
  return useQuery({
    queryKey: taskKeys.logs(id ?? 0, limit),
    queryFn: () => apiClient.getLogs(id as number, limit),
    enabled: id !== null && id > 0,
    refetchInterval: (query) =>
      (query.state.data as SyncLog[] | undefined)?.some(
        (l) => l.status === 'running',
      )
        ? 5000
        : false,
  });
}

// ── Mutations ─────────────────────────────────────────────────

function useInvalidatingMutation<TData, TVars>(
  mutationFn: (vars: TVars) => Promise<TData>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useCreateTask() {
  return useInvalidatingMutation((data: TaskCreate) =>
    apiClient.createTask(data),
  );
}

export function useBatchCreateTasks() {
  return useInvalidatingMutation((tasks: TaskCreate[]) =>
    apiClient.batchCreateTasks(tasks),
  );
}

export function useUpdateTask() {
  return useInvalidatingMutation(
    ({ id, data }: { id: number; data: TaskUpdate }) =>
      apiClient.updateTask(id, data),
  );
}

export function useDeleteTask() {
  return useInvalidatingMutation((id: number) => apiClient.deleteTask(id));
}

export function useRunTask() {
  return useInvalidatingMutation(
    ({ id, forceFull = false }: { id: number; forceFull?: boolean }) =>
      apiClient.runTask(id, { forceFull }),
  );
}

export function useCancelTask() {
  return useInvalidatingMutation((id: number) => apiClient.cancelTask(id));
}

export function usePauseTask() {
  return useInvalidatingMutation((id: number) => apiClient.pauseTask(id));
}

export function useResumeTask() {
  return useInvalidatingMutation((id: number) => apiClient.resumeTask(id));
}

export function useBatchRun() {
  return useInvalidatingMutation((ids: number[]) => apiClient.batchRun(ids));
}

export function useBatchDelete() {
  return useInvalidatingMutation((ids: number[]) => apiClient.batchDelete(ids));
}

export function useBatchCancel() {
  return useInvalidatingMutation((ids: number[]) => apiClient.batchCancel(ids));
}

export function useCancelAllChildren() {
  return useInvalidatingMutation((id: number) =>
    apiClient.cancelAllChildren(id),
  );
}

export function useDeleteAllChildren() {
  return useInvalidatingMutation((id: number) =>
    apiClient.deleteAllChildren(id),
  );
}
