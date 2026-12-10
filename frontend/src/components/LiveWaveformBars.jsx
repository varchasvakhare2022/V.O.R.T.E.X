import { useEffect, useRef } from "react";

const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);

/**
 * 60fps fluid phosphor equalizer wave (modeled after Roamies notch.js wave flow).
 * Uses direct DOM transform: scaleY updates inside requestAnimationFrame so it flows
 * continuously without React re-renders or layout reflows.
 */
export default function LiveWaveformBars({
  level = 0,
  active = false,
  speaking = false,
  thinking = false,
  bars = 9,
  className = "",
}) {
  const barRefs = useRef([]);
  const stateRef = useRef({ level, active, speaking, thinking });
  stateRef.current = { level, active, speaking, thinking };

  useEffect(() => {
    const heights = new Float32Array(bars);
    heights.fill(0.2);
    let rafId = 0;
    let last = performance.now();

    const frame = (now) => {
      const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000));
      last = now;
      const t = now * 0.001;
      const { level: rawLevel, active: isActive, speaking: isSpeaking, thinking: isThinking } = stateRef.current;
      const effLevel = clamp(rawLevel || 0, 0, 1);
      const blendRate = 1 - Math.exp(-18 * dt);

      for (let i = 0; i < bars; i += 1) {
        const centerDist = Math.abs(i - (bars - 1) / 2) / Math.max(1, (bars - 1) / 2);
        const envelope = 1 - centerDist * 0.52;
        let target = 0.2;

        if (isSpeaking) {
          const wave =
            0.46 +
            0.34 * Math.abs(Math.sin(t * 8.4 - i * 0.72)) * Math.abs(Math.cos(t * 3.1 + i * 0.35)) +
            0.18 * Math.sin(t * 14.2 + i * 1.1);
          target = clamp(0.24 + wave * envelope, 0.22, 1);
        } else if (isThinking) {
          const chase = 0.5 + 0.5 * Math.sin(t * 6.8 - i * 0.68);
          target = clamp(0.24 + chase * 0.64 * (0.65 + envelope * 0.35), 0.22, 0.92);
        } else if (isActive) {
          const shimmer = 0.06 * Math.sin(t * 3.4 + i * 0.85);
          const voiceMod = 0.68 + 0.32 * Math.sin(t * 13.0 - i * 0.9);
          target = clamp(0.2 + effLevel * 0.78 * envelope * voiceMod + (effLevel < 0.04 ? shimmer : 0), 0.18, 1);
        }

        // Smooth neighbor coupling + exponential damping (exact Roamies wave feel)
        const left = i > 0 ? heights[i - 1] : heights[i];
        const right = i < bars - 1 ? heights[i + 1] : heights[i];
        const neighborTarget = target * 0.82 + (left + right) * 0.09;
        heights[i] += (neighborTarget - heights[i]) * blendRate;

        const el = barRefs.current[i];
        if (el) {
          el.style.transform = `scaleY(${heights[i].toFixed(3)})`;
        }
      }

      rafId = requestAnimationFrame(frame);
    };

    rafId = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(rafId);
  }, [bars]);

  const effectiveLevel = clamp(level, 0, 1);
  const barColor = speaking
    ? "bg-[#78ffe2] shadow-[0_0_6px_rgba(120,255,226,0.75)]"
    : thinking
      ? "bg-[#a8ffed] shadow-[0_0_5px_rgba(168,255,237,0.6)]"
      : active && effectiveLevel > 0.06
        ? "bg-[#78ffe2]"
        : active
          ? "bg-[#2f7c74]"
          : "bg-[#1d4a48]";

  return (
    <div
      className={`inline-flex h-4 items-end gap-[2.5px] ${className}`}
      aria-hidden="true"
    >
      {Array.from({ length: bars }, (_, idx) => (
        <span
          key={idx}
          ref={(el) => {
            barRefs.current[idx] = el;
          }}
          className={`h-full w-[3px] origin-bottom transition-colors duration-150 will-change-transform ${barColor}`}
          style={{ transform: "scaleY(0.22)" }}
        />
      ))}
    </div>
  );
}
