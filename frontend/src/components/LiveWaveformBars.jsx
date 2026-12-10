export default function LiveWaveformBars({
  level = 0,
  active = false,
  speaking = false,
  thinking = false,
  bars = 9,
  className = "",
}) {
  const effectiveLevel = Math.min(1, Math.max(0, level));

  return (
    <div
      className={`inline-flex h-4 items-end gap-[2.5px] ${className}`}
      aria-hidden="true"
    >
      {Array.from({ length: bars }, (_, idx) => {
        const centerDist = Math.abs(idx - (bars - 1) / 2) / Math.max(1, (bars - 1) / 2);
        const shape = 1 - centerDist * 0.55;
        let pct = 20;
        if (speaking) {
          pct = 32 + shape * 66;
        } else if (thinking) {
          pct = 26 + ((idx % 3) + 1) * 20;
        } else if (active) {
          pct = Math.min(100, Math.max(18, Math.round(18 + effectiveLevel * 92 * shape)));
        }
        const barColor = speaking
          ? "bg-[#78ffe2] shadow-[0_0_6px_rgba(120,255,226,0.7)]"
          : thinking
            ? "bg-[#a8ffed]"
            : active && effectiveLevel > 0.06
              ? "bg-[#78ffe2]"
              : active
                ? "bg-[#2f7c74]"
                : "bg-[#1d4a48]";

        return (
          <span
            key={idx}
            className={`w-[3px] transition-all duration-75 ${barColor} ${
              speaking || thinking ? "animate-pulse" : ""
            }`}
            style={{
              height: `${pct}%`,
              animationDelay: speaking || thinking ? `${idx * 65}ms` : undefined,
            }}
          />
        );
      })}
    </div>
  );
}
