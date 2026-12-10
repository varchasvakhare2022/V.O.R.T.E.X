export default function LedMeter({
  value = 0,
  segments = 14,
  tone = "accent",
  thresholdPct = null,
  className = "",
}) {
  const pct = Math.min(100, Math.max(0, Number(value) || 0));
  const litCount = Math.round((pct / 100) * segments);
  const thresholdIndex =
    typeof thresholdPct === "number"
      ? Math.max(0, Math.min(segments - 1, Math.round((thresholdPct / 100) * segments) - 1))
      : null;

  const activeClass =
    tone === "danger"
      ? "bg-[#ffb4a8] shadow-[0_0_6px_rgba(255,180,168,0.65)]"
      : tone === "warn"
        ? "bg-[#ffd480] shadow-[0_0_6px_rgba(255,212,128,0.65)]"
        : "bg-[#78ffe2] shadow-[0_0_6px_rgba(120,255,226,0.6)]";

  return (
    <div className={`relative flex items-center gap-[2px] ${className}`} aria-hidden="true">
      {Array.from({ length: segments }, (_, idx) => {
        const isLit = idx < litCount;
        const isMarker = thresholdIndex !== null && idx === thresholdIndex;
        return (
          <span
            key={idx}
            className={`h-[6px] flex-1 transition-colors duration-150 ${
              isLit ? activeClass : "bg-[#14302f]"
            } ${isMarker ? "ring-1 ring-[#e8fffa]/85" : ""}`}
          />
        );
      })}
    </div>
  );
}
