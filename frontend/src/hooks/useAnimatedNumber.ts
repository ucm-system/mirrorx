import { useEffect, useRef, useState } from 'react';

/**
 * 计数条数字缓动（可打断）：值变化时从当前显示值缓动到目标值，
 * 中途再次变化从当前位置继续；prefers-reduced-motion 时直接到位。
 */
export function useAnimatedNumber(
  target: number,
  { duration = 250 }: { duration?: number } = {},
): number {
  const [display, setDisplay] = useState(target);
  const currentRef = useRef(target);
  const rafRef = useRef(0);

  useEffect(() => {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const from = currentRef.current;
    if (from === target || reduced) {
      currentRef.current = target;
      setDisplay(target);
      return;
    }
    const start = performance.now();
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const value = from + (target - from) * eased;
      currentRef.current = value;
      setDisplay(value);
      if (t < 1) rafRef.current = requestAnimationFrame(step);
      else currentRef.current = target;
    };
    rafRef.current = requestAnimationFrame(step);
    return () => cancelAnimationFrame(rafRef.current);
  }, [target, duration]);

  return Math.round(display);
}
