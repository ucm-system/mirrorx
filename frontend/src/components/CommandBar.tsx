/** 命令栏：品牌 + 真实搜索框（⌘K 聚焦）+ 版本 + 主题切换 + 新任务 */

import type { RefObject } from 'react';
import { useTheme } from 'next-themes';
import { MoonIcon, PlusIcon, SearchIcon, SunIcon } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

export function CommandBar({
  version,
  search,
  onSearchChange,
  searchRef,
  onCreate,
  createDisabled,
}: {
  version?: string;
  search: string;
  onSearchChange: (value: string) => void;
  searchRef: RefObject<HTMLInputElement | null>;
  onCreate: () => void;
  createDisabled?: boolean;
}) {
  const { resolvedTheme, setTheme } = useTheme();
  const isDark = resolvedTheme === 'dark';

  return (
    <header className="sticky top-0 z-40 flex h-[52px] shrink-0 items-center gap-4 border-b bg-background/95 px-5 backdrop-blur supports-[backdrop-filter]:bg-background/90">
      <div className="flex select-none items-center gap-2.5">
        <img src="/icon.svg" alt="MirrorX" className="size-[22px]" />
        <span className="text-sm font-bold tracking-tight">MirrorX</span>
      </div>

      <div className="relative w-full max-w-[520px]">
        <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          ref={searchRef}
          type="text"
          aria-label="搜索镜像名"
          placeholder="搜索镜像名..."
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          className="h-8 bg-card pl-8 pr-12"
        />
        <kbd className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded-sm border border-input bg-background px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
          ⌘K
        </kbd>
      </div>

      <div className="ml-auto flex shrink-0 items-center gap-3">
        {version ? (
          <span className="font-mono text-xs text-muted-foreground tabular-nums">
            v{version}
          </span>
        ) : null}
        <Button
          variant="ghost"
          size="icon-sm"
          title={isDark ? '切换浅色' : '切换深色'}
          aria-label={isDark ? '切换到浅色模式' : '切换到深色模式'}
          onClick={() => setTheme(isDark ? 'light' : 'dark')}
        >
          {isDark ? (
            <SunIcon className="text-muted-foreground" />
          ) : (
            <MoonIcon className="text-muted-foreground" />
          )}
        </Button>
        {/* 全站核心 CTA：大号加粗，完整显眼 */}
        <Button
          size="sm"
          className="h-9 px-5 text-sm font-semibold"
          onClick={onCreate}
          disabled={createDisabled}
        >
          <PlusIcon data-icon="inline-start" />
          新任务
        </Button>
      </div>
    </header>
  );
}
