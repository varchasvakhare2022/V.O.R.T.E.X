import { useEffect, useState } from "react";
import { Maximize2, Mic, MicOff, VolumeX } from "lucide-react";
import LiveWaveformBars from "@/components/LiveWaveformBars";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";

export default function FloatingOrbOverlay() {
  const [orbState, setOrbState] = useState({
    locked: false,
    coreState: "standby",
    audioLevel: 0,
    isSpeaking: false,
    alwaysOnMic: true,
    sentinelLabel: "Always listening",
    toast: null,
  });

  useEffect(() => {
    const prevHtmlBg = document.documentElement.style.background;
    const prevBodyBg = document.body.style.background;
    document.documentElement.style.background = "transparent";
    document.body.style.background = "transparent";

    const unsubscribe = window.vortexDesktop?.onOrbState?.((payload) => {
      if (payload && typeof payload === "object") {
        setOrbState((prev) => ({ ...prev, ...payload }));
      }
    });

    return () => {
      unsubscribe?.();
      document.documentElement.style.background = prevHtmlBg;
      document.body.style.background = prevBodyBg;
    };
  }, []);

  const coreState = orbState.coreState || "standby";
  const statusSubtitle = orbState.toast?.message || orbState.sentinelLabel || "Always listening";

  return (
    <div className="flex h-screen w-screen items-center justify-center overflow-hidden bg-transparent p-1.5 select-none">
      <div
        style={{ WebkitAppRegion: "drag" }}
        className="flex h-full w-full items-center gap-2.5 rounded-3xl border border-cyan-400/35 bg-[linear-gradient(135deg,rgba(7,12,28,0.92),rgba(13,24,52,0.88))] px-3 py-2 text-slate-100 shadow-[0_14px_38px_rgba(6,182,212,0.28)] backdrop-blur-xl"
      >
        <div className="relative flex shrink-0 items-center justify-center">
          <VortexCoreCanvas
            state={coreState}
            audioLevel={orbState.audioLevel || 0}
            size={48}
          />
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="font-['Orbitron'] text-[11px] font-bold tracking-[0.2em] text-cyan-300">
              VORTEX
            </span>
            <LiveWaveformBars
              level={orbState.audioLevel || 0}
              active={Boolean(orbState.alwaysOnMic)}
              speaking={Boolean(orbState.isSpeaking)}
              thinking={coreState === "thinking"}
              bars={5}
            />
          </div>
          <p className="mt-0.5 truncate text-[11px] text-slate-300" title={statusSubtitle}>
            {statusSubtitle}
          </p>
        </div>

        <div style={{ WebkitAppRegion: "no-drag" }} className="flex shrink-0 items-center gap-1">
          {orbState.isSpeaking ? (
            <button
              type="button"
              onClick={() => window.vortexDesktop?.sendOrbCommand?.("stop_speaking")}
              title="Stop speaking"
              className="rounded-xl border border-amber-400/40 bg-amber-500/20 p-1.5 text-amber-200 transition hover:bg-amber-500/35"
            >
              <VolumeX className="h-3.5 w-3.5" />
            </button>
          ) : null}

          <button
            type="button"
            onClick={() => window.vortexDesktop?.sendOrbCommand?.("toggle_mic")}
            title={orbState.alwaysOnMic ? "Pause always-on mic" : "Resume always-on mic"}
            className={`rounded-xl border p-1.5 transition ${
              orbState.alwaysOnMic
                ? "border-emerald-400/35 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/30"
                : "border-white/15 bg-white/5 text-slate-400 hover:text-white"
            }`}
          >
            {orbState.alwaysOnMic ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5" />}
          </button>

          <button
            type="button"
            onClick={() => window.vortexDesktop?.focusMainWindow?.()}
            title="Open VORTEX"
            className="rounded-xl border border-cyan-400/35 bg-cyan-500/15 p-1.5 text-cyan-200 transition hover:bg-cyan-500/30"
          >
            <Maximize2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
