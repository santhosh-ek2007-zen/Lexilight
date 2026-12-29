import { useEffect, useRef, useState } from 'react';

interface CrystalizedBallBackgroundProps {
  color?: string;
  particleCount?: number;
  interactive?: boolean;
}

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace('#', '');
  const value = parseInt(clean, 16);
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
}

export function CrystalizedBallBackground({
  color = '#F25BD0',
  particleCount = 15000,
  interactive = true,
}: CrystalizedBallBackgroundProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [fallback, setFallback] = useState(false);

  useEffect(() => {
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    const canvas = canvasRef.current;
    if (!canvas) return;

    const gl =
      canvas.getContext('webgl2', { alpha: true, antialias: false }) ||
      canvas.getContext('webgl', { alpha: true, antialias: false });

    if (!gl) {
      setFallback(true);
      return;
    }

    const vsSource = `
      attribute vec3 aPosition;
      attribute float aSeed;
      uniform float uTime;
      uniform vec2 uPointer;
      uniform float uRadius;
      varying float vAlpha;
      varying float vEnergy;

      void main() {
        float t = uTime * 0.55;
        vec3 p = aPosition;

        // Plasma ripple displacement along the sphere shell
        float wave = sin(p.x * 4.2 + t * 1.3 + aSeed * 6.2831)
                   * cos(p.y * 4.0 - t * 1.1)
                   * sin(p.z * 3.8 + t * 0.9);
        float shell = 1.0 + wave * 0.14;
        p *= shell;

        // Rotate slowly + respond gently to pointer
        float rotY = t * 0.35 + uPointer.x * 0.45;
        float rotX = sin(t * 0.22) * 0.2 + uPointer.y * 0.35;

        float cy = cos(rotY), sy = sin(rotY);
        p = vec3(p.x * cy + p.z * sy, p.y, -p.x * sy + p.z * cy);

        float cx = cos(rotX), sx = sin(rotX);
        p = vec3(p.x, p.y * cx - p.z * sx, p.y * sx + p.z * cx);

        float z = p.z + 3.1;
        float perspective = uRadius / max(0.8, z);

        gl_Position = vec4(p.xy * perspective, p.z * 0.1, 1.0);
        gl_PointSize = clamp((1.5 + wave * 1.4) * perspective * 1.35, 1.0, 4.2);

        vEnergy = 0.5 + 0.5 * wave;
        vAlpha = smoothstep(-1.2, 1.2, p.z) * (0.28 + 0.55 * vEnergy);
      }
    `;

    const fsSource = `
      precision mediump float;
      uniform vec3 uColor;
      varying float vAlpha;
      varying float vEnergy;

      void main() {
        vec2 c = gl_PointCoord - vec2(0.5);
        float d = length(c);
        if (d > 0.5) discard;
        float core = smoothstep(0.5, 0.0, d);
        vec3 col = mix(uColor * 0.65, vec3(1.0, 0.88, 0.98), vEnergy * 0.55);
        gl_FragColor = vec4(col, core * vAlpha);
      }
    `;

    function compile(type: number, source: string) {
      const shader = gl!.createShader(type);
      if (!shader) return null;
      gl!.shaderSource(shader, source);
      gl!.compileShader(shader);
      if (!gl!.getShaderParameter(shader, gl!.COMPILE_STATUS)) {
        gl!.deleteShader(shader);
        return null;
      }
      return shader;
    }

    const vs = compile(gl.VERTEX_SHADER, vsSource);
    const fs = compile(gl.FRAGMENT_SHADER, fsSource);
    if (!vs || !fs) {
      setFallback(true);
      return;
    }

    const program = gl.createProgram();
    if (!program) {
      setFallback(true);
      return;
    }
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      setFallback(true);
      return;
    }

    // Clamp particle count conservatively on smaller screens for smooth 60fps
    const count = Math.min(Math.max(particleCount, 1000), 18000);
    const positions = new Float32Array(count * 3);
    const seeds = new Float32Array(count);

    for (let i = 0; i < count; i++) {
      const u = Math.random();
      const v = Math.random();
      const theta = 2 * Math.PI * u;
      const phi = Math.acos(2 * v - 1);
      const r = 0.86 + Math.pow(Math.random(), 2.2) * 0.28;
      positions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      positions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
      positions[i * 3 + 2] = r * Math.cos(phi);
      seeds[i] = Math.random();
    }

    const posBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, positions, gl.STATIC_DRAW);

    const aPos = gl.getAttribLocation(program, 'aPosition');
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);

    const seedBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, seedBuf);
    gl.bufferData(gl.ARRAY_BUFFER, seeds, gl.STATIC_DRAW);

    const aSeed = gl.getAttribLocation(program, 'aSeed');
    gl.enableVertexAttribArray(aSeed);
    gl.vertexAttribPointer(aSeed, 1, gl.FLOAT, false, 0, 0);

    const uTime = gl.getUniformLocation(program, 'uTime');
    const uPointer = gl.getUniformLocation(program, 'uPointer');
    const uRadius = gl.getUniformLocation(program, 'uRadius');
    const uColor = gl.getUniformLocation(program, 'uColor');

    const [r, g, b] = hexToRgb(color);
    gl.useProgram(program);
    gl.uniform3f(uColor, r / 255, g / 255, b / 255);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.clearColor(0, 0, 0, 0);

    const pointer = { x: 0, y: 0, tx: 0, ty: 0 };

    const handleMove = (e: PointerEvent) => {
      if (!interactive) return;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      pointer.tx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.ty = ((e.clientY - rect.top) / rect.height) * 2 - 1;
    };

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(1, Math.floor(rect.width * dpr));
      const h = Math.max(1, Math.floor(rect.height * dpr));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      gl.viewport(0, 0, canvas.width, canvas.height);
    };

    resize();
    window.addEventListener('resize', resize);
    if (interactive) {
      window.addEventListener('pointermove', handleMove, { passive: true });
    }

    let rafId = 0;
    const start = performance.now();

    const render = (now: number) => {
      const t = prefersReduced ? 1.2 : (now - start) / 1000;
      pointer.x += (pointer.tx - pointer.x) * 0.06;
      pointer.y += (pointer.ty - pointer.y) * 0.06;

      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform1f(uTime, t);
      gl.uniform2f(uPointer, pointer.x, pointer.y);
      gl.uniform1f(uRadius, 1.95);
      gl.drawArrays(gl.POINTS, 0, count);

      if (!prefersReduced) {
        rafId = requestAnimationFrame(render);
      }
    };

    rafId = requestAnimationFrame(render);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      if (interactive) {
        window.removeEventListener('pointermove', handleMove);
      }
      gl.deleteBuffer(posBuf);
      gl.deleteBuffer(seedBuf);
      gl.deleteProgram(program);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
    };
  }, [color, particleCount, interactive]);

  if (fallback) {
    return <div className="crystal-ball-fallback" aria-hidden="true" />;
  }

  return (
    <div className="crystal-ball-wrap" aria-hidden="true">
      <div className="crystal-ball-halo" />
      <canvas ref={canvasRef} className="crystal-ball-canvas" />
    </div>
  );
}
