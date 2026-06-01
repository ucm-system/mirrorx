import { useState } from 'react';
import { FolderSimple, Play, Pause, FileText, PencilSimple, Trash } from '@phosphor-icons/react';
import { api } from '../api';
import { fmt, truncate } from '../utils';
import StatusBadge from './StatusBadge';
import TaskForm from './TaskForm';
import LogViewer from './LogViewer';
import Pagination from './Pagination';

export default function TaskList({
  tasks,
  loading,
  pageLoading,
  pagination,
  filters,
  onRefresh,
  onFilterChange,
  onPageChange,
  onPageSizeChange,
  showToast
}) {
  const [showCreate, setShowCreate] = useState(false);
  const [editTask, setEditTask] = useState(null);
  const [logTaskId, setLogTaskId] = useState(null);
  const [actionLoading, setActionLoading] = useState({});

  const taskList = Array.isArray(tasks) ? tasks : [];

  // No more local filtering - backend handles it

  function isLoading(id) {
    return !!actionLoading[id];
  }

  async function runAction(id, action, successMsg) {
    setActionLoading((prev) => ({ ...prev, [id]: true }));
    try {
      await action(id);
      showToast(successMsg, 'success');
      onRefresh();
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setActionLoading((prev) => ({ ...prev, [id]: false }));
    }
  }

  async function handleDelete(id) {
    if (!confirm(`确定删除任务 #${id}？此操作不可撤销。`)) return;
    setActionLoading((prev) => ({ ...prev, [id]: true }));
    try {
      await api.deleteTask(id);
      showToast(`任务 #${id} 已删除`, 'success');
      onRefresh();
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setActionLoading((prev) => ({ ...prev, [id]: false }));
    }
  }

  return (
    <>
      <header>
        <h1>同步任务</h1>
        <button
          className="btn btn-primary"
          onClick={() => setShowCreate(true)}
          disabled={loading}
        >
          + 新建任务
        </button>
      </header>

      {pagination.total > 0 && (
        <div className="filters">
          <input
            type="text"
            className="filter-search"
            placeholder="搜索镜像..."
            value={filters.search}
            onChange={(e) => onFilterChange({ ...filters, search: e.target.value })}
          />
          <select
            className="filter-select"
            value={filters.result}
            onChange={(e) => onFilterChange({ ...filters, result: e.target.value })}
          >
            <option value="">全部结果</option>
            <option value="queued">排队中</option>
            <option value="running">执行中</option>
            <option value="success">成功</option>
            <option value="failed">失败</option>
          </select>
          <select
            className="filter-select"
            value={filters.taskType}
            onChange={(e) => onFilterChange({ ...filters, taskType: e.target.value })}
          >
            <option value="">全部类型</option>
            <option value="scheduled">定时任务</option>
            <option value="once">一次性</option>
          </select>
        </div>
      )}

      {/* 分页加载时显示顶部进度条，不切换整个UI */}
      {pageLoading && !loading && (
        <div className="page-loading-bar">
          <div className="loading-progress"></div>
        </div>
      )}

      {loading ? (
        <div className="loading">加载中...</div>
      ) : taskList.length === 0 ? (
        <div className="empty">
          <div className="empty-icon">
            <FolderSimple size={56} weight="thin" />
          </div>
          <p>{pagination.total === 0 ? '暂无同步任务' : '当前页无数据'}</p>
          <p className="hint">点击 <strong>+ 新建任务</strong> 创建第一个同步任务</p>
        </div>
      ) : (
        <div className={`table-wrapper ${pageLoading ? 'table-loading' : ''}`}>
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>类型</th>
                <th>源镜像</th>
                <th>目标镜像</th>
                <th>调度</th>
                <th>上次执行</th>
                <th>结果</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {taskList.map((task) => (
                <tr key={task.id}>
                  <td style={{ textAlign: 'center', fontWeight: 600, color: 'var(--text-muted)' }}>#{task.id}</td>
                  <td>
                    <span className={`badge ${task.task_type === 'once' ? 'badge-once' : 'badge-scheduled'}`}>
                      {task.task_type === 'once' ? '单次' : '定时'}
                    </span>
                  </td>
                  <td title={task.source_image} style={{ color: 'var(--text-secondary)' }}>
                    {truncate(task.source_image, 36)}
                  </td>
                  <td title={task.target_image} style={{ color: 'var(--text-secondary)' }}>
                    {truncate(task.target_image, 36)}
                  </td>
                  <td className="cron-cell">
                    {task.task_type === 'once' ? (
                      <span style={{ color: 'var(--text-muted)' }}>-</span>
                    ) : (
                      <code>{task.schedule}</code>
                    )}
                  </td>
                  <td style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>{fmt(task.last_run_time)}</td>
                  <td>
                    {task.last_status ? <StatusBadge status={task.last_status} /> : <span style={{ color: 'var(--text-muted)' }}>-</span>}
                  </td>
                  <td>
                    <div className="actions">
                      {/* 主要操作: 执行 */}
                      <button
                        className="btn btn-action btn-execute btn-sm"
                        onClick={() => runAction(task.id, api.runTask, '同步已开始')}
                        disabled={isLoading(task.id)}
                        title="执行同步"
                      >
                        <Play size={14} weight="bold" />
                      </button>

                      {/* 暂停/恢复 */}
                      {task.status === 'active' && task.task_type !== 'once' ? (
                        <button
                          className="btn btn-action btn-secondary-action btn-sm"
                          onClick={() => runAction(task.id, api.pauseTask, '已暂停')}
                          disabled={isLoading(task.id)}
                          title="暂停"
                        >
                          <Pause size={14} weight="bold" />
                        </button>
                      ) : task.status === 'paused' ? (
                        <button
                          className="btn btn-action btn-secondary-action btn-sm"
                          onClick={() => runAction(task.id, api.resumeTask, '已恢复')}
                          disabled={isLoading(task.id)}
                          title="恢复"
                        >
                          <Play size={14} weight="bold" />
                        </button>
                      ) : null}

                      {/* 日志 */}
                      <button
                        className="btn btn-action btn-secondary-action btn-sm"
                        onClick={() => setLogTaskId(task.id)}
                        title="查看日志"
                      >
                        <FileText size={14} weight="bold" />
                      </button>

                      {/* 编辑 */}
                      <button
                        className="btn btn-action btn-secondary-action btn-sm"
                        onClick={() => setEditTask(task)}
                        title="编辑"
                      >
                        <PencilSimple size={14} weight="bold" />
                      </button>

                      {/* 删除 */}
                      <button
                        className="btn btn-action btn-danger btn-sm"
                        onClick={() => handleDelete(task.id)}
                        disabled={isLoading(task.id)}
                        title="删除"
                      >
                        <Trash size={14} weight="bold" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      {!loading && taskList.length > 0 && (
        <Pagination
          pagination={pagination}
          onPageChange={onPageChange}
          onPageSizeChange={onPageSizeChange}
        />
      )}

      {showCreate && (
        <TaskForm
          onClose={() => setShowCreate(false)}
          onSave={() => { setShowCreate(false); showToast('任务已创建', 'success'); onRefresh(); }}
        />
      )}
      {editTask && (
        <TaskForm
          task={editTask}
          onClose={() => setEditTask(null)}
          onSave={() => { setEditTask(null); showToast('任务已更新', 'success'); onRefresh(); }}
        />
      )}
      {logTaskId && <LogViewer taskId={logTaskId} onClose={() => setLogTaskId(null)} />}
    </>
  );
}