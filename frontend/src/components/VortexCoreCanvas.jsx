import { useEffect, useRef } from "react";

const TAU = Math.PI * 2;

const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
const smooth = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));
const damp = (a, b, lambda, dt) => a + (b - a) * (1 - Math.exp(-lambda * dt));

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
const SPHERE_SMALL = buildSpherePoints(250);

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

/**
 * Morphing 3D LED-matrix JARVIS object with Roamies-grade physics:
 *  - Damped Spring squash-and-stretch + shockwave ring on state/form/glyph changes
 *  - Smooth cursor gaze tracking (3D sphere & glowing heart subtly track pointer)
 *  - Smooth sinusoidal eyelid blink
 *  - Animated forms: sphere | reticle | search | bars
 *  - Animated projector HUD readout glyph (`bolt`, `check`, `excl`, `clock`, `heart`, `flame`)
 */
export default function VortexCoreCanvas({
  state = "standby",
  look: companionLook = "jarvis",
  form = "sphere",
  glyph = null,
  audioLevel = 0,
  hovered = false,
  size = 132,
  interactive = true,
  className = "",
}) {
  const canvasRef = useRef(null);
  const propsRef = useRef({ state, companionLook, form, glyph, audioLevel, hovered });
  propsRef.current = { state, companionLook, form, glyph, audioLevel, hovered };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return undefined;

    let rafId = 0;
    let spin = 0;
    let t = 0;
    let smoothLevel = 0;
    let hoverBoost = 0;
    let morphReticle = form === "reticle" ? 1 : 0;
    let morphSearch = form === "search" ? 1 : 0;
    let morphBars = form === "bars" ? 1 : 0;
    let lastTime = performance.now();

    // Roamies damped Spring state for squash/pop + shockwave
    let sqPos = 0;
    let sqVel = 0;
    let pulseProgress = 1;
    let prevState = state;
    let prevForm = form;
    let prevGlyph = glyph;
    let prevHovered = hovered;
    let glyphAge = glyph ? 0.25 : 0;

    // Cursor gaze tracking [-1..1]
    const pointerTarget = [0, 0];
    const look = [0, 0];

    // Smooth sinusoidal blink controller
    let nextBlinkAt = 3.2;
    let blinkTimer = -1;

    const triggerImpulse = (strength = 1.15, withRing = true) => {
      sqVel += strength * 7.5;
      if (withRing) pulseProgress = 0;
    };

    const onPointerMove = (e) => {
      if (!interactive) return;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const centerX = rect.left + rect.width * 0.5;
      const centerY = rect.top + rect.height * 0.5;
      const span = Math.max(240, window.innerWidth * 0.42);
      pointerTarget[0] = clamp((e.clientX - centerX) / span, -1, 1);
      pointerTarget[1] = clamp((e.clientY - centerY) / span, -1, 1);
    };

    const onPointerDown = () => {
      if (interactive) triggerImpulse(1.3, true);
    };

    if (interactive && typeof window !== "undefined") {
      window.addEventListener("pointermove", onPointerMove, { passive: true });
      canvas.addEventListener("pointerdown", onPointerDown, { passive: true });
    }

    const gridPx = size >= 110 ? 3.3 : size >= 48 ? 2.4 : 1.9;
    const dotPx = Math.max(1.3, gridPx - 0.85);
    const cols = Math.max(16, Math.floor(size / gridPx));
    const rows = cols;
    const totalCells = cols * rows;
    const buffer = new Uint8Array(totalCells);
    const dots = size < 68 ? SPHERE_SMALL : SPHERE_LARGE;

    const put = (gx, gy, level) => {
      if (level <= 0) return;
      const ix = Math.round(gx);
      const iy = Math.round(gy);
      if (ix < 0 || iy < 0 || ix >= cols || iy >= rows) return;
      const idx = iy * cols + ix;
      if (level > buffer[idx]) buffer[idx] = level;
    };

    const drawSphere = (cx, cy, rad, activeState, intensity, openEye) => {
      if (intensity <= 0.04) return;
      const yaw = spin + look[0] * 0.52;
      const pitch =
        -0.38 +
        look[1] * 0.28 +
        (activeState === "thinking" ? Math.sin(t * 2.2) * 0.14 : 0);
      const cyw = Math.cos(yaw);
      const syw = Math.sin(yaw);
      const cp = Math.cos(pitch);
      const sp = Math.sin(pitch);

      const sx = 1 + sqPos * 0.085;
      const sy = 1 - sqPos * 0.065;
      const shake =
        activeState === "warning" && t % 0.9 < 0.28 ? Math.sin(t * 48) * 0.55 : 0;
      const breath = 1 + 0.018 * Math.sin(t * 1.6);
      const wavy =
        activeState === "speaking" || activeState === "listening"
          ? 0.35 + smoothLevel * 0.78
          : activeState === "thinking"
            ? 0.38
            : 0.12;
      const scaleOut = rad * breath * (0.45 + 0.55 * intensity);

      for (let i = 0; i < dots.length; i += 1) {
        const p = dots[i];
        const band =
          Math.sin(p[1] * 7 - t * (activeState === "speaking" ? 9.5 : 3.2)) * 0.5 +
          Math.sin(Math.atan2(p[2], p[0]) * 5 + t * 4) * 0.5;
        const r = scaleOut * (1 + wavy * 0.16 * band);

        const x = p[0] * cyw + p[2] * syw;
        let z = -p[0] * syw + p[2] * cyw;
        const y = p[1] * cp - z * sp;
        z = p[1] * sp + z * cp;

        const px = cx + x * r * sx + shake;
        const py = cy + y * r * sy;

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

      // Gaze-tracking luminous core heart + smooth blink
      const hr = Math.max(1, Math.round(rad * (0.17 + smoothLevel * 0.09) * (0.6 + 0.4 * intensity)));
      const hx = Math.round(cx + look[0] * rad * 0.2 + shake);
      const hy = Math.round(cy + look[1] * rad * 0.16);
      const hh = Math.max(0, Math.round(hr * openEye));
      for (let y = -hr - 1; y <= hr + 1; y += 1) {
        for (let x = -hr - 1; x <= hr + 1; x += 1) {
          const d = Math.hypot(x / (hr + 0.5), y / (hh + 0.5 || 0.5));
          if (d > 1.35) continue;
          const lv = d < 0.55 ? 5 : d < 1 ? 4 : 2;
          put(hx + x, hy + y, Math.max(1, Math.round(lv * intensity)));
        }
      }
      if (hh === 0) {
        for (let x = -hr; x <= hr; x += 1) put(hx + x, hy, 5);
      }

      if (activeState === "thinking" && intensity > 0.45) {
        for (let i = 0; i < 12; i += 1) {
          const a = t * 3.6 - i * 0.085;
          put(
            cx + Math.cos(a) * (rad + 2.2),
            cy + Math.sin(a) * (rad + 2.2) * 0.96,
            i < 3 ? 5 : i < 7 ? 4 : 2,
          );
        }
      }
    };

    const drawReticle = (cx, cy, rad, intensity, openEye) => {
      if (intensity <= 0.04) return;
      const rRing = rad * (0.76 + smoothLevel * 0.14) * (0.75 + 0.25 * intensity);
      const rot = t * 2.2;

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

      // Precision gaze-tilted crosshair + orbiting tracer dot
      const gx = cx + look[0] * 1.4;
      const gy = cy + look[1] * 1.2;
      if (openEye < 0.3) {
        put(gx - 1, gy, 4);
        put(gx, gy, 5);
        put(gx + 1, gy, 4);
      } else {
        put(gx, gy, 5);
        put(gx + 1, gy, 4);
        put(gx - 1, gy, 4);
        put(gx, gy + 1, 4);
        put(gx, gy - 1, 4);
      }
      if (intensity > 0.6) {
        const chaseA = t * 5.4;
        put(cx + Math.cos(chaseA) * rRing, cy + Math.sin(chaseA) * rRing, 5);
      }
    };

    const drawSearchRadar = (cx, cy, rad, intensity) => {
      if (intensity <= 0.04) return;
      const rOuter = rad * (0.9 + 0.1 * intensity);
      const rInner = rOuter * 0.5;
      const stepsOuter = Math.max(28, Math.round(rOuter * 5));

      for (let i = 0; i < stepsOuter; i += 1) {
        if (i % 3 === 0) continue;
        const a = (i / stepsOuter) * TAU;
        put(cx + Math.cos(a) * rOuter, cy + Math.sin(a) * rOuter, 2);
        if (i % 2 === 0) {
          put(cx + Math.cos(a) * rInner, cy + Math.sin(a) * rInner, 2);
        }
      }

      for (let d = -Math.round(rOuter); d <= Math.round(rOuter); d += 2) {
        put(cx + d, cy, 1);
        put(cx, cy + d, 1);
      }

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

      for (let pIdx = 0; pIdx < RADAR_PINGS.length; pIdx += 1) {
        const [ang, rp] = RADAR_PINGS[pIdx];
        const delta = ((sweep - ang) % TAU + TAU) % TAU;
        if (delta < 2.2) {
          const lv = delta < 0.65 ? 5 : delta < 1.35 ? 4 : 2;
          const bx = cx + Math.cos(ang) * rOuter * rp;
          const by = cy + Math.sin(ang) * rOuter * rp;
          put(bx, by, lv);
          if (lv >= 4) {
            put(bx + 1, by, 3);
            put(bx - 1, by, 3);
            put(bx, by + 1, 3);
            put(bx, by - 1, 3);
          }
        }
      }

      put(cx, cy, 5);
    };

    const drawAltLook = (kind, cx, cy, rad, activeState, intensity, openEye) => {
      if (intensity <= 0.04) return;
      const sx = 1 + sqPos * 0.095;
      const sy = 1 - sqPos * 0.075;
      const gx = look[0] * rad * 0.16;
      const gy = look[1] * rad * 0.14;
      const bob = Math.sin(t * (activeState === "speaking" ? 9 : 2.1)) * (activeState === "speaking" ? 0.55 : 0.25);

      if (kind === "roamie") {
        // Bouncy rounded pixel creature with ears/antennae & expressive blinking eyes
        const r = rad * (0.9 + 0.04 * Math.sin(t * 2.2) + smoothLevel * 0.08);
        for (let y = -Math.ceil(r * 1.25); y <= Math.ceil(r); y += 1) {
          for (let x = -Math.ceil(r); x <= Math.ceil(r); x += 1) {
            const d = Math.hypot(x / (r * sx), (y - bob) / (r * sy * 0.92));
            const earL = Math.hypot((x + r * 0.42) / (r * 0.2), (y + r * 0.92 - bob) / (r * 0.28));
            const earR = Math.hypot((x - r * 0.42) / (r * 0.2), (y + r * 0.92 - bob) / (r * 0.28));
            const best = Math.min(d, earL, earR);
            if (best > 1.02) continue;
            if (best > 0.84) put(cx + x, cy + y, 4);
            else if (bayerThreshold(Math.floor(cx + x), Math.floor(cy + y)) < 0.72) put(cx + x, cy + y, best < 0.48 ? 3 : 2);
          }
        }
        // Two glowing square eyes + smiling bar when speaking
        const eyeY = Math.round(cy - r * 0.1 + gy + bob);
        const eyeH = Math.max(0, Math.round(Math.max(1, r * 0.16) * openEye));
        for (const side of [-1, 1]) {
          const ex = Math.round(cx + side * r * 0.34 + gx);
          for (let dy = -eyeH; dy <= eyeH; dy += 1) {
            put(ex, eyeY + dy, 5);
            put(ex + side, eyeY + dy, 4);
          }
        }
        if (activeState === "speaking") {
          const mw = Math.max(1, Math.round(r * (0.18 + smoothLevel * 0.16)));
          for (let mx = -mw; mx <= mw; mx += 1) put(cx + mx + gx * 0.5, eyeY + Math.max(2, Math.round(r * 0.3)), 5);
        }
        return;
      }

      if (kind === "glayos") {
        // Triangular chassis with single sweeping cyan lens eye
        const r = rad * 0.95;
        for (let y = -Math.ceil(r); y <= Math.ceil(r * 0.95); y += 1) {
          const frac = (y + r) / (r * 1.95);
          const halfW = Math.round(r * (0.35 + frac * 0.65) * sx);
          for (let x = -halfW; x <= halfW; x += 1) {
            const onEdge = Math.abs(x) >= halfW - 1 || y <= -r + 1 || y >= r * 0.95 - 1;
            if (onEdge) put(cx + x, cy + y, 4);
            else if ((Math.abs(x) + Math.abs(y)) % 2 === 0) put(cx + x, cy + y, 2);
          }
        }
        const ox = Math.round(cx + gx * 1.3);
        const oy = Math.round(cy + r * 0.08 + gy);
        const or = Math.max(1.5, r * (0.24 + smoothLevel * 0.08));
        for (let y = -Math.ceil(or); y <= Math.ceil(or); y += 1) {
          for (let x = -Math.ceil(or); x <= Math.ceil(or); x += 1) {
            const d = Math.hypot(x, y / Math.max(0.25, openEye));
            if (d <= or) put(ox + x, oy + y, d < or * 0.45 ? 5 : 4);
          }
        }
        return;
      }

      // ultren: Armored dual-visor robot core
      const r = rad * 0.92;
      for (let y = -Math.ceil(r * 0.85); y <= Math.ceil(r * 0.85); y += 1) {
        const w = Math.round(r * (0.92 - Math.abs(y / (r * 2.4))) * sx);
        for (let x = -w; x <= w; x += 1) {
          const border = Math.abs(x) >= w - 1 || Math.abs(y) >= r * 0.85 - 1.2;
          if (border) put(cx + x, cy + y, 4);
          else if (Math.abs(y) < r * 0.25) put(cx + x, cy + y, 1);
          else if (bayerThreshold(Math.floor(cx + x), Math.floor(cy + y)) < 0.55) put(cx + x, cy + y, 2);
        }
      }
      const ey = Math.round(cy - r * 0.05 + gy * 0.7);
      for (const side of [-1, 1]) {
        const ex = Math.round(cx + side * r * 0.42 + gx);
        for (let dx = -2; dx <= 2; dx += 1) {
          put(ex + dx, ey, 5);
          if (openEye > 0.35 && Math.abs(dx) <= 1) put(ex + dx, ey - 1, 4);
        }
      }
      if (activeState === "speaking") {
        for (let b = -3; b <= 3; b += 1) {
          const h = Math.max(0, Math.round(smoothLevel * 2.2 * Math.abs(Math.sin(t * 14 + b))));
          for (let dy = 0; dy <= h; dy += 1) put(cx + b * 1.4, cy + r * 0.4 + dy, 5);
        }
      }
    };

    const drawEqualizerBars = (cx, cy, rad, intensity) => {
      if (intensity <= 0.04) return;
      const bands = 7;
      const span = rad * 1.45;
      const step = span / (bands - 1);
      const baseH = rad * 0.9 * intensity;
      for (let b = 0; b < bands; b += 1) {
        const bx = cx - span * 0.5 + b * step;
        const centerShape = 1 - Math.abs(b - (bands - 1) / 2) / 4.2;
        const amp = clamp(
          0.32 +
            (0.45 + smoothLevel * 0.55) *
              Math.abs(Math.sin(t * 7.2 - b * 0.65)) *
              centerShape,
          0.2,
          1,
        );
        const h = Math.max(2, Math.round(baseH * amp));
        for (let dy = -h; dy <= h; dy += 1) {
          const norm = Math.abs(dy) / Math.max(1, h);
          const lv = norm > 0.78 ? 5 : norm > 0.4 ? 4 : 3;
          put(bx, cy + dy, lv);
        }
      }
    };

    const drawShockwave = (cx, cy, rad) => {
      if (pulseProgress >= 1) return;
      const easeOut = 1 - Math.pow(1 - pulseProgress, 3);
      const rRing = rad * (0.45 + easeOut * 0.72);
      const steps = Math.max(24, Math.round(rRing * 4));
      const lv = pulseProgress < 0.35 ? 5 : pulseProgress < 0.7 ? 3 : 2;
      for (let i = 0; i < steps; i += 2) {
        const a = (i / steps) * TAU;
        put(cx + Math.cos(a) * rRing, cy + Math.sin(a) * rRing, lv);
      }
    };

    const drawReadoutBadge = (glyphKey, age) => {
      const bitmap = READOUT_GLYPHS[glyphKey];
      if (!bitmap || cols < 18) return;
      const gh = bitmap.length;
      const gw = bitmap[0].length;
      // Animated bracket fly-out like Roamies jarvis.readout()
      const open = smooth(age / 0.22);
      const x0 = cols - gw - 2;
      const y0 = 1;
      const arm = Math.max(1, Math.round(2 * open));
      for (let i = 0; i <= arm; i += 1) {
        put(x0 - 1 + i, y0, 3);
        put(x0 + gw - i, y0, 3);
        put(x0 - 1 + i, y0 + gh - 1, 3);
        put(x0 + gw - i, y0 + gh - 1, 3);
      }
      // Projector scan line dropping across the badge during initial reveal
      if (age < 0.36) {
        const sy = Math.round(y0 + (gh - 1) * (age / 0.36));
        for (let c = 0; c < gw; c += 1) put(x0 + c, sy, 2);
      }
      if (age > 0.08) {
        for (let r = 0; r < gh; r += 1) {
          for (let c = 0; c < gw; c += 1) {
            if (bitmap[r][c] === "#") {
              if (age < 0.28 && ((c * 5 + r * 3 + Math.floor(age * 45)) % 4) === 0) continue;
              put(x0 + c, y0 + r, 5);
            }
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

      const { state: activeState, companionLook: activeLook, form: activeForm, glyph: activeGlyph, audioLevel: rawLevel, hovered: isHovered } = propsRef.current;

      if (isHovered !== prevHovered) {
        prevHovered = isHovered;
        if (isHovered) triggerImpulse(0.45, false);
      }
      hoverBoost = damp(hoverBoost, isHovered ? 1 : 0, 12, dt);

      if (activeState !== prevState) {
        prevState = activeState;
        triggerImpulse(activeState === "speaking" || activeState === "thinking" ? 1.2 : 0.85, true);
      }
      if (activeForm !== prevForm) {
        prevForm = activeForm;
        triggerImpulse(1.35, true);
      }
      if (activeGlyph !== prevGlyph) {
        prevGlyph = activeGlyph;
        glyphAge = 0;
        if (activeGlyph) triggerImpulse(0.95, false);
      }
      if (activeGlyph) {
        glyphAge += dt;
      }

      // Smooth damped Spring update
      const force = -190 * sqPos - 14 * sqVel;
      sqVel += force * dt;
      sqPos += sqVel * dt;
      if (pulseProgress < 1) {
        pulseProgress = Math.min(1, pulseProgress + dt * 2.1);
      }

      // Exponentially smoothed cursor gaze
      look[0] = damp(look[0], pointerTarget[0], 10, dt);
      look[1] = damp(look[1], pointerTarget[1], 10, dt);

      // Smooth eyelid blink cycle
      let openEye = 1;
      if (blinkTimer < 0 && t >= nextBlinkAt) {
        blinkTimer = 0;
      }
      if (blinkTimer >= 0) {
        blinkTimer += dt;
        const p = blinkTimer / 0.18;
        if (p >= 1) {
          blinkTimer = -1;
          nextBlinkAt = t + 3.4 + (t % 2.1);
        } else {
          openEye = Math.abs(Math.cos(p * Math.PI));
        }
      }

      const palette = LED_PALETTES[activeState] || LED_PALETTES.standby;

      // Exponentially smoothed morph weights (frame-rate independent)
      morphReticle = damp(morphReticle, activeForm === "reticle" ? 1 : 0, 12, dt);
      morphSearch = damp(morphSearch, activeForm === "search" ? 1 : 0, 12, dt);
      morphBars = damp(morphBars, activeForm === "bars" ? 1 : 0, 12, dt);

      const speechWave =
        activeState === "speaking"
          ? 0.42 + 0.34 * Math.abs(Math.sin(t * 11.3)) * Math.abs(Math.sin(t * 2.9 + 1)) + 0.18 * Math.sin(t * 21)
          : activeState === "listening"
            ? 0.25 + 0.2 * Math.abs(Math.sin(t * 4.5))
            : hoverBoost * 0.18;
      const targetLevel = clamp(Math.max(rawLevel || 0, speechWave), 0, 1);
      smoothLevel = damp(smoothLevel, targetLevel, 16, dt);

      const spinRate =
        (activeState === "thinking"
          ? 1.85
          : activeState === "warning"
            ? 1.15
            : activeState === "speaking"
              ? 0.68
              : 0.34) + hoverBoost * 0.28;
      spin += spinRate * dt;

      buffer.fill(0);

      const cx = (cols - 1) / 2;
      const cy = (rows - 1) / 2;
      const rad = cols * 0.38;

      const altWeight = clamp(Math.max(morphReticle, morphSearch, morphBars), 0, 1);
      const sphereWeight = clamp(1 - altWeight * 0.9, 0.1, 1);

      if (activeLook && activeLook !== "jarvis" && altWeight < 0.45) {
        drawAltLook(activeLook, cx, cy, rad, activeState, sphereWeight, openEye);
      } else {
        drawSphere(cx, cy, rad, activeState, sphereWeight, openEye);
      }
      drawReticle(cx, cy, rad, morphReticle, openEye);
      drawSearchRadar(cx, cy, rad, morphSearch);
      drawEqualizerBars(cx, cy, rad, morphBars);
      drawShockwave(cx, cy, rad);
      if (activeGlyph) {
        drawReadoutBadge(activeGlyph, glyphAge);
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, size, size);

      // Single fast ambient radial phosphor aura behind LED matrix (replaces expensive 500x shadowBlur calls!)
      const centerPx = size * 0.5;
      const glowRadius = size * (0.44 + smoothLevel * 0.1 + hoverBoost * 0.06);
      const aura = ctx.createRadialGradient(centerPx, centerPx, size * 0.05, centerPx, centerPx, glowRadius);
      aura.addColorStop(0, `${palette[3]}${hoverBoost > 0.3 ? "42" : "30"}`);
      aura.addColorStop(0.55, `${palette[2]}${hoverBoost > 0.3 ? "20" : "14"}`);
      aura.addColorStop(1, "transparent");
      ctx.fillStyle = aura;
      ctx.fillRect(0, 0, size, size);

      const offsetX = (size - cols * gridPx) / 2;
      const offsetY = (size - rows * gridPx) / 2;

      // Batch by level (only 5 fillStyle switches instead of 500 shadowBlur switches = locked 60fps)
      for (let lv = 1; lv <= 5; lv += 1) {
        ctx.fillStyle = palette[lv - 1];
        for (let row = 0; row < rows; row += 1) {
          const yPos = offsetY + row * gridPx;
          const rowBase = row * cols;
          for (let col = 0; col < cols; col += 1) {
            if (buffer[rowBase + col] !== lv) continue;
            ctx.fillRect(offsetX + col * gridPx, yPos, dotPx, dotPx);
          }
        }
      }

      ctx.restore();
      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);
    return () => {
      cancelAnimationFrame(rafId);
      if (interactive && typeof window !== "undefined") {
        window.removeEventListener("pointermove", onPointerMove);
        canvas.removeEventListener("pointerdown", onPointerDown);
      }
    };
  }, [size, interactive]);

  return (
    <canvas
      ref={canvasRef}
      width={size}
      height={size}
      style={{ width: size, height: size }}
      className={`block shrink-0 ${className}`}
      aria-hidden="true"
    />
  );
}
