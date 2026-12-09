import { useEffect, useRef } from "react";

const PALETTES = {
  standby: {
    primary: [34, 211, 238],
    secondary: [56, 189, 248],
    accent: [99, 102, 241],
    speed: 1.0,
  },
  listening: {
    primary: [52, 211, 153],
    secondary: [34, 211, 238],
    accent: [16, 185, 129],
    speed: 1.5,
  },
  thinking: {
    primary: [168, 85, 247],
    secondary: [34, 211, 238],
    accent: [129, 140, 248],
    speed: 2.8,
  },
  speaking: {
    primary: [56, 189, 248],
    secondary: [129, 140, 248],
    accent: [34, 211, 238],
    speed: 1.9,
  },
  warning: {
    primary: [251, 191, 36],
    secondary: [244, 63, 94],
    accent: [251, 146, 60],
    speed: 2.2,
  },
  locked: {
    primary: [244, 63, 94],
    secondary: [34, 211, 238],
    accent: [251, 191, 36],
    speed: 1.7,
  },
};

function rgba(rgb, alpha) {
  return `rgba(${rgb[0]}, ${rgb[1]}, ${rgb[2]}, ${alpha})`;
}

/**
 * Living neural vortex entity rendered at 60 FPS on a crisp HiDPI canvas.
 * Reacts smoothly to VORTEX state (standby, listening, thinking, speaking, warning, locked)
 * and live microphone/voice energy.
 */
export default function VortexCoreCanvas({
  state = "standby",
  audioLevel = 0,
  size = 132,
  className = "",
}) {
  const canvasRef = useRef(null);
  const propsRef = useRef({ state, audioLevel });
  propsRef.current = { state, audioLevel };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    if (!ctx) return undefined;

    let rafId = 0;
    let phase = 0;
    let smoothLevel = 0;
    let lastTime = performance.now();

    const particles = Array.from({ length: 24 }, (_, idx) => ({
      angle: (idx / 24) * Math.PI * 2,
      radiusFactor: 0.42 + (idx % 5) * 0.085,
      speed: (0.45 + (idx % 4) * 0.22) * (idx % 2 === 0 ? 1 : -1),
      dotSize: 1.1 + (idx % 3) * 0.55,
      phaseOffset: idx * 0.7,
    }));

    const render = (now) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;

      const dpr = window.devicePixelRatio || 1;
      const targetPx = Math.round(size * dpr);
      if (canvas.width !== targetPx || canvas.height !== targetPx) {
        canvas.width = targetPx;
        canvas.height = targetPx;
      }

      const { state: activeState, audioLevel: rawLevel } = propsRef.current;
      const palette = PALETTES[activeState] || PALETTES.standby;

      // Synthetic speaking cadence when speaking TTS so voice feels organic
      const speechPulse =
        activeState === "speaking"
          ? 0.35 + 0.35 * Math.abs(Math.sin(now * 0.009)) + 0.2 * Math.abs(Math.cos(now * 0.017))
          : 0;
      const targetLevel = Math.min(1, Math.max(rawLevel || 0, speechPulse));
      smoothLevel += (targetLevel - smoothLevel) * Math.min(1, dt * 14);

      phase += dt * palette.speed * (1 + smoothLevel * 0.8);

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, size, size);

      const cx = size / 2;
      const cy = size / 2;
      const maxR = size * 0.46;

      // 1. Ambient breathing aura
      const breath = 0.5 + 0.5 * Math.sin(phase * 1.4);
      const auraR = maxR * (0.86 + breath * 0.08 + smoothLevel * 0.12);
      const auraGrad = ctx.createRadialGradient(cx, cy, maxR * 0.08, cx, cy, auraR);
      auraGrad.addColorStop(0, rgba(palette.primary, 0.36 + smoothLevel * 0.24));
      auraGrad.addColorStop(0.5, rgba(palette.accent, 0.14 + smoothLevel * 0.1));
      auraGrad.addColorStop(1, rgba(palette.secondary, 0));
      ctx.fillStyle = auraGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, auraR, 0, Math.PI * 2);
      ctx.fill();

      // 2. Outer calibrated HUD ticks & audio-reactive ring
      const segments = 48;
      const ringBase = maxR * 0.78;
      ctx.lineWidth = Math.max(1.2, size * 0.014);
      for (let i = 0; i < segments; i += 1) {
        const theta = (i / segments) * Math.PI * 2 + phase * 0.18;
        const harmonic =
          Math.sin(i * 0.6 + phase * 3.1) * 0.5 + Math.cos(i * 1.1 - phase * 2.2) * 0.5;
        const spike =
          (activeState === "listening" || activeState === "speaking"
            ? (0.04 + smoothLevel * 0.16) * (0.6 + 0.4 * Math.abs(harmonic))
            : 0.025 + 0.02 * Math.abs(harmonic)) * maxR;
        const innerR = ringBase - spike * 0.25;
        const outerR = ringBase + spike;
        const x1 = cx + Math.cos(theta) * innerR;
        const y1 = cy + Math.sin(theta) * innerR;
        const x2 = cx + Math.cos(theta) * outerR;
        const y2 = cy + Math.sin(theta) * outerR;

        ctx.strokeStyle = i % 2 === 0 ? rgba(palette.primary, 0.55 + smoothLevel * 0.35) : rgba(palette.secondary, 0.26);
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();
      }

      // 3. Counter-rotating vortex energy arcs
      const arcRadii = [maxR * 0.62, maxR * 0.49, maxR * 0.36];
      arcRadii.forEach((r, idx) => {
        const dir = idx % 2 === 0 ? 1 : -1;
        const baseRot = phase * (0.75 + idx * 0.35) * dir;
        const arcCount = idx === 0 ? 3 : 2;
        ctx.lineWidth = Math.max(1.4, size * (0.018 - idx * 0.002));
        for (let a = 0; a < arcCount; a += 1) {
          const start = baseRot + (a * Math.PI * 2) / arcCount;
          const span = (Math.PI * (0.45 + smoothLevel * 0.22)) / arcCount * 1.6;
          ctx.strokeStyle = idx === 1 ? rgba(palette.accent, 0.85) : rgba(palette.primary, 0.88);
          ctx.lineCap = "round";
          ctx.beginPath();
          ctx.arc(cx, cy, r + smoothLevel * (idx === 0 ? 3 : 1.5), start, start + span);
          ctx.stroke();
        }
      });

      // 4. Orbiting neural motes
      particles.forEach((p) => {
        const a = p.angle + phase * p.speed * 0.35;
        const wobble = Math.sin(phase * 2 + p.phaseOffset) * (size * 0.018);
        const r = maxR * p.radiusFactor + wobble + smoothLevel * (size * 0.04);
        const px = cx + Math.cos(a) * r;
        const py = cy + Math.sin(a) * r;
        ctx.fillStyle = rgba(palette.primary, 0.45 + 0.35 * breath);
        ctx.beginPath();
        ctx.arc(px, py, Math.max(0.8, (p.dotSize * size) / 132), 0, Math.PI * 2);
        ctx.fill();
      });

      // 5. Inner living nucleus
      const coreR = maxR * (0.20 + breath * 0.025 + smoothLevel * 0.05);
      const coreGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR);
      coreGrad.addColorStop(0, "rgba(255, 255, 255, 0.95)");
      coreGrad.addColorStop(0.45, rgba(palette.primary, 0.9));
      coreGrad.addColorStop(1, rgba(palette.accent, 0.25));
      ctx.fillStyle = coreGrad;
      ctx.beginPath();
      ctx.arc(cx, cy, coreR, 0, Math.PI * 2);
      ctx.fill();

      ctx.restore();
      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(rafId);
  }, [size]);

  return (
    <canvas
      ref={canvasRef}
      style={{ width: size, height: size }}
      className={`pointer-events-none select-none ${className}`}
      aria-hidden="true"
    />
  );
}
