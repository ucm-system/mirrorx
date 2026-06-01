import { useState, useEffect } from 'react';
import { api } from '../api';

// 默认目标 registry 前缀
const DEFAULT_TARGET_REGISTRY = 'registry.dev.huawei.com/flash_stor';

const DEFAULT_FORM = {
  source_image: '',
  target_image: '',
  schedule: '0 2 * * *',
  task_type: 'once',  // 默认为单次任务
  status: 'active',
  src_tls_verify: false,  // 新建时默认跳过 TLS 验证
  dest_tls_verify: false, // 新建时默认跳过 TLS 验证
};

// 从源镜像提取镜像名+tag（只保留最后一部分）
// 例如: docker.1ms.run/registry/etcd:latest → etcd:latest
// 例如: docker.io/library/nginx:latest → nginx:latest
// 例如: myrepo/myimage:v1 → myimage:v1
function extractImageName(sourceImage) {
  if (!sourceImage || typeof sourceImage !== 'string') return '';
  const trimmed = sourceImage.trim();
  if (!trimmed) return '';

  // 按 / 分割，取最后一部分
  const parts = trimmed.split('/');
  const lastPart = parts[parts.length - 1];

  // 确保包含镜像名和tag
  return lastPart || '';
}

// 自动生成目标镜像
function generateTargetImage(sourceImage) {
  const imageName = extractImageName(sourceImage);
  if (!imageName) return '';
  return `${DEFAULT_TARGET_REGISTRY}/${imageName}`;
}

// 批量模式：解析多个源镜像（每行一个）
function parseBatchSources(text) {
  if (!text || typeof text !== 'string') return [];
  return text.split('\n')
    .map(line => line.trim())
    .filter(line => line && !line.startsWith('#')); // 过滤空行和注释
}

export default function TaskForm({ task, onClose, onSave }) {
  const [mode, setMode] = useState('single'); // 'single' or 'batch'
  const [form, setForm] = useState(task || DEFAULT_FORM);
  const [batchText, setBatchText] = useState(''); // 批量导入文本
  const [batchTargetRegistry, setBatchTargetRegistry] = useState(DEFAULT_TARGET_REGISTRY);
  const [errors, setErrors] = useState({});
  const [loading, setLoading] = useState(false);
  const [userEditedTarget, setUserEditedTarget] = useState(!!task); // 编辑模式不自动填充
  const [closing, setClosing] = useState(false);

  const isEdit = !!task;
  const isOnce = form.task_type === 'once';

  // 处理关闭逻辑（带动画）
  function handleClose() {
    setClosing(true);
    setTimeout(() => {
      onClose();
    }, 200);
  }

  // ESC 键关闭
  useEffect(() => {
    function handleKeyDown(e) {
      if (e.key === 'Escape') handleClose();
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  function set(key) {
    return (e) => {
      const val = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
      setForm((prev) => ({ ...prev, [key]: val }));

      // 标记用户手动编辑了目标镜像
      if (key === 'target_image') {
        setUserEditedTarget(true);
      }
    };
  }

  // 监听源镜像变化，自动填充目标镜像（仅新建模式）
  useEffect(() => {
    if (isEdit || userEditedTarget) return;

    const target = generateTargetImage(form.source_image);
    if (target) {
      setForm((prev) => ({ ...prev, target_image: target }));
    }
  }, [form.source_image, isEdit, userEditedTarget]);

  function validate() {
    const errs = {};
    if (mode === 'single') {
      if (!form.source_image.trim()) errs.source_image = '请输入源镜像';
      if (!form.target_image.trim()) errs.target_image = '请输入目标镜像';
      if (!isOnce && !form.schedule.trim()) errs.schedule = '请输入调度表达式';
    } else {
      // 批量模式验证
      const sources = parseBatchSources(batchText);
      if (sources.length === 0) errs.batchText = '请输入至少一个源镜像';
      if (!batchTargetRegistry.trim()) errs.batchTargetRegistry = '请输入目标仓库地址';
    }
    setErrors(errs);
    return Object.keys(errs).length === 0;
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!validate()) return;
    setLoading(true);
    try {
      if (mode === 'single') {
        const payload = { ...form };
        if (isOnce) { payload.schedule = null; payload.status = 'active'; }
        if (payload.schedule === '') payload.schedule = null;
        if (isEdit) await api.updateTask(task.id, payload);
        else await api.createTask(payload);
        onSave();
      } else {
        // 批量创建 — 使用 batch API，一次请求完成
        const sources = parseBatchSources(batchText);
        const tasks = sources.map((source) => {
          const imageName = extractImageName(source);
          return {
            source_image: source,
            target_image: `${batchTargetRegistry}/${imageName}`,
            task_type: 'once',
            status: 'active',
            src_tls_verify: false,
            dest_tls_verify: false,
            schedule: '',
          };
        });

        try {
          const result = await api.batchCreateTasks(tasks);
          if (result.total_failed > 0) {
            const errorMsg = `成功创建 ${result.total_created} 个任务，失败 ${result.total_failed} 个`;
            setErrors({ _form: errorMsg });
          }
          // Always trigger refresh if any tasks were created
          if (result.total_created > 0) {
            onSave();
          }
        } catch (err) {
          setErrors({ _form: err.message });
        }
      }
    } catch (err) {
      setErrors({ _form: err.message });
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className={`modal-overlay ${closing ? 'closing' : ''}`}>
      <div className={`modal ${closing ? 'closing' : ''}`} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>{isEdit ? '编辑任务' : '新建同步任务'}</h2>
          <button className="modal-close" onClick={handleClose} aria-label="关闭">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
              <line x1="1" y1="1" x2="13" y2="13" />
              <line x1="13" y1="1" x2="1" y2="13" />
            </svg>
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="modal-body">
            {errors._form && <div className="form-error">{errors._form}</div>}

            {/* 模式切换（仅新建模式） */}
            {!isEdit && (
              <div className="mode-switch">
                <button
                  type="button"
                  className={`mode-btn ${mode === 'single' ? 'active' : ''}`}
                  onClick={() => setMode('single')}
                >
                  单个任务
                </button>
                <button
                  type="button"
                  className={`mode-btn ${mode === 'batch' ? 'active' : ''}`}
                  onClick={() => setMode('batch')}
                >
                  批量导入
                </button>
              </div>
            )}

            {/* 单个任务模式 */}
            {mode === 'single' && (
              <>
                {!isEdit && (
                  <div className="task-type-group">
                    <div className="task-type-option">
                      <input type="radio" name="task_type" id="type_once" value="once" checked={form.task_type === 'once'} onChange={set('task_type')} />
                      <label htmlFor="type_once">
                        <span className="type-title">单次同步</span>
                        <span className="type-desc">手动触发执行</span>
                      </label>
                    </div>
                    <div className="task-type-option">
                      <input type="radio" name="task_type" id="type_scheduled" value="scheduled" checked={form.task_type === 'scheduled'} onChange={set('task_type')} />
                      <label htmlFor="type_scheduled">
                        <span className="type-title">定时同步</span>
                        <span className="type-desc">按 Cron 表达式定期执行</span>
                      </label>
                    </div>
                  </div>
                )}

                <div className="form-group-modal">
                  <label>源镜像 *</label>
                  <input
                    type="text"
                    value={form.source_image}
                    onChange={set('source_image')}
                    placeholder="docker.io/library/nginx:latest"
                    autoFocus={!isEdit}
                  />
                  {errors.source_image && <span className="error">{errors.source_image}</span>}
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={!form.src_tls_verify}
                      onChange={(e) => setForm((prev) => ({ ...prev, src_tls_verify: !e.target.checked }))}
                    />
                    <span>跳过 TLS 验证</span>
                  </label>
                </div>

                <div className="form-group-modal">
                  <label>目标镜像 *</label>
                  <input
                    type="text"
                    value={form.target_image}
                    onChange={set('target_image')}
                    placeholder={isEdit ? 'harbor.local/library/nginx:latest' : `${DEFAULT_TARGET_REGISTRY}/nginx:latest`}
                  />
                  {errors.target_image && <span className="error">{errors.target_image}</span>}
                  {!isEdit && !userEditedTarget && form.target_image && (
                    <span className="auto-fill-hint">已根据源镜像自动生成，可手动修改</span>
                  )}
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={!form.dest_tls_verify}
                      onChange={(e) => setForm((prev) => ({ ...prev, dest_tls_verify: !e.target.checked }))}
                    />
                    <span>跳过 TLS 验证</span>
                  </label>
                </div>

                {!isOnce && (
                  <>
                    <div className="form-row-modal">
                      <div className="form-group-modal">
                        <label>Cron 表达式 *</label>
                        <input type="text" value={form.schedule} onChange={set('schedule')} placeholder="0 2 * * *" />
                        {errors.schedule && <span className="error">{errors.schedule}</span>}
                      </div>
                      <div className="form-group-modal">
                        <label>初始状态</label>
                        <select value={form.status} onChange={set('status')}>
                          <option value="active">立即启用</option>
                          <option value="paused">创建后暂停</option>
                        </select>
                      </div>
                    </div>
                    <div className="cron-help-compact">
                      <code className="cron-format">分 时 日 月 周</code>
                      <div className="cron-examples-inline">
                        <span onClick={() => setForm(p => ({ ...p, schedule: '0 2 * * *' }))}>每天2点</span>
                        <span onClick={() => setForm(p => ({ ...p, schedule: '0 */6 * * *' }))}>每6小时</span>
                        <span onClick={() => setForm(p => ({ ...p, schedule: '0 9 * * 1-5' }))}>工作日9点</span>
                        <span onClick={() => setForm(p => ({ ...p, schedule: '*/30 * * * *' }))}>每30分钟</span>
                      </div>
                    </div>
                  </>
                )}
              </>
            )}

            {/* 批量导入模式 */}
            {mode === 'batch' && (
              <>
                <div className="form-group-modal">
                  <label>源镜像列表 *</label>
                  <textarea
                    value={batchText}
                    onChange={(e) => setBatchText(e.target.value)}
                    placeholder={`每行一个源镜像，支持注释（#开头）\n示例:\ndocker.io/library/nginx:latest\ndocker.io/library/redis:7-alpine\n# docker.io/library/busybox:latest`}
                    rows={8}
                    className="batch-textarea"
                  />
                  {errors.batchText && <span className="error">{errors.batchText}</span>}
                  <div className="batch-info">
                    已输入 <strong>{parseBatchSources(batchText).length}</strong> 个镜像
                  </div>
                </div>

                <div className="form-group-modal">
                  <label>目标仓库地址 *</label>
                  <input
                    type="text"
                    value={batchTargetRegistry}
                    onChange={(e) => setBatchTargetRegistry(e.target.value)}
                    placeholder={DEFAULT_TARGET_REGISTRY}
                  />
                  {errors.batchTargetRegistry && <span className="error">{errors.batchTargetRegistry}</span>}
                  <div className="batch-hint">
                    镜像将自动提取名称并追加到此地址，例如：nginx:latest → {batchTargetRegistry || DEFAULT_TARGET_REGISTRY}/nginx:latest
                  </div>
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={true}
                      readOnly
                    />
                    <span>跳过 TLS 验证（批量导入默认开启）</span>
                  </label>
                </div>

                <div className="batch-settings">
                  <div className="batch-setting-item">
                    <span className="setting-label">任务类型：</span>
                    <span className="setting-value">单次同步（手动触发）</span>
                  </div>
                  <div className="batch-setting-item">
                    <span className="setting-label">初始状态：</span>
                    <span className="setting-value">立即启用</span>
                  </div>
                </div>
              </>
            )}
          </div>

          <div className="modal-footer">
            <button type="button" className="btn btn-ghost" onClick={handleClose}>取消</button>
            <button type="submit" className="btn btn-primary" disabled={loading}>
              {loading ? '保存中...' : isEdit ? '更新' : mode === 'batch' ? `批量创建 ${parseBatchSources(batchText).length} 个任务` : isOnce ? '创建并执行' : '创建'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}