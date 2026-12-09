import { useState } from "react";
import {
  Activity,
  Battery,
  Eye,
  EyeOff,
  HardDrive,
  Lock,
  Monitor,
  Play,
  Settings,
  ShieldCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import CameraFeed from "@/components/CameraFeed";
import LiveWaveformBars from "@/components/LiveWaveformBars";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";

const STATE_LABELS = {
  thinking: { title: "NEURAL ACTIVE", subtitle: "Executing command & reasoning" },
  speaking: { title: "VOCALIZING", subtitle: "Speaking live through audio out" },
  listening: { title: "EARS LOCKED ON", subtitle: "Capturing spoken command" },
  warning: { title: "ALERT GUARD", subtitle: "Biometric anomaly check" },
  standby: { title: "VORTEX ALIVE", subtitle: "24/7 Biometric & Control Core" },
};

export default function LiveTelemetryRail({
  security,
  telemetry,
  coreState = "standby",
  audioLevel = 0,
  alwaysOnMic = true,
  onOpenSecurity,
  onLockNow,
  onRunCommand,
}) {
  const [showLiveCam, setShowLiveCam] = useState(false);

  const scorePct = Math.min(100, Math.max(0, Math.round((security?.score || 0) * 100)));
  const thresholdPct = Math.round((security?.config?.unlock_threshold || 0.48) * 100);
  const absenceTotal = security?.config?.absence_lock_seconds || 8;
  const untilLock = security?.seconds_until_lock;
  const stateInfo = STATE_LABELS[coreState] || STATE_LABELS.standby;

  const ramPct = Math.min(100, Math.max(0, telemetry?.ram_percent ?? 0));
  const batteryPct = Math.min(100, Math.max(0, telemetry?.battery_percent ?? 0));

  return (
    <aside className="hidden h-full w-[320px] shrink-0 flex-col gap-3.5 overflow-y-auto border-l border-white/10 bg-slate-950/70 p-4 backdrop-blur-xl xl:flex">
      {/* Living AI Core Header */}
      <div className="relative overflow-hidden rounded-2xl border border-cyan-400/22 bg-[linear-gradient(155deg,rgba(14,26,56,0.88),rgba(6,11,24,0.95))] p-3.5 shadow-[0_14px_40px_rgba(6,182,212,0.10)]">
        <div className="flex items-center gap-3">
          <div className="shrink-0">
            <VortexCoreCanvas state={coreState} audioLevel={audioLevel} size={58} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-2">
              <div className="font-['Orbitron'] text-xs font-bold tracking-[0.18em] text-cyan-300">
                {stateInfo.title}
              </div>
              <LiveWaveformBars
                level={audioLevel}
                active={alwaysOnMic || coreState === "listening"}
                speaking={coreState === "speaking"}
                thinking={coreState === "thinking"}
                bars={7}
              />
            </div>
            <div className="mt-0.5 truncate text-xs text-slate-300">
              {stateInfo.subtitle}
            </div>
            <div className="mt-1.5 flex items-center gap-2 text-[10px] uppercase tracking-[0.14em] text-slate-400">
              <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
              <span>Continuous Sense Active</span>
            </div>
          </div>
        </div>
      </div>

      {/* 24/7 Biometric Face Guard */}
      <div className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.03] p-4 transition hover:border-cyan-400/20">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-slate-200">
            <ShieldCheck className="h-4 w-4 text-cyan-300" />
            <span>Face Guard</span>
          </div>
          <button
            type="button"
            onClick={() => setShowLiveCam((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] transition ${
              showLiveCam
                ? "border-cyan-400/40 bg-cyan-400/15 text-cyan-100"
                : "border-white/10 bg-slate-950/70 text-slate-300 hover:border-cyan-400/35 hover:text-cyan-200"
            }`}
          >
            {showLiveCam ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
            {showLiveCam ? "Hide Cam" : "Live Cam"}
          </button>
        </div>

        {showLiveCam ? (
          <div className="relative aspect-[4/3] overflow-hidden rounded-xl border border-cyan-400/25 bg-slate-950">
            <CameraFeed
              active={showLiveCam}
              overlay
              fps={14}
              alt="Live 24/7 face guard"
              emptyTitle="Starting live camera..."
            />
          </div>
        ) : null}

        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-xs">
            <span className="flex items-center gap-1.5 text-slate-300">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  security?.presence_status === "owner"
                    ? "bg-emerald-400 shadow-[0_0_8px_#34d399]"
                    : security?.presence_status === "unknown"
                      ? "animate-ping bg-rose-400"
                      : "animate-pulse bg-amber-300"
                }`}
              />
              {security?.presence_status === "owner"
                ? "Owner Verified"
                : security?.presence_status === "absent"
                  ? "Owner Away"
                  : security?.presence_status || "Scanning"}
            </span>
            <span className="font-mono text-cyan-200">
              {scorePct}% / {thresholdPct}%
            </span>
          </div>
          <div className="relative h-2 overflow-hidden rounded-full bg-slate-900">
            <div
              className={`h-full transition-all duration-300 ${
                scorePct >= thresholdPct
                  ? "bg-gradient-to-r from-cyan-400 to-emerald-400 shadow-[0_0_12px_rgba(52,211,153,0.4)]"
                  : "bg-gradient-to-r from-amber-400 to-rose-400"
              }`}
              style={{ width: `${scorePct}%` }}
            />
          </div>
        </div>

        {untilLock !== null && untilLock !== undefined && security?.has_enrolled_face ? (
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>Absence Auto-Lock</span>
            <span className={untilLock < 3.5 ? "font-semibold text-amber-300" : "text-slate-300"}>
              {Math.ceil(untilLock)}s / {absenceTotal}s
            </span>
          </div>
        ) : null}

        <div className="flex items-center justify-between text-[11px] text-slate-400">
          <span>Enrolled Profile</span>
          <span className="text-slate-200">
            {security?.profile_source === "multi_pose_gallery"
              ? `${security.template_count} poses`
              : security?.profile_source === "legacy_faceprint"
                ? "Legacy (1)"
                : "None"}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-2 pt-1">
          <button
            type="button"
            onClick={onOpenSecurity}
            className="rounded-xl border border-cyan-400/30 bg-cyan-400/10 px-3 py-2 text-xs font-medium text-cyan-100 transition hover:bg-cyan-400/20 active:scale-[0.98]"
          >
            Calibrate
          </button>
          <button
            type="button"
            onClick={onLockNow}
            className="inline-flex items-center justify-center gap-1 rounded-xl border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 active:scale-[0.98]"
          >
            <Lock className="h-3.5 w-3.5" />
            Lock Now
          </button>
        </div>
      </div>

      {/* Live Laptop Telemetry */}
      <div className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.03] p-4">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-slate-200">
          <Activity className="h-4 w-4 text-violet-300" />
          <span>System Vitals</span>
        </div>

        <div className="grid grid-cols-2 gap-2 text-xs">
          <div className="rounded-xl border border-white/8 bg-slate-950/60 p-2.5">
            <div className="flex items-center justify-between text-slate-400">
              <span className="inline-flex items-center gap-1">
                <Battery className="h-3.5 w-3.5 text-emerald-300" />
                Battery
              </span>
              <span className="text-[10px] text-emerald-300">
                {telemetry?.ac_plugged_in ? "AC" : "DC"}
              </span>
            </div>
            <div className="mt-1 font-semibold text-slate-100">
              {telemetry?.battery_percent !== null && telemetry?.battery_percent !== undefined
                ? `${telemetry.battery_percent}%`
                : "--"}
            </div>
            <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full bg-emerald-400 transition-all duration-500"
                style={{ width: `${batteryPct}%` }}
              />
            </div>
          </div>

          <div className="rounded-xl border border-white/8 bg-slate-950/60 p-2.5">
            <div className="flex items-center justify-between text-slate-400">
              <span className="inline-flex items-center gap-1">
                <Monitor className="h-3.5 w-3.5 text-cyan-300" />
                RAM
              </span>
              <span className="text-[10px] text-slate-400">
                {telemetry?.ram_total_gb ? `${telemetry.ram_total_gb}G` : ""}
              </span>
            </div>
            <div className="mt-1 font-semibold text-slate-100">
              {telemetry?.ram_percent !== undefined ? `${telemetry.ram_percent}%` : "--"}
            </div>
            <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full bg-gradient-to-r from-cyan-400 to-violet-400 transition-all duration-500"
                style={{ width: `${ramPct}%` }}
              />
            </div>
          </div>

          <div className="col-span-2 flex items-center justify-between rounded-xl border border-white/8 bg-slate-950/60 px-3 py-2">
            <span className="inline-flex items-center gap-1.5 text-slate-400">
              <HardDrive className="h-3.5 w-3.5 text-violet-300" />
              Disk Free ({telemetry?.disk_drive || "C:"})
            </span>
            <span className="font-semibold text-slate-100">
              {telemetry?.disk_free_gb ? `${telemetry.disk_free_gb} / ${telemetry.disk_total_gb} GB` : "--"}
            </span>
          </div>
        </div>
      </div>

      {/* Instant Device Controls */}
      <div className="space-y-2.5 rounded-2xl border border-white/10 bg-white/[0.03] p-4">
        <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-200">
          Quick Device Control
        </div>
        <div className="grid grid-cols-3 gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => onRunCommand("decrease volume")}
            className="rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 transition hover:border-cyan-400/35 active:scale-95"
          >
            Vol -
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("mute volume")}
            className="inline-flex items-center justify-center rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 transition hover:border-cyan-400/35 active:scale-95"
            title="Mute / Unmute"
          >
            <VolumeX className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("increase volume")}
            className="inline-flex items-center justify-center gap-1 rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 transition hover:border-cyan-400/35 active:scale-95"
          >
            <Volume2 className="h-3.5 w-3.5" />+
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("play music")}
            className="inline-flex items-center justify-center gap-1 rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 transition hover:border-cyan-400/35 active:scale-95"
          >
            <Play className="h-3 w-3" />
            Media
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("what is on my screen?")}
            className="rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 transition hover:border-cyan-400/35 active:scale-95"
          >
            Screen
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("open settings")}
            className="inline-flex items-center justify-center rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 transition hover:border-cyan-400/35 active:scale-95"
            title="Windows Settings"
          >
            <Settings className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </aside>
  );
}
