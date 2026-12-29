import { useEffect, useRef } from 'react';

interface MicroSlatsBackgroundProps {
  color?: string;
  background?: string;
  interactive?: boolean;
}

export function MicroSlatsBackground({
  color = '#6366f1',
  background = '#0b0b0c',
  interactive = true,
}: MicroSlatsBackgroundProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const pointer = { x: -1000, y: -1000 };

    const handleMove = (e: PointerEvent) => {
      if (!interactive) return;
      pointer.x = e.clientX;
      pointer.y = e.clientY;
    };

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.max(1, Math.floor(window.innerWidth * dpr));
      canvas.height = Math.max(1, Math.floor(window.innerHeight * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    resize();
    window.addEventListener('resize', resize);
    if (interactive) {
      window.addEventListener('pointermove', handleMove, { passive: true });
    }

    let rafId = 0;
    const start = performance.now();

    const draw = (now: number) => {
      const w = window.innerWidth;
      const h = window.innerHeight;
      const t = prefersReduced ? 0 : (now - start) * 0.001;

      ctx.fillStyle = background;
      ctx.fillRect(0, 0, w, h);

      const cols = Math.min(64, Math.max(24, Math.floor(w / 28)));
      const gap = w / cols;
      const slatW = Math.max(1.5, gap * 0.16);

      ctx.fillStyle = color;
      for (let i = 0; i < cols; i++) {
        const x = i * gap + gap * 0.5;
        const swell = Math.sin(i * 0.24 + t * 0.65) * 0.5 + 0.5;

        let boost = 0;
        if (interactive && pointer.x >= 0) {
          const dist = Math.abs(x - pointer.x);
          boost = Math.max(0, 1 - dist / 220);
        }

        const slatH = h * (0.22 + swell * 0.36 + boost * 0.22);
        const y = (h - slatH) * 0.5 + Math.cos(i * 0.18 + t * 0.4) * 32;
        const alpha = 0.035 + swell * 0.045 + boost * 0.065;

        ctx.globalAlpha = alpha;
        ctx.fillRect(x - slatW * 0.5, y, slatW, slatH);
      }
      ctx.globalAlpha = 1;

      if (!prefersReduced) {
        rafId = requestAnimationFrame(draw);
      }
    };

    rafId = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      if (interactive) {
        window.removeEventListener('pointermove', handleMove);
      }
    };
  }, [color, background, interactive]);

  return (
    <div className="micro-slats-layer" aria-hidden="true">
      <canvas ref={canvasRef} className="micro-slats-canvas" />
      <div className="micro-slats-vignette" />
    </div>
  );
}
