/** Single-line workspace footer: keyboard help, pet toggle, and product metadata. */

import { FishIcon } from 'lucide-react';

export function AppFooter({
  version,
  live2dOn,
  onToggleLive2d,
}: {
  version?: string;
  live2dOn: boolean;
  onToggleLive2d: () => void;
}) {
  return (
    <footer className="flex min-h-8 shrink-0 items-center justify-between gap-3 border-t bg-background px-4 py-1.5 text-[11px] text-muted-foreground sm:px-6">
      <div className="flex items-center gap-1.5">
        <Live2dToggle live2dOn={live2dOn} onToggleLive2d={onToggleLive2d} />
        <div className="hidden items-center gap-1.5 lg:flex" aria-label="键盘快捷键">
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">j</kbd>
        <span>/</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">k</kbd>
        <span>切换任务</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">enter</kbd>
        <span>打开详情</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">esc</kbd>
        <span>关闭</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">⇧L</kbd>
        <span>看板娘</span>
        <span className="text-border">·</span>
        <kbd className="rounded-sm border bg-card px-1.5 py-0.5 font-mono text-[10px]">⌘K</kbd>
        <span>搜索</span>
        </div>
      </div>
      <div className="flex w-full items-center justify-center gap-1.5 lg:w-auto lg:justify-end">
        <span className="font-medium text-foreground">MirrorX</span>
        {version ? <span className="font-mono tabular-nums">v{version}</span> : null}
        <span className="text-border">·</span>
        <span>powered by skopeo</span>
      </div>
    </footer>
  );
}

/** 页脚左侧的看板娘开关（所有断点可见）。 */
export function Live2dToggle({
  live2dOn,
  onToggleLive2d,
}: {
  live2dOn: boolean;
  onToggleLive2d: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={live2dOn ? '隐藏看板娘' : '显示看板娘'}
      title={live2dOn ? '隐藏看板娘（Shift+L）' : '显示看板娘（Shift+L）'}
      onClick={onToggleLive2d}
      className="mr-2 flex size-6 shrink-0 items-center justify-center rounded-md transition-colors hover:bg-accent hover:text-foreground lg:mr-3"
    >
      <FishIcon className={live2dOn ? 'size-4 text-info' : 'size-4 text-muted-foreground'} />
    </button>
  );
}
