/** Global command bar: brand, search, developer links, theme, and creation. */

import type { RefObject } from 'react';
import { useTheme } from 'next-themes';
import {
  BookOpenIcon,
  CheckIcon,
  Code2Icon,
  FileJsonIcon,
  FileTextIcon,
  MonitorIcon,
  MoonIcon,
  PlusIcon,
  SearchIcon,
  SunIcon,
  XIcon,
} from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Input } from '@/components/ui/input';

const API_URL = import.meta.env.VITE_API_URL || '/api';
const BACKEND_ORIGIN = API_URL.startsWith('http') ? new URL(API_URL).origin : '';
const backendUrl = (path: string) => `${BACKEND_ORIGIN}${path}`;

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
  const { theme, resolvedTheme, setTheme } = useTheme();

  return (
    <header className="sticky top-0 z-40 shrink-0 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/90">
      <div className="mx-auto flex min-h-16 w-full max-w-[1600px] flex-wrap items-center gap-3 px-4 py-3 sm:px-6">
        <div className="flex select-none items-center gap-2.5">
          <img src="/icon.svg" alt="MirrorX" className="size-6" />
          <div className="leading-tight">
            <div className="text-sm font-semibold tracking-tight">MirrorX</div>
            <div className="hidden text-[11px] text-muted-foreground md:block">镜像同步控制台</div>
          </div>
        </div>

        <div className="relative order-last w-full sm:order-none sm:w-auto sm:min-w-56 sm:flex-1">
          <div className="relative mx-auto w-full max-w-[560px]">
            <SearchIcon className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              ref={searchRef}
              type="text"
              aria-label="搜索镜像名"
              placeholder="搜索源镜像、目标镜像或仓库…"
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              className="h-9 bg-muted/50 pl-9 pr-10 shadow-none focus-visible:bg-background"
            />
            {search ? (
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label="清除搜索"
                title="清除搜索"
                onClick={() => onSearchChange('')}
                className="absolute right-1.5 top-1/2 -translate-y-1/2"
              >
                <XIcon />
              </Button>
            ) : (
              <kbd className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded-sm border bg-background px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground md:block">
                ⌘K
              </kbd>
            )}
          </div>
        </div>

        <div className="ml-auto flex shrink-0 items-center gap-1.5">
          {version ? (
            <span className="mr-2 hidden font-mono text-xs text-muted-foreground tabular-nums lg:inline">
              v{version}
            </span>
          ) : null}

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-sm" title="开发者文档" aria-label="开发者文档">
                <Code2Icon />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuGroup>
                <DropdownMenuItem asChild>
                  <a href={backendUrl('/docs')} target="_blank" rel="noreferrer">
                    <BookOpenIcon />
                    Swagger 交互文档
                  </a>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <a href={backendUrl('/redoc')} target="_blank" rel="noreferrer">
                    <FileTextIcon />
                    ReDoc 阅读文档
                  </a>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <a href={backendUrl('/openapi.json')} target="_blank" rel="noreferrer">
                    <FileJsonIcon />
                    OpenAPI JSON
                  </a>
                </DropdownMenuItem>
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuGroup>
                <DropdownMenuItem asChild>
                  <a href="/llms.txt" target="_blank" rel="noreferrer">
                    <FileTextIcon />
                    Agent 导航（llms.txt）
                  </a>
                </DropdownMenuItem>
                <DropdownMenuItem asChild>
                  <a href="/llms-full.txt" target="_blank" rel="noreferrer">
                    <FileTextIcon />
                    Agent 完整指南
                  </a>
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon-sm" title="主题设置" aria-label="主题设置">
                {resolvedTheme === 'dark' ? <MoonIcon /> : <SunIcon />}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-40">
              <DropdownMenuGroup>
                <DropdownMenuItem onSelect={() => setTheme('light')}>
                  <SunIcon />
                  浅色
                  {theme === 'light' ? <CheckIcon className="ml-auto" /> : null}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setTheme('dark')}>
                  <MoonIcon />
                  深色
                  {theme === 'dark' ? <CheckIcon className="ml-auto" /> : null}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setTheme('system')}>
                  <MonitorIcon />
                  跟随系统
                  {theme === 'system' ? <CheckIcon className="ml-auto" /> : null}
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>

          <Button
            size="sm"
            className="ml-1 h-9 px-3.5 font-medium sm:px-4"
            onClick={onCreate}
            disabled={createDisabled}
          >
            <PlusIcon data-icon="inline-start" />
            新任务
          </Button>
        </div>
      </div>
    </header>
  );
}
