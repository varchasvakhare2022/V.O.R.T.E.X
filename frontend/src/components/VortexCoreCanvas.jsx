import { useEffect, useRef } from "react";

// Bayer 4x4 threshold matrix normalized 0..1 (matches Roamies 10-dither.js / jarvis.js)
const BAYER_4 = Float32Array.from(
  [
    0, 8, 2, 10,
    12, 4, 14, 6,
    3, 11, 1, 9,
    15, 7, 13, 5,
  ],
  (v) => (v + 0.5) / 16,
);

function bayerThreshold(gx, gy) {
  return BAYER_4[((gy & 3) << 2) | (gx & 3)];
}

function buildSpherePoints(count) {
  return Array.from({ length: count }, (_, i) => {
    const y = 1 - (2 * (i + 0.5)) / count;
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const a = i * 2.39996;
    return [Math.cos(a) * r, y, Math.sin(a) * r];
  });
}

const SPHERE_LARGE = buildSpherePoints(520);
const SPHERE_SMALL = buildSpherePoints(240);

// 5-level phosphor LED palettes modeled directly after Roamies' LED matrix look
const LED_PALETTES = {
  standby: ["#0b2b2b", "#175e5a", "#2ab8a8", "#78ffe2", "#e8fffa"],
  listening: ["#0b302b", "#1a7568", "#42d9bd", "#78ffe2", "#ffffff"],
  thinking: ["#0d2e35", "#1f6f7a", "#4bd6cb", "#a8ffed", "#ffffff"],
  speaking: ["#0b2e30", "#1b6d6b", "#38c7b8", "#78ffe2", "#ffffff"],
  warning: ["#2e1b12", "#754325", "#cc7a45", "#ffd480", "#fff4d9"],
  locked: ["#2d1414", "#702c28", "#c25a52", "#ffb4a8", "#fff0ed"],
};

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

/**
 * 3D golden-spiral LED-dot JARVIS sphere with Bayer back-face dithering,
 * reactive audio surface ripples, core heart pulse, and scanning arc.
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
    let spin = 0;
    let t = 0;
    let smoothLevel = 0;
    let lastTime = performance.now();

    const gridPx = size >= 110 ? 3.4 : size >= 48 ? 2.6 : 1.9;
    const dotPx = Math.max(1.3, gridPx - 0.85);
    const cols = Math.max(16, Math.floor(size / gridPx));
    const rows = cols;
    const buffer = new Uint8Array(cols * rows);
    const dots = size < 68 ? SPHERE_SMALL : SPHERE_LARGE;

    const put = (gx, gy, level) => {
      const ix = Math.round(gx);
      const iy = Math.round(gy);
      if (ix < 0 || iy < 0 || ix >= cols || iy >= rows) return;
      const idx = iy * cols + ix;
      if (level > buffer[idx]) buffer[idx] = level;
    };

    const render = (now) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      t += dt;

      const dpr = window.devicePixelRatio || 1;
      const targetPx = Math.round(size * dpr);
      if (canvas.width !== targetPx || canvas.height !== targetPx) {
        canvas.width = targetPx;
        canvas.height = targetPx;
      }

      const { state: activeState, audioLevel: rawLevel } = propsRef.current;
      const palette = LED_PALETTES[activeState] || LED_PALETTES.standby;

      const speechWave =
        activeState === "speaking"
          ? 0.42 + 0.34 * Math.abs(Math.sin(t * 11.3)) * Math.abs(Math.sin(t * 2.9 + 1)) + 0.18 * Math.sin(t * 21)
          : activeState === "listening"
            ? 0.25 + 0.2 * Math.abs(Math.sin(t * 4.5))
            : 0;
      const targetLevel = clamp(Math.max(rawLevel || 0, speechWave), 0, 1);
      smoothLevel += (targetLevel - smoothLevel) * Math.min(1, dt * 14);

      const spinRate =
        activeState === "thinking"
          ? 1.85
          : activeState === "warning"
            ? 1.15
            : activeState === "speaking"
              ? 0.65
              : 0.34;
      spin += spinRate * dt;

      buffer.fill(0);

      const cx = (cols - 1) / 2;
      const cy = (rows - 1) / 2;
      const rad = cols * 0.38;
      const yaw = spin;
      const pitch = -0.38 + (activeState === "thinking" ? Math.sin(t * 2.2) * 0.14 : 0);
      const cyw = Math.cos(yaw);
      const syw = Math.sin(yaw);
      const cp = Math.cos(pitch);
      const sp = Math.sin(pitch);

      const shake =
        activeState === "warning" && t % 0.9 < 0.28 ? Math.sin(t * 48) * 0.55 : 0;
      const breath = 1 + 0.018 * Math.sin(t * 1.6);
      const wavy =
        activeState === "speaking" || activeState === "listening"
          ? 0.35 + smoothLevel * 0.75
          : activeState === "thinking"
            ? 0.35
            : 0.12;

      for (let i = 0; i < dots.length; i += 1) {
        const p = dots[i];
        const band =
          Math.sin(p[1] * 7 - t * (activeState === "speaking" ? 9 : 3.2)) * 0.5 +
          Math.sin(Math.atan2(p[2], p[0]) * 5 + t * 4) * 0.5;
        const r = rad * breath * (1 + wavy * 0.16 * band);

        const x = p[0] * cyw + p[2] * syw;
        let z = -p[0] * syw + p[2] * cyw;
        const y = p[1] * cp - z * sp;
        z = p[1] * sp + z * cp;

        const px = cx + x * r + shake;
        const py = cy + y * r;

        if (z < -0.15) {
          if (bayerThreshold(Math.floor(px), Math.floor(py)) < 0.48) {
            put(px, py, 1);
          }
          continue;
        }

        const lam = clamp(-x * 0.45 - y * 0.6 + z * 0.66, 0, 1);
        const lv = 1 + lam * 1.7 + Math.max(0, band) * wavy * 1.5 + (z > 0.7 ? 0.55 : 0);
        put(px, py, clamp(Math.round(lv), 1, 4));
      }

      // Glowing LED core heart swelling with voice/activity
      const hr = Math.max(1, Math.round(rad * (0.17 + smoothLevel * 0.09)));
      const blinkClosed = activeState === "standby" && t % 5.2 > 5.06;
      const hh = blinkClosed ? 0 : hr;
      for (let y = -hr - 1; y <= hr + 1; y += 1) {
        for (let x = -hr - 1; x <= hr + 1; x += 1) {
          const d = Math.hypot(x / (hr + 0.5), y / (hh + 0.5 || 0.5));
          if (d > 1.35) continue;
          put(cx + x + shake, cy + y, d < 0.55 ? 5 : d < 1 ? 4 : 2);
        }
      }
      if (hh === 0) {
        for (let x = -hr; x <= hr; x += 1) put(cx + x + shake, cy, 5);
      }

      // Thinking HUD orbital scanner sweep
      if (activeState === "thinking") {
        for (let i = 0; i < 11; i += 1) {
          const a = t * 3.5 - i * 0.08;
          put(
            cx + Math.cos(a) * (rad + 2.2),
            cy + Math.sin(a) * (rad + 2.2) * 0.96,
            i < 3 ? 5 : i < 7 ? 4 : 2,
          );
        }
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, size, size);

      const offsetX = (size - cols * gridPx) / 2;
      const offsetY = (size - rows * gridPx) / 2;

      for (let row = 0; row < rows; row += 1) {
        const yPos = offsetY + row * gridPx;
        for (let col = 0; col < cols; col += 1) {
          const lv = buffer[row * cols + col];
          if (!lv) continue;
          ctx.fillStyle = palette[lv - 1];
          const xPos = offsetX + col * gridPx;
          if (lv >= 4) {
            ctx.shadowColor = palette[3];
            ctx.shadowBlur = lv === 5 ? 6 : 3;
          } else {
            ctx.shadowBlur = 0;
          }
          ctx.fillRect(xPos, yPos, dotPx, dotPx);
        }
      }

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
