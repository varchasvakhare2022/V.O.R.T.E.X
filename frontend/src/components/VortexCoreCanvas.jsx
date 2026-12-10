import { useEffect, useRef } from "react";

const TAU = Math.PI * 2;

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

const READOUT_GLYPHS = {
  bolt: ["..##", ".##.", "####", ".##.", "##.."],
  excl: ["##", "##", "..", "##"],
  check: ["....#", "...#.", "#.#..", ".#..."],
  clock: [".###.", "#.#.#", "#.##.", "#...#", ".###."],
  heart: [".#.#.", "#####", ".###.", "..#.."],
  flame: [".#..", "###.", "####", ".##."],
};

// Fixed radar target blips (normalized polar coords: angle, radiusPct)
const RADAR_PINGS = [
  [0.7, 0.52],
  [2.4, 0.68],
  [4.1, 0.44],
  [5.4, 0.76],
];

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

/**
 * Morphing 3D LED-matrix JARVIS object.
 * Supports seamless animated transformations between:
 *  - form="sphere": 3D golden-spiral Bayer-dithered globe with voice ripples
 *  - form="reticle": Roamies HUD 4-arc targeting reticle + corner brackets
 *  - form="search": Rotating LED radar scanner sweep + phosphor target pings
 * Plus optional corner HUD readout glyph (`bolt`, `check`, `excl`, `clock`, `heart`, `flame`).
 */
export default function VortexCoreCanvas({
  state = "standby",
  form = "sphere",
  glyph = null,
  audioLevel = 0,
  size = 132,
  className = "",
}) {
  const canvasRef = useRef(null);
  const propsRef = useRef({ state, form, glyph, audioLevel });
  propsRef.current = { state, form, glyph, audioLevel };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    if (!ctx) return undefined;

    let rafId = 0;
    let spin = 0;
    let t = 0;
    let smoothLevel = 0;
    let morphReticle = 0;
    let morphSearch = 0;
    let lastTime = performance.now();

    const gridPx = size >= 110 ? 3.4 : size >= 48 ? 2.4 : 1.9;
    const dotPx = Math.max(1.3, gridPx - 0.85);
    const cols = Math.max(16, Math.floor(size / gridPx));
    const rows = cols;
    const buffer = new Uint8Array(cols * rows);
    const dots = size < 68 ? SPHERE_SMALL : SPHERE_LARGE;

    const put = (gx, gy, level) => {
      if (level <= 0) return;
      const ix = Math.round(gx);
      const iy = Math.round(gy);
      if (ix < 0 || iy < 0 || ix >= cols || iy >= rows) return;
      const idx = iy * cols + ix;
      if (level > buffer[idx]) buffer[idx] = level;
    };

    const drawSphere = (cx, cy, rad, activeState, intensity) => {
      if (intensity <= 0.05) return;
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
      const scaleOut = rad * breath * (0.45 + 0.55 * intensity);

      for (let i = 0; i < dots.length; i += 1) {
        const p = dots[i];
        const band =
          Math.sin(p[1] * 7 - t * (activeState === "speaking" ? 9 : 3.2)) * 0.5 +
          Math.sin(Math.atan2(p[2], p[0]) * 5 + t * 4) * 0.5;
        const r = scaleOut * (1 + wavy * 0.16 * band);

        const x = p[0] * cyw + p[2] * syw;
        let z = -p[0] * syw + p[2] * cyw;
        const y = p[1] * cp - z * sp;
        z = p[1] * sp + z * cp;

        const px = cx + x * r + shake;
        const py = cy + y * r;

        if (z < -0.15) {
          if (intensity > 0.45 && bayerThreshold(Math.floor(px), Math.floor(py)) < 0.48) {
            put(px, py, 1);
          }
          continue;
        }

        const lam = clamp(-x * 0.45 - y * 0.6 + z * 0.66, 0, 1);
        const lv = (1 + lam * 1.7 + Math.max(0, band) * wavy * 1.5 + (z > 0.7 ? 0.55 : 0)) * intensity;
        put(px, py, clamp(Math.round(lv), 1, 4));
      }

      // Core heart
      const hr = Math.max(1, Math.round(rad * (0.17 + smoothLevel * 0.09) * (0.6 + 0.4 * intensity)));
      const blinkClosed = activeState === "standby" && intensity > 0.8 && t % 5.2 > 5.06;
      const hh = blinkClosed ? 0 : hr;
      for (let y = -hr - 1; y <= hr + 1; y += 1) {
        for (let x = -hr - 1; x <= hr + 1; x += 1) {
          const d = Math.hypot(x / (hr + 0.5), y / (hh + 0.5 || 0.5));
          if (d > 1.35) continue;
          const lv = d < 0.55 ? 5 : d < 1 ? 4 : 2;
          put(cx + x + shake, cy + y, Math.max(1, Math.round(lv * intensity)));
        }
      }
      if (hh === 0) {
        for (let x = -hr; x <= hr; x += 1) put(cx + x + shake, cy, 5);
      }

      if (activeState === "thinking" && intensity > 0.5) {
        for (let i = 0; i < 11; i += 1) {
          const a = t * 3.5 - i * 0.08;
          put(
            cx + Math.cos(a) * (rad + 2.2),
            cy + Math.sin(a) * (rad + 2.2) * 0.96,
            i < 3 ? 5 : i < 7 ? 4 : 2,
          );
        }
      }
    };

    const drawReticle = (cx, cy, rad, intensity) => {
      if (intensity <= 0.04) return;
      const rRing = rad * (0.76 + smoothLevel * 0.14) * (0.75 + 0.25 * intensity);
      const rot = t * 2.1;

      // 4 segmented HUD arcs (matching Roamies jarvis.js cursor())
      for (let i = 0; i < 64; i += 1) {
        if ((i + 4) % 16 < 3) continue;
        const a = (i / 64) * TAU + rot;
        put(cx + Math.cos(a) * rRing, cy + Math.sin(a) * rRing, intensity > 0.5 ? 4 : 2);
      }

      // Outer counter-rotating diagonal bracket ticks
      const diag = rad * (0.98 + 0.05 * Math.sin(t * 5));
      for (let q = 0; q < 4; q += 1) {
        const a = q * (TAU / 4) + TAU / 8 - rot * 0.35;
        for (let step = -1; step <= 1; step += 1) {
          const d = diag + step * 0.9;
          put(cx + Math.cos(a) * d, cy + Math.sin(a) * d, step === 0 ? 5 : 3);
        }
      }

      // Precision core cross + orbiting tracer dot
      put(cx, cy, 5);
      put(cx + 1, cy, 4);
      put(cx - 1, cy, 4);
      put(cx, cy + 1, 4);
      put(cx, cy - 1, 4);
      if (intensity > 0.65) {
        const chaseA = t * 5.2;
        put(cx + Math.cos(chaseA) * rRing, cy + Math.sin(chaseA) * rRing, 5);
      }
    };

    const drawSearchRadar = (cx, cy, rad, intensity) => {
      if (intensity <= 0.04) return;
      const rOuter = rad * (0.9 + 0.1 * intensity);
      const rInner = rOuter * 0.5;
      const stepsOuter = Math.max(28, Math.round(rOuter * 5));

      // Concentric dashed radar rings
      for (let i = 0; i < stepsOuter; i += 1) {
        if (i % 3 === 0) continue;
        const a = (i / stepsOuter) * TAU;
        put(cx + Math.cos(a) * rOuter, cy + Math.sin(a) * rOuter, 2);
        if (i % 2 === 0) {
          put(cx + Math.cos(a) * rInner, cy + Math.sin(a) * rInner, 2);
        }
      }

      // Faint reticle axes
      for (let d = -Math.round(rOuter); d <= Math.round(rOuter); d += 2) {
        put(cx + d, cy, 1);
        put(cx, cy + d, 1);
      }

      // Rotating radar sweep wedge + trailing phosphor fade
      const sweep = t * 3.8;
      for (let trail = 0; trail < 14; trail += 1) {
        const a = sweep - trail * 0.085;
        const lv = trail < 2 ? 5 : trail < 6 ? 4 : trail < 10 ? 3 : 2;
        const radialSamples = Math.max(4, Math.round(rOuter));
        for (let r = 1; r <= radialSamples; r += 1) {
          const dist = (r / radialSamples) * rOuter;
          put(cx + Math.cos(a) * dist, cy + Math.sin(a) * dist, lv);
        }
      }

      // Illuminating target blips as the radar beam passes them
      for (let pIdx = 0; pIdx < RADAR_PINGS.length; pIdx += 1) {
        const [ang, rp] = RADAR_PINGS[pIdx];
        const delta = ((sweep - ang) % TAU + TAU) % TAU;
        if (delta < 2.1) {
          const lv = delta < 0.7 ? 5 : delta < 1.3 ? 4 : 2;
          const bx = cx + Math.cos(ang) * rOuter * rp;
          const by = cy + Math.sin(ang) * rOuter * rp;
          put(bx, by, lv);
          if (lv >= 4) {
            put(bx + 1, by, 3);
            put(bx, by + 1, 3);
          }
        }
      }

      put(cx, cy, 5);
    };

    const drawReadoutBadge = (glyphKey) => {
      const bitmap = READOUT_GLYPHS[glyphKey];
      if (!bitmap || cols < 18) return;
      const gh = bitmap.length;
      const gw = bitmap[0].length;
      const x0 = cols - gw - 2;
      const y0 = 1;
      // Micro corner brackets + bright symbol
      put(x0 - 1, y0, 3);
      put(x0 + gw, y0, 3);
      put(x0 - 1, y0 + gh - 1, 3);
      put(x0 + gw, y0 + gh - 1, 3);
      for (let r = 0; r < gh; r += 1) {
        for (let c = 0; c < gw; c += 1) {
          if (bitmap[r][c] === "#") {
            put(x0 + c, y0 + r, 5);
          }
        }
      }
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

      const { state: activeState, form: activeForm, glyph: activeGlyph, audioLevel: rawLevel } = propsRef.current;
      const palette = LED_PALETTES[activeState] || LED_PALETTES.standby;

      const targetReticle = activeForm === "reticle" ? 1 : 0;
      const targetSearch = activeForm === "search" ? 1 : 0;
      const blendRate = Math.min(1, dt * 11);
      morphReticle += (targetReticle - morphReticle) * blendRate;
      morphSearch += (targetSearch - morphSearch) * blendRate;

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

      const altWeight = Math.max(morphReticle, morphSearch);
      const sphereWeight = clamp(1 - altWeight * 0.86, 0.14, 1);

      drawSphere(cx, cy, rad, activeState, sphereWeight);
      drawReticle(cx, cy, rad, morphReticle);
      drawSearchRadar(cx, cy, rad, morphSearch);
      if (activeGlyph) {
        drawReadoutBadge(activeGlyph);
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
