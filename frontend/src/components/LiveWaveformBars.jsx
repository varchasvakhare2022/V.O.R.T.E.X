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
      className={`inline-flex h-4 items-center gap-[2.5px] ${className}`}
      aria-hidden="true"
    >
      {Array.from({ length: bars }, (_, idx) => {
        const centerDist = Math.abs(idx - (bars - 1) / 2) / ((bars - 1) / 2);
        const shape = 1 - centerDist * 0.55;
        let pct = 20;
        if (speaking) {
          pct = 32 + shape * 62;
        } else if (thinking) {
          pct = 26 + ((idx % 3) + 1) * 18;
        } else if (active) {
          pct = Math.min(100, Math.max(18, Math.round(18 + effectiveLevel * 92 * shape)));
        }
        const barColor = speaking
          ? "bg-cyan-300"
          : thinking
            ? "bg-violet-300"
            : active && effectiveLevel > 0.08
              ? "bg-emerald-300"
              : active
                ? "bg-cyan-400/65"
                : "bg-slate-600/70";

        return (
          <span
            key={idx}
            className={`w-[2.5px] rounded-full transition-all duration-100 ${barColor} ${
              speaking || thinking ? "animate-pulse" : ""
            }`}
            style={{
              height: `${pct}%`,
              animationDelay: speaking || thinking ? `${idx * 70}ms` : undefined,
            }}
          />
        );
      })}
    </div>
  );
}
