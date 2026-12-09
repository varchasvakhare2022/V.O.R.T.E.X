import { useEffect, useState } from "react";
import { AlertTriangle, Camera, Eye, KeyRound, Lock, ShieldAlert, ShieldCheck } from "lucide-react";
import VortexSpiralLogo from "@/components/VortexSpiralLogo";
import {
  getCameraFrameUrl,
  getCameraStreamUrl,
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
  const [useSnapshotFallback, setUseSnapshotFallback] = useState(false);
  const [snapshotUrl, setSnapshotUrl] = useState(() => getCameraFrameUrl(true));

  const streamUrl = getCameraStreamUrl(true);

  useEffect(() => {
    if (!useSnapshotFallback) return undefined;
    const timer = setInterval(() => {
      setSnapshotUrl(getCameraFrameUrl(true));
    }, 260);
    return () => clearInterval(timer);
  }, [useSnapshotFallback]);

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

  return (
    <div className="fixed inset-0 z-[2000] flex items-center justify-center bg-[#030712] p-6 text-slate-100 select-none">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_top_left,rgba(0,217,255,0.12),transparent_38%),radial-gradient(circle_at_bottom_right,rgba(163,102,255,0.12),transparent_40%)]" />

      <div className="relative z-10 grid w-full max-w-5xl gap-6 rounded-3xl border border-cyan-400/25 bg-[linear-gradient(160deg,rgba(10,16,38,0.96),rgba(5,9,22,0.98))] p-8 shadow-[0_32px_120px_rgba(0,0,0,0.7)] lg:grid-cols-[1.15fr_0.85fr]">
        {/* Left: Live Webcam Feed & Biometric Scanner */}
        <section className="flex flex-col gap-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <VortexSpiralLogo size={38} animated glow={false} />
              <div>
                <div className="font-['Orbitron'] text-lg font-bold tracking-[0.2em] text-cyan-300">
                  VORTEX BIOMETRIC LOCK
                </div>
                <div className="text-xs uppercase tracking-[0.14em] text-slate-400">
                  {security ? formatLockReason(security.lock_reason) : "Connecting to security guardian..."}
                </div>
              </div>
            </div>

            <span className="inline-flex items-center gap-2 rounded-full border border-rose-400/35 bg-rose-500/10 px-3 py-1.5 text-xs uppercase tracking-[0.12em] text-rose-200">
              <Lock className="h-3.5 w-3.5" />
              Locked
            </span>
          </div>

          <div className="relative aspect-[4/3] w-full overflow-hidden rounded-2xl border border-cyan-400/25 bg-slate-950">
            {security?.camera_available ? (
              <img
                src={useSnapshotFallback ? snapshotUrl : streamUrl}
                alt="Live camera verification stream"
                onError={() => setUseSnapshotFallback(true)}
                className="h-full w-full object-cover"
              />
            ) : (
              <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center text-slate-400">
                <Camera className="h-10 w-10 text-amber-300/80" />
                <p className="text-sm">
                  {security?.models_error ||
                    securityError ||
                    "Waiting for laptop webcam feed... Ensure no other app is locking the camera."}
                </p>
              </div>
            )}

            <div className="absolute bottom-3 left-3 right-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-slate-950/80 px-4 py-2.5 text-xs backdrop-blur-md">
              <span className="inline-flex items-center gap-2 text-cyan-200">
                <Eye className="h-3.5 w-3.5" />
                {security?.presence_status === "owner"
                  ? "Owner face matched — verifying..."
                  : security?.presence_status === "unknown"
                    ? "Unrecognized face in frame"
                    : security?.presence_status === "obstructed"
                      ? "Camera obstructed / too dark"
                      : "Scanning for your face..."}
              </span>
              <span className="text-slate-300">
                Brightness {security?.brightness ?? "--"} · Mode {security?.enhancement_used ?? "auto"}
              </span>
            </div>
          </div>

          <div className="space-y-2 rounded-2xl border border-white/10 bg-white/[0.03] p-4">
            <div className="flex items-center justify-between text-xs uppercase tracking-[0.12em] text-slate-300">
              <span>Face Match Confidence</span>
              <span>
                {scorePct}% (Threshold {thresholdPct}%)
              </span>
            </div>
            <div className="relative h-2.5 overflow-hidden rounded-full bg-slate-900">
              <div
                className={`h-full transition-all duration-200 ${
                  scorePct >= thresholdPct
                    ? "bg-gradient-to-r from-cyan-400 to-emerald-400"
                    : "bg-gradient-to-r from-amber-400 to-rose-400"
                }`}
                style={{ width: `${scorePct}%` }}
              />
              <div
                className="absolute bottom-0 top-0 w-0.5 bg-white/80"
                style={{ left: `${thresholdPct}%` }}
                title="Unlock threshold"
              />
            </div>
            {security?.quality_warning ? (
              <p className="flex items-center gap-2 pt-1 text-xs text-amber-200">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                {security.quality_warning}
              </p>
            ) : null}
          </div>
        </section>

        {/* Right: Status & Fallback PIN */}
        <section className="flex flex-col justify-between gap-5">
          <div className="space-y-4">
            <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-5">
              <div className="flex items-center gap-2 text-xs uppercase tracking-[0.16em] text-cyan-200">
                <ShieldAlert className="h-4 w-4" />
                24/7 Laptop Guard
              </div>
              <p className="mt-2 text-sm leading-6 text-slate-300">
                {security?.message ||
                  "Everything remains locked until your face is recognized. Low-light enhancement and multi-angle matching are active."}
              </p>
              <div className="mt-3 grid grid-cols-2 gap-2 text-xs text-slate-400">
                <div className="rounded-xl border border-white/8 bg-slate-950/50 px-3 py-2">
                  Profile:{" "}
                  <span className="text-slate-100">
                    {security?.profile_source === "multi_pose_gallery"
                      ? `Gallery (${security?.template_count ?? 0})`
                      : security?.profile_source === "legacy_faceprint"
                        ? "Saved faceprint.npy (1)"
                        : "Not enrolled"}
                  </span>
                </div>
                <div className="rounded-xl border border-white/8 bg-slate-950/50 px-3 py-2">
                  Models: <span className="text-slate-100">{security?.models_ready ? "ArcFace Ready" : "Loading"}</span>
                </div>
              </div>
              {security?.profile_source === "legacy_faceprint" ? (
                <p className="mt-2 text-xs leading-5 text-cyan-200/80">
                  Matching against your previously enrolled biometric vector (`data/faceprint.npy`). Re-enroll in
                  Security Settings for 6-pose multi-lighting accuracy.
                </p>
              ) : null}
            </div>

            {!security ? (
              <div className="space-y-2 rounded-2xl border border-cyan-400/20 bg-slate-950/60 p-5">
                <div className="text-xs uppercase tracking-[0.16em] text-cyan-200">
                  Initializing Security Guardian
                </div>
                <p className="text-xs leading-5 text-slate-400">
                  Waiting for backend biometric guard and camera stream...
                </p>
              </div>
            ) : security.has_pin ? (
              <form
                onSubmit={handlePinSubmit}
                className="space-y-3 rounded-2xl border border-violet-400/20 bg-violet-400/[0.04] p-5"
              >
                <div className="flex items-center gap-2 text-xs uppercase tracking-[0.16em] text-violet-200">
                  <KeyRound className="h-4 w-4" />
                  Emergency Backup PIN
                </div>
                <p className="text-xs leading-5 text-slate-400">
                  Use your backup PIN if lighting is completely dark or your webcam is unavailable.
                </p>
                <input
                  type="password"
                  value={pin}
                  onChange={(event) => setPin(event.target.value)}
                  placeholder="Enter backup PIN / passphrase"
                  autoFocus={!security?.camera_available}
                  className="w-full rounded-xl border border-white/12 bg-slate-950/80 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-cyan-300/50"
                />
                <button
                  type="submit"
                  disabled={pinBusy || !pin.trim() || (security?.pin_cooldown_seconds || 0) > 0}
                  className="w-full rounded-xl bg-gradient-to-r from-cyan-400 to-violet-400 px-4 py-3 text-sm font-semibold text-slate-950 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {security?.pin_cooldown_seconds > 0
                    ? `Wait ${security.pin_cooldown_seconds}s`
                    : pinBusy
                      ? "Verifying..."
                      : "Unlock with Backup PIN"}
                </button>
                {pinMessage ? <p className="text-xs text-rose-300">{pinMessage}</p> : null}
              </form>
            ) : (
              <div className="space-y-3 rounded-2xl border border-amber-400/25 bg-amber-400/[0.05] p-5">
                <div className="flex items-center gap-2 text-xs uppercase tracking-[0.16em] text-amber-200">
                  <ShieldCheck className="h-4 w-4" />
                  First-Time Calibration Needed
                </div>
                <p className="text-xs leading-5 text-slate-300">
                  No Backup PIN has been configured yet. If your old faceprint does not match this laptop camera,
                  enter setup now to enroll multi-angle face samples and create a Backup PIN.
                </p>
                <button
                  type="button"
                  disabled={pinBusy}
                  onClick={handleFirstTimeSetup}
                  className="w-full rounded-xl border border-amber-300/40 bg-amber-400/15 px-4 py-3 text-sm font-semibold text-amber-100 transition hover:bg-amber-400/25 disabled:opacity-50"
                >
                  {pinBusy ? "Opening Setup..." : "First-Time Setup: Calibrate Face & PIN"}
                </button>
                {pinMessage ? <p className="text-xs text-rose-300">{pinMessage}</p> : null}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-white/8 bg-slate-950/60 px-4 py-3 text-xs leading-5 text-slate-400">
            All facial embeddings stay local on this laptop (`data/face_gallery.npz`). Only VORTEX uses the webcam
            while active.
          </div>
        </section>
      </div>
    </div>
  );
}
