/** React Query hooks for task data management. */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import type { SyncTask, TaskCreate, TaskUpdate, PaginatedTasks, SyncLog } from '@/types';

// ── Query Keys ────────────────────────────────────────────────

export const taskKeys = {
  all: ['tasks'] as const,
  list: (filters?: Record<string, string>) => [...taskKeys.all, 'list', filters] as const,
  detail: (id: number) => [...taskKeys.all, 'detail', id] as const,
  logs: (id: number, limit?: number) => [...taskKeys.all, 'logs', id, limit] as const,
};

// ── Queries ───────────────────────────────────────────────────

export function useTasks(filters?: Record<string, string>) {
  return useQuery({
    queryKey: taskKeys.list(filters),
    queryFn: () => apiClient.listTasks(filters),
    staleTime: 10000, // 10 seconds
    refetchInterval: (query) => {
      // Auto-refresh when any task is running
      const data = query.state.data as PaginatedTasks | undefined;
      if (data?.items?.some((t: SyncTask) => t.last_status === 'running')) {
        return 10000; // 10 seconds
      }
      return false;
    },
  });
}

export function useTask(id: number) {
  return useQuery({
    queryKey: taskKeys.detail(id),
    queryFn: () => apiClient.getTask(id),
    enabled: id > 0,
  });
}

export function useTaskLogs(id: number, limit = 50) {
  return useQuery({
    queryKey: taskKeys.logs(id, limit),
    queryFn: () => apiClient.getLogs(id, limit),
    enabled: id > 0,
    refetchInterval: (query) => {
      // Auto-refresh when task is running
      const logs = query.state.data as SyncLog[] | undefined;
      if (logs?.some((l: SyncLog) => l.status === 'running')) {
        return 3000; // 3 seconds
      }
      return false;
    },
  });
}

// ── Mutations ─────────────────────────────────────────────────

export function useCreateTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: TaskCreate) => apiClient.createTask(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useUpdateTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: TaskUpdate }) =>
      apiClient.updateTask(id, data),
    onSuccess: (_, { id }) => {
      queryClient.invalidateQueries({ queryKey: taskKeys.detail(id) });
      queryClient.invalidateQueries({ queryKey: taskKeys.list() });
    },
  });
}

export function useDeleteTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteTask(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}

export function useRunTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.runTask(id),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: taskKeys.detail(id) });
      queryClient.invalidateQueries({ queryKey: taskKeys.logs(id) });
    },
  });
}

export function usePauseTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.pauseTask(id),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: taskKeys.detail(id) });
      queryClient.invalidateQueries({ queryKey: taskKeys.list() });
    },
  });
}

export function useResumeTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.resumeTask(id),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: taskKeys.detail(id) });
      queryClient.invalidateQueries({ queryKey: taskKeys.list() });
    },
  });
}

export function useBatchRun() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.batchRun(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: taskKeys.all });
    },
  });
}