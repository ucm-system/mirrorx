import { useState, useEffect, useCallback, useRef } from 'react';
import { Sun, Moon } from '@phosphor-icons/react';
import { api } from './api';
import TaskList from './components/TaskList';

export default function App() {
  const [tasks, setTasks] = useState([]);
  const [loading, setLoading] = useState(true); // 初始加载状态
  const [pageLoading, setPageLoading] = useState(false); // 分页加载状态（不切换UI）
  const [toast, setToast] = useState(null);
  const toastTimerRef = useRef(null);
  const [version, setVersion] = useState('');
  const [stats, setStats] = useState(null); // 统计数据（独立接口）
  const [pagination, setPagination] = useState({ page: 1, pageSize: 50, total: 0 });
  const [filters, setFilters] = useState({ search: '', result: '', taskType: '' });
  const [darkMode, setDarkMode] = useState(() => {
    const saved = localStorage.getItem('mirrorx-theme');
    if (saved) return saved === 'dark';
    return window.matchMedia('(prefers-color-scheme: dark)').matches;
  });

  // 加载统计数据（独立接口）
  const loadStats = useCallback(async () => {
    try {
      const statsData = await api.getStats();
      setStats(statsData);
    } catch {
      setStats(null);
    }
  }, []);

  // 加载任务数据，区分初始加载和分页加载
  const loadTasks = useCallback(async (page, pageSize, isInitial = false) => {
    if (isInitial) {
      setLoading(true);
    } else {
      setPageLoading(true);
    }
    try {
      const skip = (page - 1) * pageSize;
      const data = await api.listTasks({
        skip,
        limit: pageSize,
        search: filters.search,
        last_status: filters.result,
        task_type: filters.taskType
      });
      setTasks(data.items || []);
      setPagination({ page, pageSize, total: data.total || 0 });
      // 同时刷新统计数据
      loadStats();
    } catch {
      setTasks([]);
    } finally {
      if (isInitial) {
        setLoading(false);
      } else {
        setPageLoading(false);
      }
    }
  }, [filters.search, filters.result, filters.taskType, loadStats]);

  // Filter change handler - reset to page 1
  const handleFilterChange = useCallback((newFilters) => {
    setFilters(newFilters);
    setPagination(prev => ({ ...prev, page: 1 }));
  }, []);

  // Page change handler - use pageLoading to avoid flash
  const handlePageChange = useCallback((newPage) => {
    loadTasks(newPage, pagination.pageSize, false);
  }, [loadTasks, pagination.pageSize]);

  // Page size change handler - use pageLoading to avoid flash
  const handlePageSizeChange = useCallback((newPageSize) => {
    loadTasks(1, newPageSize, false);
  }, [loadTasks]);

  // Reload with current params - use pageLoading for manual refresh
  const handleRefresh = useCallback(() => {
    loadTasks(pagination.page, pagination.pageSize, false);
  }, [loadTasks, pagination.page, pagination.pageSize]);

  // Initial load - only once
  useEffect(() => {
    loadTasks(1, 50, true); // loadTasks 内部已调用 loadStats
    api.getHealth().then((h) => setVersion(h.version || '')).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Reload when filters change - debounce search input (300ms)
  useEffect(() => {
    // Skip initial effect run (handled by above useEffect)
    if (tasks.length > 0 || pagination.total > 0) {
      const timer = setTimeout(() => {
        loadTasks(1, pagination.pageSize || 50, false);
      }, filters.search ? 300 : 0); // debounce only for search input
      return () => clearTimeout(timer);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters]);

  // Auto-refresh when any task is running
  useEffect(() => {
    const taskList = Array.isArray(tasks) ? tasks : [];
    const hasRunning = taskList.some((t) => t.last_status === 'running');
    if (!hasRunning) return;
    const id = setInterval(() => handleRefresh(), 10000);
    return () => clearInterval(id);
  }, [tasks, handleRefresh]);

  // Dark mode toggle
  useEffect(() => {
    document.documentElement.dataset.theme = darkMode ? 'dark' : 'light';
    localStorage.setItem('mirrorx-theme', darkMode ? 'dark' : 'light');
  }, [darkMode]);

  function showToast(message, type) {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    setToast({ message, type });
    toastTimerRef.current = setTimeout(() => setToast(null), 3000);
  }

  // Use stats from dedicated API endpoint (not computed from current page)
  const taskList = Array.isArray(tasks) ? tasks : [];
  const total = stats?.total ?? pagination.total ?? 0;
  const queued = stats?.queued ?? 0;
  const successCount = stats?.success ?? 0;
  const failedCount = stats?.failed ?? 0;
  const concurrency = stats?.concurrency ?? { max_concurrent: 3, currently_running: 0, slots_available: 3 };

  return (
    <div>
      <div className="topbar">
        <div className="topbar-inner">
          <div className="topbar-brand">
            <img src="/icon.svg" alt="MirrorX" />
            <span>MirrorX</span>
          </div>
          <div className="topbar-actions">
            <button
              className="theme-toggle"
              onClick={() => setDarkMode(!darkMode)}
              title={darkMode ? '切换浅色' : '切换深色'}
              aria-label={darkMode ? '切换到浅色模式' : '切换到深色模式'}
            >
              {darkMode ? <Sun weight="bold" /> : <Moon weight="bold" />}
            </button>
            {version && <span className="topbar-version">v{version}</span>}
          </div>
        </div>
      </div>

      <div className="container">
        {/* 初始加载时显示骨架屏，分页时保持stats显示 */}
        {loading ? (
          <div className="stats-skeleton">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="stat-card" style={{ pointerEvents: 'none' }}>
                <div className="skeleton" />
                <div>
                  <div className="skeleton skeleton-text" />
                  <div className="skeleton skeleton-label" />
                </div>
              </div>
            ))}
          </div>
        ) : stats && total > 0 && (
          <div className="stats">
            <div className="stat-card">
              <div className="stat-icon total">
                <svg width="18" height="18" viewBox="0 0 16 16" fill="none"><rect x="2" y="2" width="5" height="5" rx="1" fill="currentColor" opacity="0.8"/><rect x="9" y="2" width="5" height="5" rx="1" fill="currentColor" opacity="0.5"/><rect x="2" y="9" width="5" height="5" rx="1" fill="currentColor" opacity="0.5"/><rect x="9" y="9" width="5" height="5" rx="1" fill="currentColor" opacity="0.25"/></svg>
              </div>
              <div>
                <div className="stat-value">{total}</div>
                <div className="stat-label">总任务</div>
              </div>
            </div>
            <div className="stat-card">
              <div className="stat-icon queued">
                <svg width="18" height="18" viewBox="0 0 16 16" fill="none"><polygon points="5,3 14,8 5,13" fill="currentColor"/></svg>
              </div>
              <div>
                <div className="stat-value">{queued}</div>
                <div className="stat-label">排队中</div>
              </div>
            </div>
            <div className="stat-card">
              <div className="stat-icon success">
                <svg width="18" height="18" viewBox="0 0 16 16" fill="none"><polyline points="3,8 6.5,11.5 13,4.5" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"/></svg>
              </div>
              <div>
                <div className="stat-value">{successCount}</div>
                <div className="stat-label">成功</div>
              </div>
            </div>
            <div className="stat-card">
              <div className="stat-icon failed">
                <svg width="18" height="18" viewBox="0 0 16 16" fill="none"><line x1="4" y1="4" x2="12" y2="12" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"/><line x1="12" y1="4" x2="4" y2="12" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"/></svg>
              </div>
              <div>
                <div className="stat-value">{failedCount}</div>
                <div className="stat-label">失败</div>
              </div>
            </div>
            {/* 并发状态卡片 */}
            <div className="stat-card">
              <div className="stat-icon running">
                <svg width="18" height="18" viewBox="0 0 16 16" fill="none">
                  <circle cx="8" cy="8" r="6" stroke="currentColor" strokeWidth="2" fill="none"/>
                  <path d="M8 4 L8 8 L11 11" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>
                </svg>
              </div>
              <div>
                <div className="stat-value">{concurrency.currently_running}/{concurrency.max_concurrent}</div>
                <div className="stat-label">同步中</div>
              </div>
            </div>
          </div>
        )}

        <TaskList
          tasks={tasks}
          loading={loading}
          pageLoading={pageLoading}
          pagination={pagination}
          filters={filters}
          onRefresh={handleRefresh}
          onFilterChange={handleFilterChange}
          onPageChange={handlePageChange}
          onPageSizeChange={handlePageSizeChange}
          showToast={showToast}
        />

        {toast && (
          <div className={`toast toast-${toast.type}`}>{toast.message}</div>
        )}
      </div>
    </div>
  );
}