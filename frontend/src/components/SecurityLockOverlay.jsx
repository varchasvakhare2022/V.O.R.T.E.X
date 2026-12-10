import { useState } from "react";
import { AlertTriangle, Eye, KeyRound, Lock, ShieldAlert, ShieldCheck } from "lucide-react";
import CameraFeed from "@/components/CameraFeed";
import LedMeter from "@/components/LedMeter";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";
import {
  performInitialSetupBypass,
  unlockWithBackupPin,
} from "@/services/securityService";

function formatLockReason(reason) {
  switch (reason) {
    case "startup_lock":
      return "Startup biometric gate active";
    case "owner_absent":
      return "Locked after owner stepped away";
    case "unauthorized_face":
      return "Locked: unrecognized person detected";
    case "spoof_detected":
      return "Locked: photo or screen presentation detected";
    case "camera_obstructed":
      return "Locked: camera lens obstructed or too dark";
    case "camera_unavailable":
      return "Locked: webcam disconnected or unavailable";
    case "manual_lock":
    case "tray_lock":
      return "Manually locked";
    default:
      return "Biometric lock active";
  }
}

export default function SecurityLockOverlay({
  security,
  securityError,
  onSecurityUpdated,
  onOpenSetupAfterBypass,
}) {
  const [pin, setPin] = useState("");
  const [pinBusy, setPinBusy] = useState(false);
  const [pinMessage, setPinMessage] = useState("");

  const handlePinSubmit = async (event) => {
    event.preventDefault();
    if (!pin.trim() || pinBusy) return;
    setPinBusy(true);
    setPinMessage("");
    try {
      const result = await unlockWithBackupPin(pin.trim());
      setPin("");
      if (result?.security) {
        onSecurityUpdated(result.security);
        window.vortexDesktop?.syncLockState?.(Boolean(result.security.locked));
      }
    } catch (error) {
      setPinMessage(error.message || "Incorrect PIN.");
    } finally {
      setPinBusy(false);
    }
  };

  const handleFirstTimeSetup = async () => {
    setPinBusy(true);
    setPinMessage("");
    try {
      const result = await performInitialSetupBypass();
      if (result?.security) {
        onSecurityUpdated(result.security);
        window.vortexDesktop?.syncLockState?.(Boolean(result.security.locked));
        onOpenSetupAfterBypass?.();
      }
    } catch (error) {
      setPinMessage(error.message || "First-time setup is unavailable.");
    } finally {
      setPinBusy(false);
    }
  };

  const scorePct = Math.min(100, Math.max(0, Math.round((security?.score || 0) * 100)));
  const thresholdPct = Math.round((security?.config?.unlock_threshold || 0.45) * 100);
  const liveness = security?.liveness || {};
  const challengePct = Math.min(100, Math.max(0, Math.round((liveness.challenge_progress || 0) * 100)));
  const lockCoreState =
    security?.presence_status === "unknown" ||
    security?.presence_status === "obstructed" ||
    security?.presence_status === "spoof" ||
    liveness.spoof_suspected
      ? "warning"
      : security?.presence_status === "owner"
        ? "listening"
        : "locked";

  return (
    <div className="vortex-led-bg fixed inset-0 z-[2000] flex items-center justify-center p-6 text-[#e8fffa] select-none">
      <div className="px px-panel crt-on relative z-10 grid w-full max-w-5xl gap-6 p-7 shadow-[0_24px_80px_rgba(0,0,0,0.7)] lg:grid-cols-[1.15fr_0.85fr]">
        <span className="pointer-events-none absolute left-6 top-[1.5px] h-[1px] w-44 bg-white/45" />

        {/* Left: Live Webcam Feed & Biometric Scanner */}
        <section className="flex flex-col gap-4">
          <div className="flex items-center justify-between border-b border-dashed border-[#1d4a48] pb-3">
            <div className="flex items-center gap-3">
              <VortexCoreCanvas state={lockCoreState} size={54} />
              <div>
                <div className="font-display text-xl font-black tracking-[0.06em] text-[#78ffe2] drop-shadow-[0_0_10px_rgba(120,255,226,0.35)]">
                  VORTEX BIOMETRIC LOCK
                </div>
                <div className="text-[11px] uppercase tracking-[0.1em] text-[#8ab8b0]">
                  {security ? formatLockReason(security.lock_reason) : "Connecting to security guardian..."}
                </div>
              </div>
            </div>

            <span
              style={{ "--bc": "#ffb4a8", "--fill": "#281110" }}
              className="px inline-flex items-center gap-2 px-3 py-1.5 text-[11px] uppercase tracking-[0.1em] text-[#ffb4a8]"
            >
              <span className="px-led danger" />
              <Lock className="h-3 w-3" />
              Locked
            </span>
          </div>

          <div
            style={{ "--bc": "#4fbfa9", "--fill": "#030c0d" }}
            className="px relative aspect-[4/3] w-full overflow-hidden p-[2px]"
          >
            <CameraFeed
              active
              overlay
              fps={16}
              alt="Live camera verification stream"
              emptyTitle={
                security?.models_error ||
                securityError ||
                "Starting laptop webcam preview..."
              }
              emptySubtitle="Waiting for laptop webcam feed... Ensure no other app is locking the camera."
            />
            {/* Corner HUD aiming brackets */}
            <span className="pointer-events-none absolute left-3 top-3 h-4 w-4 border-l-2 border-t-2 border-[#78ffe2]/80" />
            <span className="pointer-events-none absolute right-3 top-3 h-4 w-4 border-r-2 border-t-2 border-[#78ffe2]/80" />
            <span className="pointer-events-none absolute bottom-14 left-3 h-4 w-4 border-b-2 border-l-2 border-[#78ffe2]/80" />
            <span className="pointer-events-none absolute bottom-14 right-3 h-4 w-4 border-b-2 border-r-2 border-[#78ffe2]/80" />

            <div className="vortex-scan-sweep pointer-events-none absolute inset-x-0 top-0 h-12 bg-gradient-to-b from-[#78ffe2]/0 via-[#78ffe2]/25 to-[#78ffe2]/0" />

            <div
              style={{ "--bc": "#2f7c74", "--fill": "rgba(5, 18, 20, 0.92)" }}
              className="px absolute bottom-3 left-3 right-3 flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 text-[11px]"
            >
              <span className="inline-flex items-center gap-2 text-[#78ffe2]">
                <Eye className="h-3.5 w-3.5" />
                {liveness.spoof_suspected || security?.presence_status === "spoof"
                  ? "Photo or screen detected — use your live face"
                  : liveness.challenge_active
                    ? liveness.challenge_prompt || "Complete liveness check..."
                    : security?.presence_status === "owner"
                      ? "Owner face matched — verifying..."
                      : security?.presence_status === "unknown"
                        ? "Unrecognized face in frame"
                        : security?.presence_status === "obstructed"
                          ? "Camera obstructed / too dark"
                          : "Scanning for your face..."}
              </span>
              <span className="text-[#8ab8b0]">
                Brightness {security?.brightness ?? "--"} · {security?.enhancement_used ?? "auto"}
              </span>
            </div>
          </div>

          {liveness.spoof_suspected || security?.presence_status === "spoof" ? (
            <div
              style={{ "--bc": "#ffb4a8", "--fill": "rgba(38, 15, 14, 0.94)" }}
              className="px p-3.5"
            >
              <div className="flex items-center justify-between text-[11px] uppercase tracking-[0.1em] text-[#ffb4a8]">
                <span className="inline-flex items-center gap-2 font-bold">
                  <ShieldAlert className="h-4 w-4" />
                  Anti-Photo Shield Triggered
                </span>
                <span>Risk {Math.round((liveness.spoof_risk || 0) * 100)}%</span>
              </div>
              <p className="mt-1.5 text-xs text-[#ffd6cf]">
                {liveness.spoof_reason ||
                  "Static image, phone display, or rigid card movement blocked. Look directly into the webcam."}
              </p>
            </div>
          ) : liveness.challenge_active ? (
            <div
              style={{ "--bc": "#78ffe2", "--fill": "#0a2a28" }}
              className="px space-y-2 p-3.5"
            >
              <div className="flex items-center justify-between text-[11px] uppercase tracking-[0.1em] text-[#78ffe2]">
                <span className="font-bold">
                  Live Check:{" "}
                  {liveness.challenge_action === "blink"
                    ? "Blink Once"
                    : liveness.challenge_action === "turn_side"
                      ? "3D Head Turn"
                      : "3D Head Nod"}
                </span>
                <span>{liveness.challenge_seconds_left ?? 0}s left</span>
              </div>
              <div className="text-xs font-bold text-[#e8fffa]">
                {liveness.challenge_prompt || "Follow prompt on screen"}
              </div>
              <LedMeter value={challengePct} segments={18} tone="accent" />
            </div>
          ) : null}

          <div className="px px-card space-y-2 p-3.5">
            <div className="flex items-center justify-between text-[11px] uppercase tracking-[0.08em] text-[#b4d8d1]">
              <span>Face Match Confidence</span>
              <span className="text-[#78ffe2] tabular-nums">
                {scorePct}% (Gate {thresholdPct}%)
              </span>
            </div>
            <LedMeter
              value={scorePct}
              segments={20}
              thresholdPct={thresholdPct}
              tone={scorePct >= thresholdPct ? "accent" : "danger"}
            />
            {security?.quality_warning ? (
              <p className="flex items-center gap-2 pt-1 text-xs text-[#ffd480]">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                {security.quality_warning}
              </p>
            ) : null}
          </div>
        </section>

        {/* Right: Status & Fallback PIN */}
        <section className="flex flex-col justify-between gap-5 border-t border-dashed border-[#1d4a48] pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
          <div className="space-y-4">
            <div className="px px-card-hot p-4">
              <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.12em] text-[#78ffe2]">
                <span className="px-led on" />
                <ShieldAlert className="h-3.5 w-3.5" />
                24/7 Laptop Guard
              </div>
              <p className="mt-2 text-xs leading-6 text-[#b4d8d1]">
                {security?.message ||
                  "Everything remains locked until your face is recognized. Low-light enhancement and multi-angle matching are active."}
              </p>
              <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] text-[#8ab8b0]">
                <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-3 py-2">
                  Profile:{" "}
                  <span className="text-[#e8fffa]">
                    {security?.profile_source === "multi_pose_gallery"
                      ? `Gallery (${security?.template_count ?? 0})`
                      : security?.profile_source === "legacy_faceprint"
                        ? "Legacy (1)"
                        : "None"}
                  </span>
                </div>
                <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-3 py-2">
                  Models: <span className="text-[#e8fffa]">{security?.models_ready ? "ArcFace Ready" : "Loading"}</span>
                </div>
                <div
                  style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }}
                  className="px col-span-2 flex items-center justify-between px-3 py-2"
                >
                  <span>Anti-Photo Liveness</span>
                  <span className="text-[#78ffe2]">
                    {liveness.mode === "challenge"
                      ? "Active Challenge"
                      : liveness.mode === "passive"
                        ? "Passive Guard"
                        : "Off"}
                  </span>
                </div>
              </div>
              {security?.profile_source === "legacy_faceprint" ? (
                <p className="mt-2 text-[11px] leading-5 text-[#8ab8b0]">
                  Matching legacy `data/faceprint.npy`. Calibrate 6 poses in Security after unlock.
                </p>
              ) : null}
            </div>

            {!security ? (
              <div className="px px-card space-y-2 p-4">
                <div className="text-[11px] font-bold uppercase tracking-[0.12em] text-[#78ffe2]">
                  Initializing Security Guardian
                </div>
                <p className="text-xs leading-5 text-[#8ab8b0]">
                  Waiting for backend biometric guard and camera stream...
                </p>
              </div>
            ) : security.has_pin ? (
              <form
                onSubmit={handlePinSubmit}
                className="px px-card space-y-3 p-4"
              >
                <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.12em] text-[#78ffe2]">
                  <KeyRound className="h-3.5 w-3.5" />
                  Emergency Backup PIN
                </div>
                <p className="text-xs leading-5 text-[#8ab8b0]">
                  Use your backup PIN if lighting is completely dark or your webcam is unavailable.
                </p>
                <div style={{ "--bc": "#2f7c74", "--fill": "#030c0d" }} className="px px-3 py-2.5">
                  <input
                    type="password"
                    value={pin}
                    onChange={(event) => setPin(event.target.value)}
                    placeholder="Enter backup PIN..."
                    autoFocus={!security?.camera_available}
                    className="w-full bg-transparent text-xs text-[#e8fffa] caret-[#78ffe2] outline-none placeholder:text-[#8ab8b0]"
                  />
                </div>
                <button
                  type="submit"
                  disabled={pinBusy || !pin.trim() || (security?.pin_cooldown_seconds || 0) > 0}
                  className="px px-btn px-btn-primary w-full px-4 py-2.5 text-xs"
                >
                  {security?.pin_cooldown_seconds > 0
                    ? `Wait ${security.pin_cooldown_seconds}s`
                    : pinBusy
                      ? "Verifying..."
                      : "Unlock with Backup PIN"}
                </button>
                {pinMessage ? <p className="text-xs text-[#ffb4a8]">{pinMessage}</p> : null}
              </form>
            ) : (
              <div
                style={{ "--bc": "#ffd480", "--fill": "rgba(32, 24, 10, 0.92)" }}
                className="px space-y-3 p-4"
              >
                <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.12em] text-[#ffd480]">
                  <ShieldCheck className="h-4 w-4" />
                  First-Time Calibration Needed
                </div>
                <p className="text-xs leading-5 text-[#e8fffa]">
                  No Backup PIN has been configured yet. Enter setup now to enroll multi-angle face samples and create a Backup PIN.
                </p>
                <button
                  type="button"
                  disabled={pinBusy}
                  onClick={handleFirstTimeSetup}
                  className="px px-btn px-btn-primary w-full px-4 py-2.5 text-xs"
                >
                  {pinBusy ? "Opening Setup..." : "First-Time Setup: Calibrate Face & PIN"}
                </button>
                {pinMessage ? <p className="text-xs text-[#ffb4a8]">{pinMessage}</p> : null}
              </div>
            )}
          </div>

          <div
            style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }}
            className="px px-4 py-2.5 text-[11px] leading-5 text-[#8ab8b0]"
          >
            All facial embeddings stay local (`data/face_gallery.npz`). Only VORTEX accesses the webcam while active.
          </div>
        </section>
      </div>
    </div>
  );
}
