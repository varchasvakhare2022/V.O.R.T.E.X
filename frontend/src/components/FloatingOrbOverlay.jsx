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
    <div className="flex h-screen w-screen items-center justify-center overflow-hidden bg-transparent p-1 select-none">
      <div
        style={{ WebkitAppRegion: "drag", "--bc": "#4fbfa9", "--fill": "rgba(5, 18, 20, 0.96)" }}
        className="px flex h-full w-full items-center gap-2.5 px-3 py-2 text-[#e8fffa] shadow-[0_8px_28px_rgba(0,0,0,0.55)]"
      >
        <div className="pointer-events-none absolute left-4 right-1/2 top-[1.5px] h-[1px] bg-white/45" />

        <div className="relative flex shrink-0 items-center justify-center">
          <VortexCoreCanvas
            state={coreState}
            audioLevel={orbState.audioLevel || 0}
            size={48}
          />
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span
              className={`px-led ${
                coreState === "warning"
                  ? "warn"
                  : coreState === "thinking" || coreState === "speaking"
                    ? "busy"
                    : "on"
              }`}
            />
            <span className="font-display text-[13px] font-black tracking-[0.14em] text-[#78ffe2]">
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
          <p className="mt-1 truncate text-[11px] text-[#8ab8b0]" title={statusSubtitle}>
            {statusSubtitle}
          </p>
        </div>

        <div style={{ WebkitAppRegion: "no-drag" }} className="flex shrink-0 items-center gap-1.5">
          {orbState.isSpeaking ? (
            <button
              type="button"
              onClick={() => window.vortexDesktop?.sendOrbCommand?.("stop_speaking")}
              title="Stop speaking"
              className="px px-btn px-btn-danger p-1.5"
            >
              <VolumeX className="h-3.5 w-3.5" />
            </button>
          ) : null}

          <button
            type="button"
            onClick={() => window.vortexDesktop?.sendOrbCommand?.("toggle_mic")}
            title={orbState.alwaysOnMic ? "Pause always-on mic" : "Resume always-on mic"}
            className={`px px-btn p-1.5 ${orbState.alwaysOnMic ? "px-btn-active" : "text-[#8ab8b0]"}`}
          >
            {orbState.alwaysOnMic ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5" />}
          </button>

          <button
            type="button"
            onClick={() => window.vortexDesktop?.focusMainWindow?.()}
            title="Open VORTEX"
            className="px px-btn px-btn-primary p-1.5"
          >
            <Maximize2 className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
