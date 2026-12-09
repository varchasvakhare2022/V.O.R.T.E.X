import { useEffect, useState } from "react";
import {
  Activity,
  Battery,
  Camera,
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
import VortexSpiralLogo from "@/components/VortexSpiralLogo";
import { getCameraFrameUrl, getCameraStreamUrl } from "@/services/securityService";

export default function LiveTelemetryRail({
  security,
  telemetry,
  isThinking,
  onOpenSecurity,
  onLockNow,
  onRunCommand,
}) {
  const [showLiveCam, setShowLiveCam] = useState(false);
  const [useSnapshotFallback, setUseSnapshotFallback] = useState(false);
  const [snapshotUrl, setSnapshotUrl] = useState(() => getCameraFrameUrl(true));

  useEffect(() => {
    if (!showLiveCam || !useSnapshotFallback) return undefined;
    const timer = setInterval(() => {
      setSnapshotUrl(getCameraFrameUrl(true));
    }, 350);
    return () => clearInterval(timer);
  }, [showLiveCam, useSnapshotFallback]);

  const scorePct = Math.min(100, Math.max(0, Math.round((security?.score || 0) * 100)));
  const thresholdPct = Math.round((security?.config?.unlock_threshold || 0.48) * 100);
  const absenceTotal = security?.config?.absence_lock_seconds || 8;
  const untilLock = security?.seconds_until_lock;

  return (
    <aside className="hidden h-full w-[312px] shrink-0 flex-col gap-3.5 overflow-y-auto border-l border-white/10 bg-slate-950/65 p-4 backdrop-blur-xl xl:flex">
      {/* Core State Header */}
      <div className="flex items-center justify-between rounded-2xl border border-cyan-400/18 bg-[linear-gradient(160deg,rgba(14,23,48,0.8),rgba(8,13,28,0.9))] p-3.5">
        <div className="flex items-center gap-3">
          <VortexSpiralLogo size={42} animated={isThinking} glow={isThinking} />
          <div>
            <div className="font-['Orbitron'] text-xs font-bold tracking-[0.18em] text-cyan-300">
              {isThinking ? "ACTIVE CORE" : "VORTEX READY"}
            </div>
            <div className="mt-0.5 text-xs text-slate-400">
              {isThinking ? "Executing pipeline..." : "24/7 Biometric & Tool Hub"}
            </div>
          </div>
        </div>
      </div>

      {/* 24/7 Biometric Face Guard */}
      <div className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.03] p-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-slate-200">
            <ShieldCheck className="h-4 w-4 text-cyan-300" />
            <span>Face Guard</span>
          </div>
          <button
            type="button"
            onClick={() => setShowLiveCam((v) => !v)}
            className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-slate-950/70 px-2 py-1 text-[11px] text-slate-300 hover:border-cyan-400/35 hover:text-cyan-200"
          >
            {showLiveCam ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
            {showLiveCam ? "Hide Cam" : "Live Cam"}
          </button>
        </div>

        {showLiveCam ? (
          <div className="relative aspect-[4/3] overflow-hidden rounded-xl border border-cyan-400/20 bg-slate-950">
            {security?.camera_available ? (
              <img
                src={useSnapshotFallback ? snapshotUrl : getCameraStreamUrl(true)}
                alt="Live 24/7 face guard"
                onError={() => setUseSnapshotFallback(true)}
                className="h-full w-full object-cover"
              />
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-slate-500">
                <Camera className="mr-1.5 h-4 w-4" />
                Camera initializing...
              </div>
            )}
          </div>
        ) : null}

        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-400">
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
              className="h-full bg-gradient-to-r from-cyan-400 to-emerald-400 transition-all duration-300"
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
            className="rounded-xl border border-cyan-400/30 bg-cyan-400/10 px-3 py-2 text-xs font-medium text-cyan-100 transition hover:bg-cyan-400/20"
          >
            Calibrate
          </button>
          <button
            type="button"
            onClick={onLockNow}
            className="inline-flex items-center justify-center gap-1 rounded-xl border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20"
          >
            <Lock className="h-3 w-3" />
            Lock Now
          </button>
        </div>
      </div>

      {/* Live Laptop Telemetry */}
      <div className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.03] p-4">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-slate-200">
          <Activity className="h-4 w-4 text-violet-300" />
          <span>System Telemetry</span>
        </div>

        <div className="grid grid-cols-2 gap-2 text-xs">
          <div className="rounded-xl border border-white/8 bg-slate-950/60 p-2.5">
            <div className="flex items-center gap-1 text-slate-400">
              <Battery className="h-3.5 w-3.5 text-emerald-300" />
              Battery
            </div>
            <div className="mt-1 font-semibold text-slate-100">
              {telemetry?.battery_percent !== null && telemetry?.battery_percent !== undefined
                ? `${telemetry.battery_percent}%`
                : "--"}
              <span className="ml-1 text-[10px] font-normal text-slate-400">
                {telemetry?.ac_plugged_in ? "AC" : ""}
              </span>
            </div>
          </div>

          <div className="rounded-xl border border-white/8 bg-slate-950/60 p-2.5">
            <div className="flex items-center gap-1 text-slate-400">
              <Monitor className="h-3.5 w-3.5 text-cyan-300" />
              RAM
            </div>
            <div className="mt-1 font-semibold text-slate-100">
              {telemetry?.ram_percent !== undefined ? `${telemetry.ram_percent}%` : "--"}
              <span className="ml-1 text-[10px] font-normal text-slate-400">
                {telemetry?.ram_total_gb ? `${telemetry.ram_total_gb}G` : ""}
              </span>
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
            className="rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 hover:border-cyan-400/35"
          >
            Vol -
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("mute volume")}
            className="inline-flex items-center justify-center rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 hover:border-cyan-400/35"
            title="Mute / Unmute"
          >
            <VolumeX className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("increase volume")}
            className="inline-flex items-center justify-center gap-1 rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 hover:border-cyan-400/35"
          >
            <Volume2 className="h-3.5 w-3.5" />+
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("play music")}
            className="inline-flex items-center justify-center gap-1 rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 hover:border-cyan-400/35"
          >
            <Play className="h-3 w-3" />
            Media
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("what is on my screen?")}
            className="rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 hover:border-cyan-400/35"
          >
            Screen
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("open windows settings")}
            className="inline-flex items-center justify-center rounded-lg border border-white/10 bg-slate-950/60 px-2 py-2 text-slate-200 hover:border-cyan-400/35"
            title="Windows Settings"
          >
            <Settings className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </aside>
  );
}
