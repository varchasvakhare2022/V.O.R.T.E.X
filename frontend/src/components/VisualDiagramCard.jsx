import { useEffect, useMemo, useRef, useState } from "react";
import { Check, FlaskConical, GitFork, HelpCircle, Layers, Table2, X } from "lucide-react";

const TONES = {
  accent: "#78ffe2",
  teal: "#78ffe2",
  amber: "#ffd480",
  coral: "#ffb4a8",
  lilac: "#b9a4ff",
  sky: "#7cc8ff",
  lime: "#b6f36b",
  red: "#ff8a7a",
  white: "#e8fffa",
};

function Interactive3DCanvas({ parts = [], compact = false }) {
  const canvasRef = useRef(null);
  const rotOffsetRef = useRef({ rx: -0.35, ry: 0.4, drag: null });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");
    if (!ctx) return undefined;

    let rafId = 0;
    const w = compact ? 280 : 380;
    const h = compact ? 150 : 196;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = w * dpr;
    canvas.height = h * dpr;

    const project = (pt, rx, ry) => {
      const cy = Math.cos(ry);
      const sy = Math.sin(ry);
      const cx = Math.cos(rx);
      const sx = Math.sin(rx);
      const x1 = pt[0] * cy + pt[2] * sy;
      const z1 = -pt[0] * sy + pt[2] * cy;
      const y2 = pt[1] * cx - z1 * sx;
      const z2 = pt[1] * sx + z1 * cx;
      const scale = (compact ? 42 : 56) * (3.6 / Math.max(1.5, 4.2 - z2));
      return [w * 0.5 + x1 * scale, h * 0.5 - y2 * scale, z2];
    };

    const samplePartPoints = (part, t) => {
      const shape = part.shape || "box";
      const size = Array.isArray(part.size) ? part.size : [1, 1, 1];
      let at = Array.isArray(part.at) ? [...part.at] : [0, 0, 0];
      const mo = part.motion;
      let spinY = 0;
      if (mo) {
        const secs = Math.max(0.5, Number(mo.secs) || 4);
        const ph = (t / secs) * Math.PI * 2;
        if (mo.do === "spin") spinY = ph;
        else if (mo.do === "orbit") {
          const around = Array.isArray(mo.around) ? mo.around : [0, 0, 0];
          const dx = at[0] - around[0];
          const dz = at[2] - around[2];
          at[0] = around[0] + dx * Math.cos(ph) - dz * Math.sin(ph);
          at[2] = around[2] + dx * Math.sin(ph) + dz * Math.cos(ph);
        } else if (mo.do === "pulse") {
          const mul = 1 + 0.14 * Math.sin(ph);
          size[0] *= mul;
          size[1] *= mul;
          size[2] *= mul;
        }
      }

      const pts = [];
      const cs = Math.cos(spinY);
      const ss = Math.sin(spinY);
      const emit = (lx, ly, lz) => {
        const rx = lx * size[0] * 0.5;
        const ry = ly * size[1] * 0.5;
        const rz = lz * size[2] * 0.5;
        pts.push([at[0] + rx * cs + rz * ss, at[1] + ry, at[2] - rx * ss + rz * cs]);
      };

      if (shape === "sphere") {
        const n = 96;
        for (let i = 0; i < n; i += 1) {
          const y = 1 - (2 * (i + 0.5)) / n;
          const r = Math.sqrt(Math.max(0, 1 - y * y));
          const a = i * 2.39996;
          emit(Math.cos(a) * r, y, Math.sin(a) * r);
        }
      } else if (shape === "torus") {
        for (let u = 0; u < 20; u += 1) {
          const a = (u / 20) * Math.PI * 2;
          for (let v = 0; v < 8; v += 1) {
            const b = (v / 8) * Math.PI * 2;
            const r = 0.72 + 0.25 * Math.cos(b);
            emit(r * Math.cos(a), 0.25 * Math.sin(b), r * Math.sin(a));
          }
        }
      } else if (shape === "cone" || shape === "cylinder") {
        for (let r = 0; r < 6; r += 1) {
          const y = -1 + (r / 5) * 2;
          const rad = shape === "cone" ? (1 - r / 5) * 0.9 : 0.9;
          for (let k = 0; k < 14; k += 1) {
            const a = (k / 14) * Math.PI * 2;
            emit(Math.cos(a) * rad, y, Math.sin(a) * rad);
          }
        }
      } else {
        for (const x of [-1, -0.33, 0.33, 1]) {
          for (const y of [-1, -0.33, 0.33, 1]) {
            for (const z of [-1, 1]) emit(x, y, z);
          }
        }
        for (const z of [-0.33, 0.33]) {
          for (const x of [-1, 1]) {
            for (const y of [-1, 1]) emit(x, y, z);
          }
        }
      }
      return pts;
    };

    const render = (now) => {
      const t = now / 1000;
      const { rx, ry, drag } = rotOffsetRef.current;
      const autoRy = drag ? ry : ry + 0.008;
      rotOffsetRef.current.ry = autoRy;

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, w, h);

      const dotAll = [];
      for (const part of parts) {
        const color = TONES[part.tone] || TONES.accent;
        for (const p of samplePartPoints(part, t)) {
          const [sx, sy, sz] = project(p, rx, autoRy);
          dotAll.push({ sx, sy, sz, color });
        }
      }
      dotAll.sort((a, b) => a.sz - b.sz);

      for (const d of dotAll) {
        const alpha = Math.max(0.22, Math.min(1, 0.55 + d.sz * 0.25));
        ctx.fillStyle = d.color;
        ctx.globalAlpha = alpha;
        ctx.fillRect(Math.round(d.sx / 2) * 2, Math.round(d.sy / 2) * 2, 2.4, 2.4);
      }

      ctx.globalAlpha = 0.85;
      ctx.fillStyle = "#8ab8b0";
      ctx.font = '600 10px "Martian Mono", monospace';
      for (const part of parts) {
        if (!part.label || !Array.isArray(part.at)) continue;
        const [lx, ly] = project(part.at, rx, autoRy);
        ctx.fillText(part.label, lx + 6, ly - 4);
      }
      ctx.restore();
      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(rafId);
  }, [parts, compact]);

  return (
    <div className="relative flex flex-col items-center">
      <canvas
        ref={canvasRef}
        onPointerDown={(e) => {
          rotOffsetRef.current.drag = { x: e.clientX, y: e.clientY, rx: rotOffsetRef.current.rx, ry: rotOffsetRef.current.ry };
        }}
        onPointerMove={(e) => {
          const d = rotOffsetRef.current.drag;
          if (!d) return;
          rotOffsetRef.current.ry = d.ry + (e.clientX - d.x) * 0.01;
          rotOffsetRef.current.rx = d.rx + (e.clientY - d.y) * 0.01;
        }}
        onPointerUp={() => {
          rotOffsetRef.current.drag = null;
        }}
        onPointerLeave={() => {
          rotOffsetRef.current.drag = null;
        }}
        style={{ width: compact ? 280 : 380, height: compact ? 150 : 196 }}
        className="cursor-grab border border-dashed border-[#1d4a48] bg-[#040e10] active:cursor-grabbing"
      />
      <span className="mt-1 text-[9.5px] uppercase tracking-[0.08em] text-[#8ab8b0]">
        Drag 3D LED model to orbit
      </span>
    </div>
  );
}

function InteractiveQuiz({ questions = [] }) {
  const [selected, setSelected] = useState({});
  return (
    <div className="space-y-3">
      {questions.map((q, qi) => {
        const picked = selected[qi];
        const isCorrect = picked && picked === q.answer;
        return (
          <div key={qi} className="border border-dashed border-[#1d4a48] bg-[#051214]/90 p-2.5">
            <div className="mb-2 text-xs font-semibold text-[#e8fffa]">
              {qi + 1}. {q.text}
            </div>
            <div className="grid gap-1.5 sm:grid-cols-2">
              {(q.options || []).map((opt) => {
                const chosen = picked === opt;
                const rightOpt = Boolean(picked && opt === q.answer);
                return (
                  <button
                    key={opt}
                    type="button"
                    onClick={() => setSelected((prev) => ({ ...prev, [qi]: opt }))}
                    className={`px px-sm px-btn flex items-center justify-between gap-2 px-2.5 py-1.5 text-left text-[11px] ${
                      chosen
                        ? isCorrect
                          ? "px-btn-primary"
                          : "px-btn-danger-hot"
                        : rightOpt
                          ? "px-btn-active"
                          : "text-[#b4d8d1]"
                    }`}
                  >
                    <span>{opt}</span>
                    {chosen ? (isCorrect ? <Check className="h-3 w-3" /> : <X className="h-3 w-3" />) : null}
                  </button>
                );
              })}
            </div>
            {picked && q.explain ? (
              <p className="mt-2 text-[11px] text-[#78ffe2]">{q.explain}</p>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

export default function VisualDiagramCard({ diagram, compact = false }) {
  const kind = diagram?.kind || "table";
  const bars = useMemo(() => (Array.isArray(diagram?.bars) ? diagram.bars : []), [diagram?.bars]);
  const maxBar = useMemo(() => Math.max(1, ...bars.map((b) => Number(b.value) || 0)), [bars]);

  if (!diagram) return null;

  return (
    <div
      style={{ "--bc": "#2f7c74", "--fill": "rgba(5, 18, 20, 0.96)" }}
      className="px mt-3 overflow-hidden p-[2px] text-[#e8fffa]"
    >
      <div className="bg-[rgba(5,18,20,0.96)]">
        <div className="flex items-center justify-between gap-2 border-b border-dashed border-[#12302e] bg-[#78ffe2]/[0.05] px-3 py-1.5 text-[10px] font-bold uppercase tracking-[0.1em] text-[#78ffe2]">
          <span className="inline-flex items-center gap-1.5 truncate">
            {kind === "molecule" ? (
              <FlaskConical className="h-3 w-3 shrink-0" />
            ) : kind === "flow" ? (
              <GitFork className="h-3 w-3 shrink-0" />
            ) : kind === "quiz" ? (
              <HelpCircle className="h-3 w-3 shrink-0" />
            ) : kind === "table" ? (
              <Table2 className="h-3 w-3 shrink-0" />
            ) : (
              <Layers className="h-3 w-3 shrink-0" />
            )}
            <span className="truncate">{diagram.title || kind}</span>
          </span>
          <span className="text-[#8ab8b0]">{kind}</span>
        </div>

        <div className="p-3">
          {kind === "model" ? <Interactive3DCanvas parts={diagram.parts || []} compact={compact} /> : null}

          {kind === "bars" ? (
            <div className="space-y-2">
              {bars.map((b, i) => {
                const pct = Math.min(100, Math.max(4, Math.round(((Number(b.value) || 0) / maxBar) * 100)));
                const color = TONES[b.tone] || TONES.accent;
                return (
                  <div key={i} className="space-y-1 text-[11px]">
                    <div className="flex justify-between text-[#dcfff6]">
                      <span>{b.label}</span>
                      <span className="tabular-nums text-[#78ffe2]">
                        {b.value}
                        {diagram.unit || ""}
                      </span>
                    </div>
                    <div className="h-2.5 w-full bg-[#0a2324] p-[1px]">
                      <div
                        style={{ width: `${pct}%`, background: color }}
                        className="h-full transition-all duration-500 ease-out"
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          ) : null}

          {kind === "timeline" ? (
            <div className="space-y-2 border-l border-dashed border-[#2f7c74] pl-3">
              {(diagram.events || []).map((ev, i) => (
                <div key={i} className="relative text-xs">
                  <span className="absolute -left-[16px] top-1.5 h-1.5 w-1.5 bg-[#78ffe2]" />
                  <div className="text-[10px] font-bold uppercase tracking-[0.08em] text-[#78ffe2]">{ev.when}</div>
                  <div className="text-[#dcfff6]">{ev.text}</div>
                </div>
              ))}
            </div>
          ) : null}

          {kind === "flow" ? (
            <div className="flex flex-wrap items-center gap-2">
              {(diagram.nodes || []).map((n, i) => {
                const color = TONES[n.tone] || TONES.accent;
                const link = (diagram.links || []).find((l) => l.from === n.id);
                return (
                  <div key={n.id || i} className="flex items-center gap-2">
                    <div
                      style={{ borderColor: color }}
                      className="border bg-[#071f21] px-3 py-1.5 text-xs font-medium text-[#e8fffa]"
                    >
                      {n.text}
                    </div>
                    {link ? (
                      <span className="text-[10px] uppercase tracking-[0.06em] text-[#78ffe2]">
                        &rarr; {link.label || ""}
                      </span>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ) : null}

          {kind === "table" ? (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-[11px]">
                <thead>
                  <tr className="border-b border-[#1d4a48] text-[#78ffe2]">
                    {(diagram.columns || []).map((c, ci) => (
                      <th key={ci} className="px-2 py-1.5 font-bold uppercase tracking-[0.06em]">
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {(diagram.rows || []).map((row, ri) => (
                    <tr key={ri} className="border-b border-dashed border-[#12302e] last:border-b-0">
                      {(row || []).map((cell, ci) => (
                        <td key={ci} className="px-2 py-1.5 text-[#dcfff6]">
                          {cell}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {kind === "math" ? (
            <div className="space-y-2">
              {(diagram.steps || []).map((st, i) => (
                <div key={i} className="border-l-2 border-[#78ffe2] bg-[#071d1f] px-3 py-1.5 text-xs">
                  <div className="font-mono text-[#a8ffed]">{st.tex}</div>
                  {st.note ? <div className="mt-0.5 text-[10.5px] text-[#8ab8b0]">{st.note}</div> : null}
                </div>
              ))}
            </div>
          ) : null}

          {kind === "molecule" ? (
            <div className="flex items-center gap-4">
              <svg width="110" height="84" viewBox="0 0 110 84" className="shrink-0">
                {diagram.ring ? (
                  <>
                    <polygon points="55,10 84,26 84,58 55,74 26,58 26,26" fill="none" stroke="#78ffe2" strokeWidth="2" />
                    <circle cx="55" cy="42" r="15" fill="none" stroke="#2f7c74" strokeWidth="1.5" strokeDasharray="3 3" />
                  </>
                ) : (
                  <>
                    <line x1="25" y1="54" x2="55" y2="26" stroke="#78ffe2" strokeWidth="2" />
                    <line x1="85" y1="54" x2="55" y2="26" stroke="#78ffe2" strokeWidth="2" />
                    <circle cx="55" cy="26" r="10" fill="#071a1c" stroke="#ffb4a8" strokeWidth="2" />
                    <circle cx="25" cy="54" r="8" fill="#071a1c" stroke="#78ffe2" strokeWidth="2" />
                    <circle cx="85" cy="54" r="8" fill="#071a1c" stroke="#78ffe2" strokeWidth="2" />
                  </>
                )}
              </svg>
              <div className="text-xs">
                <div className="font-bold text-[#78ffe2]">{diagram.formula || "Structure"}</div>
                {diagram.note ? <p className="mt-1 text-[11px] text-[#b4d8d1]">{diagram.note}</p> : null}
              </div>
            </div>
          ) : null}

          {kind === "quiz" ? <InteractiveQuiz questions={diagram.questions || []} /> : null}
        </div>
      </div>
    </div>
  );
}
