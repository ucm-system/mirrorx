/** Create / edit task dialog (single image, repo sync, batch import). */

import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { CheckIcon } from 'lucide-react';

import { apiClient } from '@/api/client';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Textarea } from '@/components/ui/textarea';
import {
  useBatchCreateTasks,
  useCreateTask,
  useHealth,
  useUpdateTask,
} from '@/hooks/useTasks';
import { cn } from '@/lib/utils';
import type { SyncTask, TaskCreate, TaskType } from '@/types';

// 默认目标 registry 前缀
// 兜底默认值；运行时以后端 /api/health 的 default_target_registry 为准（DEFAULT_TARGET_REGISTRY 环境变量）
const DEFAULT_TARGET_REGISTRY_FALLBACK = 'registry.dev.huawei.com/flash_stor';

interface FormState {
  source_image: string;
  target_image: string;
  schedule: string;
  status: 'active' | 'paused';
  src_tls_verify: boolean;
  dest_tls_verify: boolean;
  source_repo: string;
  target_repo: string;
  repo_scope: 'image' | 'namespace';
  tag_filter: string;
}

const DEFAULT_FORM: FormState = {
  source_image: '',
  target_image: '',
  schedule: '',
  status: 'active',
  src_tls_verify: false,
  dest_tls_verify: false,
  source_repo: '',
  target_repo: '',
  repo_scope: 'image',
  tag_filter: '',
};

const TYPE_OPTIONS: { value: TaskType; title: string; desc: string }[] = [
  { value: 'once', title: '一次性', desc: '立即同步单个镜像' },
  { value: 'scheduled', title: '定时任务', desc: '按 Cron 周期同步' },
  { value: 'repo', title: '仓库同步', desc: '整个仓库的标签或命名空间' },
];

/** 从源镜像提取镜像名+tag（只保留最后一部分），如 docker.io/library/nginx:latest → nginx:latest */
function extractImageName(sourceImage: string): string {
  const trimmed = sourceImage.trim();
  if (!trimmed) return '';
  const parts = trimmed.split('/');
  return parts[parts.length - 1] || '';
}

function generateTargetImage(sourceImage: string, registry: string): string {
  const imageName = extractImageName(sourceImage);
  if (!imageName) return '';
  return `${registry}/${imageName}`;
}

/** 批量模式：解析多个源镜像（每行一个，# 开头为注释） */
function parseBatchSources(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#'));
}

export function TaskFormDialog({
  open,
  onOpenChange,
  task,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  task: SyncTask | null;
  onSaved: () => void;
}) {
  const isEdit = !!task;
  const [mode, setMode] = useState<'single' | 'batch'>('single');
  const [selectedType, setSelectedType] = useState<TaskType>('once');
  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [batchText, setBatchText] = useState('');
  const [batchTargetRegistry, setBatchTargetRegistry] =
    useState(DEFAULT_TARGET_REGISTRY_FALLBACK);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [userEditedTarget, setUserEditedTarget] = useState(false);
  const [cronPreview, setCronPreview] = useState<{ text: string; error?: string } | null>(
    null,
  );
  const formRef = useRef<HTMLFormElement | null>(null);
  const errorSummaryRef = useRef<HTMLDivElement | null>(null);

  const createMutation = useCreateTask();
  const updateMutation = useUpdateTask();
  const batchCreateMutation = useBatchCreateTasks();
  const { data: health } = useHealth();
  // 运行时默认目标仓库：后端 DEFAULT_TARGET_REGISTRY 环境变量 → /api/health 下发
  const defaultRegistry = health?.default_target_registry?.trim() || DEFAULT_TARGET_REGISTRY_FALLBACK;

  const isRepo = selectedType === 'repo';

  // 每次打开时重置状态（新建 / 编辑复用同一对话框）
  useEffect(() => {
    if (!open) return;
    setMode('single');
    setErrors({});
    setSaving(false);
    setCronPreview(null);
    setBatchText('');
    setBatchTargetRegistry(defaultRegistry);
    setUserEditedTarget(!!task);
    if (task) {
      setForm({
        source_image: task.source_image ?? '',
        target_image: task.target_image ?? '',
        schedule: task.schedule ?? '',
        status: task.status === 'paused' ? 'paused' : 'active',
        src_tls_verify: !!task.src_tls_verify,
        dest_tls_verify: !!task.dest_tls_verify,
        source_repo: task.source_repo ?? '',
        target_repo: task.target_repo ?? '',
        repo_scope: task.repo_scope === 'namespace' ? 'namespace' : 'image',
        tag_filter: task.tag_filter ?? '',
      });
      setSelectedType(task.task_type === 'repo' ? 'repo' : task.task_type);
    } else {
      setForm(DEFAULT_FORM);
      setSelectedType('once');
    }
  }, [open, task, defaultRegistry]);

  useEffect(() => {
    if (errors._form) errorSummaryRef.current?.focus();
  }, [errors._form]);

  function setField<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
    if (key === 'target_image') setUserEditedTarget(true);
  }

  // 监听源镜像变化，自动填充目标镜像（仅新建模式）
  useEffect(() => {
    if (!open || isEdit || userEditedTarget || isRepo) return;
    const target = generateTargetImage(form.source_image, defaultRegistry);
    if (target) {
      setForm((prev) => ({ ...prev, target_image: target }));
    }
  }, [open, isEdit, userEditedTarget, isRepo, form.source_image, defaultRegistry]);

  // Cron 描述预览（300ms 防抖，走 /api/tasks/cron/describe）
  useEffect(() => {
    const expr = form.schedule.trim();
    if (!expr) {
      setCronPreview(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = await apiClient.describeCron(expr);
        setCronPreview({ text: res.description });
      } catch {
        setCronPreview({ text: '', error: '无法解析该 Cron 表达式' });
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [form.schedule]);

  function validate(): boolean {
    const errs: Record<string, string> = {};
    if (mode === 'single') {
      if (isRepo) {
        if (!form.source_repo.trim()) errs.source_repo = '请输入源仓库';
        if (!form.target_repo.trim()) errs.target_repo = '请输入目标仓库前缀';
        if (form.schedule.trim()) {
          const parts = form.schedule.trim().split(/\s+/);
          if (parts.length !== 5) errs.schedule = 'Cron 需 5 段（分 时 日 月 周），如 0 2 * * *';
        }
      } else {
        if (!form.source_image.trim()) errs.source_image = '请输入源镜像';
        if (!form.target_image.trim()) errs.target_image = '请输入目标镜像';
        if (form.schedule.trim()) {
          const parts = form.schedule.trim().split(/\s+/);
          if (parts.length !== 5) errs.schedule = 'Cron 需 5 段（分 时 日 月 周），如 0 2 * * *';
        } else if (selectedType === 'scheduled') {
          errs.schedule = '定时任务需要 Cron 表达式';
        }
      }
    } else {
      if (parseBatchSources(batchText).length === 0) errs.batchText = '请输入至少一个源镜像';
      if (!batchTargetRegistry.trim()) errs.batchTargetRegistry = '请输入目标仓库地址';
    }
    setErrors(errs);
    if (Object.keys(errs).length > 0) {
      requestAnimationFrame(() => {
        formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
      });
    }
    return Object.keys(errs).length === 0;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!validate()) return;
    setSaving(true);
    try {
      if (mode === 'single') {
        const schedule = form.schedule.trim();
        // 编辑镜像任务时保留旧行为：填了 cron → scheduled，清空 → once
        const finalType: TaskType =
          isEdit && selectedType !== 'repo' ? (schedule ? 'scheduled' : 'once') : selectedType;
        const payload: TaskCreate = {
          task_type: finalType,
          status: form.status,
          src_tls_verify: form.src_tls_verify,
          dest_tls_verify: form.dest_tls_verify,
          schedule: schedule || null,
        };
        if (finalType === 'repo') {
          payload.source_repo = form.source_repo.trim();
          payload.target_repo = form.target_repo.trim();
          payload.repo_scope = form.repo_scope;
          payload.tag_filter = form.tag_filter.trim() || null;
        } else {
          payload.source_image = form.source_image.trim();
          payload.target_image = form.target_image.trim();
        }
        if (isEdit && task) {
          await updateMutation.mutateAsync({ id: task.id, data: payload });
          toast.success('任务已更新');
        } else {
          await createMutation.mutateAsync(payload);
          toast.success('任务已创建');
        }
        onOpenChange(false);
        onSaved();
      } else {
        // 批量创建 — batch API 一次请求完成
        const sources = parseBatchSources(batchText);
        const tasks: TaskCreate[] = sources.map((source) => ({
          source_image: source,
          target_image: `${batchTargetRegistry.trim()}/${extractImageName(source)}`,
          task_type: 'once',
          status: 'active',
          src_tls_verify: false,
          dest_tls_verify: false,
          schedule: '',
        }));
        const result = await batchCreateMutation.mutateAsync(tasks);
        if (result.total_failed > 0) {
          // 部分失败：不关弹窗，显示错误让用户看到，列表已自动刷新
          setErrors({
            _form: `成功创建 ${result.total_created} 个任务，失败 ${result.total_failed} 个`,
          });
        } else if (result.total_created > 0) {
          toast.success(`成功创建 ${result.total_created} 个任务`);
          onOpenChange(false);
          onSaved();
        }
      }
    } catch (err) {
      setErrors({ _form: err instanceof Error ? err.message : '保存失败' });
    } finally {
      setSaving(false);
    }
  }

  const submitLabel = isEdit
    ? '更新'
    : mode === 'batch'
      ? `批量创建 ${parseBatchSources(batchText).length} 个任务`
      : selectedType === 'once'
        ? '创建并入队'
        : '创建';

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{isEdit ? '编辑任务' : '新建同步任务'}</DialogTitle>
          <DialogDescription>
            配置镜像路由、调度策略与 TLS 校验；活动的一次性任务创建后会自动入队。
          </DialogDescription>
        </DialogHeader>

        <form ref={formRef} onSubmit={handleSubmit} noValidate className="flex flex-col gap-4">
          {Object.keys(errors).length > 0 && (
            <div
              ref={errorSummaryRef}
              tabIndex={-1}
              role="alert"
              className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-sm font-medium text-destructive outline-none"
            >
              {errors._form ?? '请检查下方标记的字段后重试。'}
            </div>
          )}

          {/* 模式切换（仅新建模式） */}
          {!isEdit && (
            <Tabs
              value={mode}
              onValueChange={(v) => setMode(v as 'single' | 'batch')}
            >
              <TabsList className="w-full">
                <TabsTrigger value="single" className="flex-1">
                  单个任务
                </TabsTrigger>
                <TabsTrigger value="batch" className="flex-1">
                  批量导入
                </TabsTrigger>
              </TabsList>
            </Tabs>
          )}

          {mode === 'single' && (
            <>
              {!isEdit ? (
                <RadioGroup
                  value={selectedType}
                  onValueChange={(v) => setSelectedType(v as TaskType)}
                  className="grid grid-cols-1 gap-2 sm:grid-cols-3"
                >
                  {TYPE_OPTIONS.map((opt) => (
                    <Label
                      key={opt.value}
                      htmlFor={`task-type-${opt.value}`}
                      className={cn(
                        'flex cursor-pointer flex-col items-start gap-1.5 rounded-lg border p-3 transition-colors hover:bg-muted',
                        selectedType === opt.value && 'border-primary bg-primary/10',
                      )}
                    >
                      <span className="flex w-full items-center gap-2">
                        <RadioGroupItem value={opt.value} id={`task-type-${opt.value}`} />
                        <span className="text-sm font-semibold">{opt.title}</span>
                      </span>
                      <span className="text-xs font-normal text-muted-foreground">
                        {opt.desc}
                      </span>
                    </Label>
                  ))}
                </RadioGroup>
              ) : (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  任务类型：
                  <span className="font-semibold text-foreground">
                    {isRepo
                      ? '仓库同步'
                      : selectedType === 'scheduled'
                        ? '定时任务'
                        : '一次性'}
                  </span>
                  <span className="text-xs">
                    {isRepo ? '（不可修改）' : '（由 Cron 是否为空决定单次/定时）'}
                  </span>
                </div>
              )}

              {isRepo ? (
                <>
                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor="task-source-repo">源仓库 *</Label>
                    <Input
                      id="task-source-repo"
                      value={form.source_repo}
                      onChange={(e) => setField('source_repo', e.target.value)}
                      placeholder="quay.io/ascend/vllm-ascend 或 quay.io/ascend"
                      aria-invalid={!!errors.source_repo}
                      aria-describedby="task-source-repo-help"
                    />
                    {errors.source_repo ? (
                      <span id="task-source-repo-help" className="text-xs font-semibold text-destructive">
                        {errors.source_repo}
                      </span>
                    ) : (
                      <span id="task-source-repo-help" className="text-xs text-muted-foreground">
                        单镜像填镜像名（同步全部 tag），命名空间范围填命名空间地址
                      </span>
                    )}
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="flex flex-col gap-1.5">
                      <Label htmlFor="task-target-repo">目标仓库前缀 *</Label>
                      <Input
                        id="task-target-repo"
                        value={form.target_repo}
                        onChange={(e) => setField('target_repo', e.target.value)}
                        placeholder={defaultRegistry}
                        aria-invalid={!!errors.target_repo}
                        aria-describedby="task-target-repo-help"
                      />
                      {errors.target_repo ? (
                          <span id="task-target-repo-help" className="text-xs font-semibold text-destructive">
                            {errors.target_repo}
                          </span>
                        ) : (
                          <span id="task-target-repo-help" className="text-xs text-muted-foreground">

                          源的相对路径会追加到前缀后，如 {defaultRegistry}/ascend/vllm-ascend:tag
                        </span>
                      )}
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <Label>同步范围</Label>
                      <Select
                        value={form.repo_scope}
                        onValueChange={(v) =>
                          setField('repo_scope', v as 'image' | 'namespace')
                        }
                      >
                        <SelectTrigger className="w-full" aria-label="同步范围">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="image">单镜像全部标签</SelectItem>
                          <SelectItem value="namespace">命名空间下全部镜像</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor="task-tag-filter">标签过滤（可选，正则表达式）</Label>
                    <Input
                      id="task-tag-filter"
                      value={form.tag_filter}
                      onChange={(e) => setField('tag_filter', e.target.value)}
                      placeholder="^v\d+\.\d+$    留空同步全部标签"
                    />
                  </div>
                </>
              ) : (
                <>
                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor="task-source-image">源镜像 *</Label>
                    <Input
                      id="task-source-image"
                      value={form.source_image}
                      onChange={(e) => setField('source_image', e.target.value)}
                      placeholder="docker.io/library/nginx:latest"
                      aria-invalid={!!errors.source_image}
                      aria-describedby={errors.source_image ? 'task-source-image-error' : undefined}
                    />
                    {errors.source_image && (
                      <span id="task-source-image-error" className="text-xs font-semibold text-destructive">
                        {errors.source_image}
                      </span>
                    )}
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor="task-target-image">目标镜像 *</Label>
                    <Input
                      id="task-target-image"
                      value={form.target_image}
                      onChange={(e) => setField('target_image', e.target.value)}
                      placeholder={
                        isEdit
                          ? 'harbor.local/library/nginx:latest'
                          : `${defaultRegistry}/nginx:latest`
                      }
                      aria-invalid={!!errors.target_image}
                      aria-describedby={errors.target_image ? 'task-target-image-error' : undefined}
                    />
                    {errors.target_image && (
                      <span id="task-target-image-error" className="text-xs font-semibold text-destructive">
                        {errors.target_image}
                      </span>
                    )}
                    {!isEdit && !userEditedTarget && form.target_image && (
                      <span className="text-xs text-success">
                        已根据源镜像自动生成，可手动修改
                      </span>
                    )}
                  </div>
                </>
              )}

              {/* Cron 区：定时任务必填；仓库同步可选（留空=手动触发）；编辑镜像任务可改（留空=单次） */}
              {(selectedType === 'scheduled' ||
                selectedType === 'repo' ||
                (isEdit && selectedType === 'once')) && (
                <>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="flex flex-col gap-1.5">
                      <Label htmlFor="task-schedule">
                        {selectedType === 'scheduled' && !isEdit
                          ? 'Cron 表达式 *'
                          : isRepo
                            ? 'Cron 表达式（可选，用于周期同步）'
                            : 'Cron 表达式（可选，留空为单次）'}
                      </Label>
                      <Input
                        id="task-schedule"
                        value={form.schedule}
                        onChange={(e) => setField('schedule', e.target.value)}
                        placeholder="0 2 * * *"
                        aria-invalid={!!errors.schedule}
                        aria-describedby="task-schedule-feedback"
                      />
                      <div id="task-schedule-feedback" className="space-y-1">
                        {errors.schedule && (
                          <span className="block text-xs font-semibold text-destructive">
                            {errors.schedule}
                          </span>
                        )}
                        {cronPreview?.error ? (
                          <span className="block text-xs font-semibold text-destructive">
                            {cronPreview.error}
                          </span>
                        ) : cronPreview?.text ? (
                          <span className="block text-xs font-semibold text-success">
                            {cronPreview.text}
                          </span>
                        ) : null}
                      </div>
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <Label>初始状态</Label>
                      <Select
                        value={form.status}
                        onValueChange={(v) => setField('status', v as 'active' | 'paused')}
                      >
                        <SelectTrigger className="w-full" aria-label="初始状态">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="active">立即启用</SelectItem>
                          <SelectItem value="paused">创建后暂停</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-muted/40 px-3 py-2">
                    <code className="rounded bg-background px-2 py-1 font-mono text-xs font-bold tracking-widest text-primary">
                      分 时 日 月 周
                    </code>
                    <div className="flex flex-wrap gap-1.5">
                      {(
                        [
                          ['每天2点', '0 2 * * *'],
                          ['每6小时', '0 */6 * * *'],
                          ['工作日9点', '0 9 * * 1-5'],
                          ['每30分钟', '*/30 * * * *'],
                        ] as const
                      ).map(([label, expr]) => (
                        <Button
                          key={expr}
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={() => setField('schedule', expr)}
                        >
                          {label}
                        </Button>
                      ))}
                    </div>
                  </div>
                </>
              )}

              {/* TLS 校验开关 */}
              <div className="flex flex-wrap gap-x-6 gap-y-2 rounded-lg border bg-muted/40 px-3 py-2">
                <label className="flex cursor-pointer items-center gap-2 text-sm">
                  <Switch
                    checked={!form.src_tls_verify}
                    onCheckedChange={(v) => setField('src_tls_verify', !v)}
                    aria-label="跳过 TLS 验证"
                  />
                  跳过 TLS 验证
                </label>
                <label className="flex cursor-pointer items-center gap-2 text-sm">
                  <Switch
                    checked={!form.dest_tls_verify}
                    onCheckedChange={(v) => setField('dest_tls_verify', !v)}
                    aria-label="跳过目标 TLS 验证"
                  />
                  跳过目标 TLS 验证
                </label>
              </div>
              <p className="-mt-2 text-xs leading-5 text-muted-foreground">
                跳过 TLS 校验仅适用于受信网络或自签名环境；生产环境建议保持证书校验。
              </p>
            </>
          )}

          {mode === 'batch' && !isEdit && (
            <>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="batch-text">源镜像列表 *</Label>
                <Textarea
                  id="batch-text"
                  value={batchText}
                  onChange={(e) => setBatchText(e.target.value)}
                  placeholder={
                    '每行一个源镜像，支持注释（#开头）\n示例:\ndocker.io/library/nginx:latest\ndocker.io/library/redis:7-alpine\n# docker.io/library/busybox:latest'
                  }
                  rows={8}
                  className="font-mono"
                  aria-invalid={!!errors.batchText}
                  aria-describedby={errors.batchText ? 'batch-text-error' : undefined}
                />
                {errors.batchText && (
                  <span id="batch-text-error" className="text-xs font-semibold text-destructive">
                    {errors.batchText}
                  </span>
                )}
                <div className="rounded-md bg-primary/10 px-3 py-2 text-sm text-primary">
                  已输入 <strong>{parseBatchSources(batchText).length}</strong> 个镜像
                </div>
              </div>

              <div className="flex flex-col gap-1.5">
                <Label htmlFor="batch-registry">目标仓库地址 *</Label>
                <Input
                  id="batch-registry"
                  value={batchTargetRegistry}
                  onChange={(e) => setBatchTargetRegistry(e.target.value)}
                  placeholder={defaultRegistry}
                  aria-invalid={!!errors.batchTargetRegistry}
                  aria-describedby={errors.batchTargetRegistry ? 'batch-registry-error' : undefined}
                />
                {errors.batchTargetRegistry && (
                  <span id="batch-registry-error" className="text-xs font-semibold text-destructive">
                    {errors.batchTargetRegistry}
                  </span>
                )}
                <p className="text-xs text-muted-foreground">
                  镜像将自动提取名称并追加到此地址，例如：nginx:latest →{' '}
                  {batchTargetRegistry || defaultRegistry}/nginx:latest
                </p>
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <CheckIcon className="size-3.5 text-success" />
                  跳过 TLS 验证（批量导入默认开启）
                </p>
              </div>

              <div className="rounded-lg bg-muted/50 px-3 py-2 text-sm">
                <div className="flex justify-between py-0.5">
                  <span className="text-muted-foreground">任务类型：</span>
                  <span className="font-medium">单次同步（创建后自动入队）</span>
                </div>
                <div className="flex justify-between py-0.5">
                  <span className="text-muted-foreground">初始状态：</span>
                  <span className="font-medium">立即启用</span>
                </div>
              </div>
            </>
          )}

          <DialogFooter className="sticky bottom-0 z-10 mt-2 bg-popover">
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
            >
              取消
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? '保存中...' : submitLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
