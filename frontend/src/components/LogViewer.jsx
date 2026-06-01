import { useState, useEffect, useCallback, useRef } from 'react';
import { api } from '../api';
import { fmt } from '../utils';
import StatusBadge from './StatusBadge';

const BASE_URL = import.meta.env.VITE_API_URL || '/api';

export default function LogViewer({ taskId, onClose }) {
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [liveOutput, setLiveOutput] = useState([]);
  const [isDone, setIsDone] = useState(false);
  const eventSourceRef = useRef(null);
  const terminalRef = useRef(null);

  const loadLogs = useCallback(async () => {
    try {
      const data = await api.getLogs(taskId);
      setLogs(data);
    } catch {
      // silently fail
    } finally {
      setLoading(false);
    }
  }, [taskId]);

  useEffect(() => { loadLogs(); }, [loadLogs]);

  // SSE: connect to real-time log stream
  useEffect(() => {
    const url = `${BASE_URL}/tasks/${taskId}/logs/stream`;
    const es = new EventSource(url);
    eventSourceRef.current = es;
    setIsDone(false);

    es.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.done) {
        es.close();
        setIsDone(true);
        loadLogs(); // reload persisted logs
      } else {
        setLiveOutput(prev => [...prev, data.line]);
      }
    };

    es.onerror = () => {
      es.close();
      setIsDone(true);
    };

    return () => { es.close(); };
  }, [taskId, loadLogs]);

  // Auto-scroll terminal to bottom
  useEffect(() => {
    if (terminalRef.current) {
      terminalRef.current.scrollTop = terminalRef.current.scrollHeight;
    }
  }, [liveOutput]);

  // Poll for completed logs as fallback
  useEffect(() => {
    const hasRunning = logs.some((l) => l.status === 'running');
    if (!hasRunning) return;
    const id = setInterval(loadLogs, 5000);
    return () => clearInterval(id);
  }, [logs, loadLogs]);

  // Sort logs: running first, then by started_at descending
  const sortedLogs = [...logs].sort((a, b) => {
    // Running entries always first
    if (a.status === 'running') return -1;
    if (b.status === 'running') return 1;
    // Otherwise sort by started_at descending (newest first)
    return new Date(b.started_at) - new Date(a.started_at);
  });

  // Terminal output component (used inside running log entry)
  const TerminalOutput = () => (
    <div className="terminal-box">
      <div className="terminal-header">
        <div className="terminal-dots">
          <span className="terminal-dot red"></span>
          <span className="terminal-dot yellow"></span>
          <span className="terminal-dot green"></span>
        </div>
        <span className="terminal-title">skopeo output</span>
        {liveOutput.length > 0 && (
          <button
            className="copy-btn"
            onClick={() => navigator.clipboard.writeText(liveOutput.join('\n'))}
            title="复制输出"
          >
            复制
          </button>
        )}
      </div>
      <div className="terminal-body" ref={terminalRef}>
        {liveOutput.length === 0 ? (
          <div style={{ color: '#8b949e' }}>等待输出...</div>
        ) : (
          liveOutput.map((line, i) => (
            <div key={i}>{line}</div>
          ))
        )}
        {!isDone && <span className="typewriter-cursor"></span>}
        {isDone && <div className="terminal-done">同步完成</div>}
      </div>
    </div>
  );

  return (
    <div className="log-viewer" onClick={onClose}>
      <div className="log-panel" onClick={(e) => e.stopPropagation()}>
        <div className="log-header">
          <h2>执行日志（任务 #{taskId}）</h2>
          <button className="modal-close" onClick={onClose}>&times;</button>
        </div>
        <div className="log-content">
          {loading ? (
            <div className="loading">加载中...</div>
          ) : (
            <>
              {sortedLogs.length === 0 && liveOutput.length === 0 ? (
                <div className="no-logs">暂无执行日志</div>
              ) : (
                sortedLogs.map((log) => (
                  <div key={log.id} className="log-entry">
                    <div className="log-entry-header">
                      <StatusBadge status={log.status} />
                      <span>
                        {fmt(log.started_at)}
                        {log.finished_at ? ` → ${fmt(log.finished_at)}` : ''}
                      </span>
                    </div>
                    {/* Show live output inside running log entry */}
                    {log.status === 'running' && <TerminalOutput />}
                    {/* Show persisted output for completed logs */}
                    {log.status !== 'running' && log.output && (
                      <div className="log-output-wrapper">
                        <pre>{log.output}</pre>
                        <button
                          className="copy-btn"
                          onClick={() => navigator.clipboard.writeText(log.output)}
                          title="复制输出"
                        >
                          复制
                        </button>
                      </div>
                    )}
                    {log.error && <div className="error-text">错误：{log.error}</div>}
                  </div>
                ))
              )}

              {/* If SSE started before DB log was created, show a temporary running entry */}
              {sortedLogs.length === 0 && liveOutput.length > 0 && (
                <div className="log-entry">
                  <div className="log-entry-header">
                    <StatusBadge status="running" />
                    <span>正在执行...</span>
                  </div>
                  <TerminalOutput />
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}