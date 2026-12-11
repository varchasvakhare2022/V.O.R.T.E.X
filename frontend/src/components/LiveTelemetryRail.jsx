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
import LedMeter from "@/components/LedMeter";
import LiveWaveformBars from "@/components/LiveWaveformBars";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";

const STATE_LABELS = {
  thinking: { title: "NEURAL ACTIVE", subtitle: "Executing command pipeline" },
  speaking: { title: "VOCALIZING", subtitle: "Streaming voice reply live" },
  listening: { title: "EARS LOCKED ON", subtitle: "Capturing spoken command" },
  warning: { title: "ALERT GUARD", subtitle: "Biometric anomaly check" },
  standby: { title: "VORTEX ALIVE", subtitle: "24/7 Biometric & Control Core" },
};

export default function LiveTelemetryRail({
  security,
  telemetry,
  coreState = "standby",
  coreForm = "sphere",
  coreGlyph = null,
  companionLook = "jarvis",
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
    <aside className="hidden h-full w-[312px] shrink-0 flex-col gap-3.5 overflow-y-auto border-l border-dashed border-[#1d4a48] bg-[#051214]/95 p-3.5 xl:flex">
      {/* Living LED JARVIS Core Header */}
      <div className="px px-card-hot p-3.5">
        <div className="flex items-center gap-3">
          <div className="relative shrink-0">
            <VortexCoreCanvas look={companionLook} state={coreState} form={coreForm} glyph={coreGlyph} audioLevel={audioLevel} size={62} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-2">
              <div className="font-display text-sm font-black tracking-[0.06em] text-[#78ffe2]">
                {stateInfo.title}
              </div>
              <LiveWaveformBars
                level={audioLevel}
                active={alwaysOnMic || coreState === "listening"}
                speaking={coreState === "speaking"}
                thinking={coreState === "thinking"}
                bars={6}
              />
            </div>
            <div className="mt-0.5 truncate text-[11px] text-[#b4d8d1]">
              {stateInfo.subtitle}
            </div>
            <div className="mt-1.5 flex items-center gap-2 text-[10px] uppercase tracking-[0.08em] text-[#8ab8b0]">
              <span className={`px-led ${coreState === "warning" ? "warn" : "on"}`} />
              <span>Continuous Sense On</span>
            </div>
          </div>
        </div>
      </div>

      {/* 24/7 Biometric Face Guard */}
      <div className="px px-card space-y-3 p-3.5">
        <div className="flex items-center justify-between border-b border-dashed border-[#12302e] pb-2">
          <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
            <ShieldCheck className="h-3.5 w-3.5 text-[#78ffe2]" />
            <span>Face Guard</span>
          </div>
          <button
            type="button"
            onClick={() => setShowLiveCam((v) => !v)}
            className={`px px-btn inline-flex items-center gap-1 px-2 py-1 text-[10px] ${
              showLiveCam ? "px-btn-active" : "text-[#b4d8d1]"
            }`}
          >
            {showLiveCam ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
            {showLiveCam ? "Hide" : "Live Cam"}
          </button>
        </div>

        {showLiveCam ? (
          <div
            style={{ "--bc": "#4fbfa9", "--fill": "#030c0d" }}
            className="px relative aspect-[4/3] overflow-hidden p-[2px]"
          >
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
          <div className="flex items-center justify-between text-[11.5px]">
            <span className="flex items-center gap-2 text-[#b4d8d1]">
              <span
                className={`px-led ${
                  security?.presence_status === "owner"
                    ? "on"
                    : security?.presence_status === "unknown"
                      ? "danger"
                      : "warn"
                }`}
              />
              {security?.presence_status === "owner"
                ? "Owner Verified"
                : security?.presence_status === "absent"
                  ? "Owner Away"
                  : security?.presence_status || "Scanning"}
            </span>
            <span className="text-[#78ffe2] tabular-nums">
              {scorePct}% / {thresholdPct}%
            </span>
          </div>
          <LedMeter
            value={scorePct}
            segments={16}
            thresholdPct={thresholdPct}
            tone={scorePct >= thresholdPct ? "accent" : "danger"}
          />
        </div>

        {untilLock !== null && untilLock !== undefined && security?.has_enrolled_face ? (
          <div className="flex items-center justify-between text-[11px] text-[#8ab8b0]">
            <span>Absence Auto-Lock</span>
            <span className={untilLock < 3.5 ? "font-bold text-[#ffb4a8]" : "text-[#e8fffa]"}>
              {Math.ceil(untilLock)}s / {absenceTotal}s
            </span>
          </div>
        ) : null}

        <div className="flex items-center justify-between text-[11px] text-[#8ab8b0]">
          <span>Enrolled Profile</span>
          <span className="text-[#e8fffa]">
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
            className="px px-btn px-3 py-2 text-[11px] text-[#78ffe2]"
          >
            Calibrate
          </button>
          <button
            type="button"
            onClick={onLockNow}
            className="px px-btn px-btn-danger inline-flex items-center justify-center gap-1 px-3 py-2 text-[11px]"
          >
            <Lock className="h-3 w-3" />
            Lock
          </button>
        </div>
      </div>

      {/* Live Laptop Telemetry */}
      <div className="px px-card space-y-2.5 p-3.5">
        <div className="flex items-center gap-2 border-b border-dashed border-[#12302e] pb-2 text-[11px] font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
          <Activity className="h-3.5 w-3.5 text-[#78ffe2]" />
          <span>System Vitals</span>
        </div>

        <div className="grid grid-cols-2 gap-2 text-xs">
          <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px p-2.5">
            <div className="flex items-center justify-between text-[11px] text-[#8ab8b0]">
              <span className="inline-flex items-center gap-1">
                <Battery className="h-3 w-3 text-[#78ffe2]" />
                Batt
              </span>
              <span className="text-[10px] text-[#78ffe2]">
                {telemetry?.ac_plugged_in ? "AC" : "DC"}
              </span>
            </div>
            <div className="mt-1 font-bold text-[#e8fffa] tabular-nums">
              {telemetry?.battery_percent !== null && telemetry?.battery_percent !== undefined
                ? `${telemetry.battery_percent}%`
                : "--"}
            </div>
            <LedMeter value={batteryPct} segments={8} className="mt-1.5" />
          </div>

          <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px p-2.5">
            <div className="flex items-center justify-between text-[11px] text-[#8ab8b0]">
              <span className="inline-flex items-center gap-1">
                <Monitor className="h-3 w-3 text-[#78ffe2]" />
                RAM
              </span>
              <span className="text-[10px] text-[#8ab8b0]">
                {telemetry?.ram_total_gb ? `${telemetry.ram_total_gb}G` : ""}
              </span>
            </div>
            <div className="mt-1 font-bold text-[#e8fffa] tabular-nums">
              {telemetry?.ram_percent !== undefined ? `${telemetry.ram_percent}%` : "--"}
            </div>
            <LedMeter
              value={ramPct}
              segments={8}
              tone={ramPct >= 88 ? "warn" : "accent"}
              className="mt-1.5"
            />
          </div>

          <div
            style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }}
            className="px col-span-2 flex items-center justify-between px-3 py-2 text-[11px]"
          >
            <span className="inline-flex items-center gap-1.5 text-[#8ab8b0]">
              <HardDrive className="h-3 w-3 text-[#78ffe2]" />
              Disk ({telemetry?.disk_drive || "C:"})
            </span>
            <span className="font-bold text-[#e8fffa] tabular-nums">
              {telemetry?.disk_free_gb ? `${telemetry.disk_free_gb} / ${telemetry.disk_total_gb} GB` : "--"}
            </span>
          </div>
        </div>
      </div>

      {/* Instant Device Controls */}
      <div className="px px-card space-y-2.5 p-3.5">
        <div className="border-b border-dashed border-[#12302e] pb-2 text-[11px] font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
          Quick Control
        </div>
        <div className="grid grid-cols-3 gap-1.5 text-[11px]">
          <button
            type="button"
            onClick={() => onRunCommand("decrease volume")}
            className="px px-btn px-2 py-2"
          >
            Vol -
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("mute volume")}
            className="px px-btn inline-flex items-center justify-center px-2 py-2"
            title="Mute / Unmute"
          >
            <VolumeX className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("increase volume")}
            className="px px-btn inline-flex items-center justify-center gap-1 px-2 py-2"
          >
            <Volume2 className="h-3.5 w-3.5" />+
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("play music")}
            className="px px-btn inline-flex items-center justify-center gap-1 px-2 py-2"
          >
            <Play className="h-3 w-3" />
            Media
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("what is on my screen?")}
            className="px px-btn px-2 py-2"
          >
            Screen
          </button>
          <button
            type="button"
            onClick={() => onRunCommand("open settings")}
            className="px px-btn inline-flex items-center justify-center px-2 py-2"
            title="Windows Settings"
          >
            <Settings className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </aside>
  );
}
