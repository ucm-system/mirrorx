/**
 * 左下角 Live2D 看板娘（鲸鱼娘）——自研受控集成，纯离线。
 *
 * 运行时（public/live2d/vendor/，与 dsh-whale-girl 仓库同源同版本，MIT）：
 *   pixi.min.js (v7) + cubism4.min.js (pixi-live2d-display) + live2dcubismcore.min.js
 * 模型：dsh-whale-girl (MIT)，model3.json 已注册 idle 动作组（自动播放）。
 * Live2D Cubism Core 为 Live2D 专有许可，归属见 public/live2d/README.md。
 *
 * 设计：
 * - enabled 由 App 持有（页脚 🐟 按钮 / Shift+L 切换）；
 *   关闭 = 销毁 PIXI Application，不会有"无头残影"。
 * - 文案气泡由本组件轮换（时段问候 + 同步主题闲聊），不依赖任何外部 API。
 */

import { useEffect, useRef, useState } from 'react';

const RUNTIME_SCRIPTS = [
  '/live2d/vendor/pixi.min.js',
  '/live2d/vendor/live2dcubismcore.min.js',
  '/live2d/vendor/cubism4.min.js',
] as const;
const MODEL_URL = '/live2d/model/c_0120.model3.json';
const CANVAS_W = 300;
const CANVAS_H = 300;

const IDLE_MESSAGES = [
  '镜像同步进行中，盯着进度条呢～',
  '有失败的同步吗？点开日志我来帮你看看！',
  '全部任务都绿绿的，干得漂亮～',
  '仓库漂漂亮亮的，功劳有我一半喵～',
  '慢链接也不要急，断点续传靠得住。',
  '点我一下，随时吩咐～',
];

function timeGreeting(): string {
  const hour = new Date().getHours();
  if (hour >= 6 && hour < 11) return '早上好！一日之计在于晨～';
  if (hour >= 11 && hour < 14) return '午安！同步跑了多久啦？';
  if (hour >= 14 && hour < 18) return '下午好！不要久坐，多起来走动走动哦！';
  if (hour >= 18 && hour < 23) return '晚上好！今天的镜像都同步完了吗？';
  return '深夜了呀……定时任务会替你守夜的，早点休息～';
}

function pick<T>(list: T[]): T {
  return list[Math.floor(Math.random() * list.length)];
}

/** 依次注入运行时脚本（幂等）。必须串行：cubism4.min.js 是 UMD 包，执行时
 * 依赖全局 PIXI，并行注入会因加载完成顺序随机而在首次执行时崩溃。
 * 已存在的标签也会等待其 onload——StrictMode 双挂载/快速开关时第二个
 * effect 不能抢在脚本加载完成前初始化。 */
async function loadRuntime(): Promise<void> {
  for (const src of RUNTIME_SCRIPTS) {
    await new Promise<void>((resolve, reject) => {
      let tag = document.querySelector<HTMLScriptElement>(
        `script[data-live2d="${src}"]`,
      );
      if (!tag) {
        tag = document.createElement('script');
        tag.src = src;
        tag.dataset.live2d = src;
        document.head.appendChild(tag);
      }
      if (tag.dataset.loaded === 'true') {
        resolve();
        return;
      }
      tag.addEventListener(
        'load',
        () => {
          tag!.dataset.loaded = 'true';
          resolve();
        },
        { once: true },
      );
      tag.addEventListener(
        'error',
        () => reject(new Error(`Failed to load ${src}`)),
        { once: true },
      );
    });
  }
}

interface PIXIAppLike {
  view: HTMLCanvasElement;
  stage: { addChild: (child: unknown) => void };
  destroy: (rendererDestroy?: boolean, options?: Record<string, unknown>) => void;
}

interface Live2DModelLike {
  width: number;
  height: number;
  eventMode?: string;
  scale: { set: (x: number, y?: number) => void };
  anchor: { set: (x: number, y: number) => void };
  position: { set: (x: number, y: number) => void };
}

declare global {
  interface Window {
    PIXI?: {
      Application: new (options: Record<string, unknown>) => PIXIAppLike;
      Ticker: { shared: unknown };
      live2d?: {
        Live2DModel: {
          registerTicker: (ticker: unknown) => void;
          from: (
            url: string,
            options?: Record<string, unknown>,
          ) => Promise<Live2DModelLike>;
        };
      };
    };
  }
}

export function Live2dPet({ enabled }: { enabled: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const handleRef = useRef<{ app: PIXIAppLike; destroy: () => void } | null>(null);
  const [bubble, setBubble] = useState<string>(timeGreeting());

  // 加载 / 销毁：开关即完整生命周期，不留残影
  useEffect(() => {
    if (!enabled) {
      if (handleRef.current) {
        handleRef.current.destroy();
        handleRef.current = null;
      }
      return;
    }

    let cancelled = false;
    let app: PIXIAppLike | null = null;
    (async () => {
      try {
        await loadRuntime();
        if (cancelled || !canvasRef.current || !window.PIXI?.live2d) return;
        const PIXI = window.PIXI;
        PIXI.live2d!.Live2DModel.registerTicker(PIXI.Ticker);
        app = new PIXI.Application({
          view: canvasRef.current,
          width: CANVAS_W,
          height: CANVAS_H,
          backgroundAlpha: 0,
          antialias: true,
          autoDensity: true,
        });
        const model = await PIXI.live2d!.Live2DModel.from(MODEL_URL, {
          autoInteract: false,
          autoUpdate: true,
        });
        if (cancelled) {
          app.destroy(false, { children: true });
          return;
        }
        model.eventMode = 'none';
        app.stage.addChild(model);
        const scale = Math.min(CANVAS_W / model.width, CANVAS_H / model.height) * 1.08;
        model.scale.set(scale);
        model.anchor.set(0, 1); // 左下角对齐
        model.position.set(0, CANVAS_H);
        handleRef.current = {
          app,
          destroy: () => app?.destroy(false, { children: true }),
        };
      } catch (error) {
        console.warn('[live2d] init failed:', error);
        app?.destroy(false, { children: true });
        app = null;
      }
    })();

    return () => {
      cancelled = true;
      if (handleRef.current) {
        handleRef.current.destroy();
        handleRef.current = null;
      } else if (app) {
        app.destroy(false, { children: true });
        app = null;
      }
    };
  }, [enabled]);

  // 文案轮换：时段问候开场，之后每 9 秒换一句闲聊
  useEffect(() => {
    if (!enabled) return;
    setBubble(timeGreeting());
    const timer = setInterval(() => setBubble(pick(IDLE_MESSAGES)), 9000);
    return () => clearInterval(timer);
  }, [enabled]);

  if (!enabled) return null;

  return (
    <div className="pointer-events-none fixed bottom-10 left-1 z-30 select-none">
      {bubble && (
        <div className="pointer-events-none mb-1 ml-1 w-fit max-w-[280px] rounded-lg border bg-popover px-3 py-2 text-xs leading-5 text-popover-foreground shadow-md">
          {bubble}
        </div>
      )}
      <canvas
        ref={canvasRef}
        width={CANVAS_W}
        height={CANVAS_H}
        aria-label="看板娘鲸鱼娘"
        className="block"
      />
    </div>
  );
}
