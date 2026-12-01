/** 台账页脚：MirrorX · 容器镜像同步工具 · powered by skopeo */

export function AppFooter({ version }: { version?: string }) {
  return (
    <footer className="shrink-0 border-t px-5 py-3 text-center text-xs text-muted-foreground">
      <span className="font-semibold text-foreground">MirrorX</span>
      {version ? (
        <span className="ml-1.5 font-mono tabular-nums">v{version}</span>
      ) : null}
      <span className="mx-2 text-border">·</span>
      容器镜像同步工具 · powered by skopeo
    </footer>
  );
}
