import { useEffect, useState } from "react";
import {
  ArrowLeft,
  Camera,
  CheckCircle2,
  KeyRound,
  Lock,
  Power,
  RotateCcw,
  Shield,
  Sliders,
  Trash2,
  X,
} from "lucide-react";
import CameraFeed from "@/components/CameraFeed";
import {
  beginFaceEnrollment,
  captureFaceSample,
  completeFaceEnrollment,
  lockLaptopNow,
  resetFaceProfile,
  setBackupPin,
  updateSecuritySettings,
} from "@/services/securityService";

const CALIBRATION_POSES = [
  { id: "front-normal", title: "1. Look straight at webcam", hint: "Keep your face centered and relaxed" },
  { id: "front-closer", title: "2. Lean slightly closer", hint: "Helps capture sharper facial detail on 480p webcams" },
  { id: "slight-left", title: "3. Turn slightly left (~15 deg)", hint: "Keep both eyes visible to the lens" },
  { id: "slight-right", title: "4. Turn slightly right (~15 deg)", hint: "Keep both eyes visible to the lens" },
  { id: "slight-up", title: "5. Tilt chin slightly up", hint: "Simulates looking down at your laptop screen" },
  { id: "alt-lighting", title: "6. Alternate expression / lighting", hint: "Try with glasses on/off or tilt screen brightness" },
];

export default function SecuritySettingsPanel({
  open,
  onClose,
  security,
  onSecurityUpdated,
}) {
  const [poseIndex, setPoseIndex] = useState(0);
  const [enrollingActive, setEnrollingActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const [newPin, setNewPin] = useState("");
  const [currentPin, setCurrentPin] = useState("");

  const [unlockThreshold, setUnlockThreshold] = useState(0.48);
  const [keepaliveThreshold, setKeepaliveThreshold] = useState(0.39);
  const [absenceSeconds, setAbsenceSeconds] = useState(8);
  const [lockOnStartup, setLockOnStartup] = useState(true);
  const [continuousGuard, setContinuousGuard] = useState(true);
  const [livenessMode, setLivenessMode] = useState("challenge");
  const [cameraIndex, setCameraIndex] = useState(0);

  const [openAtLogin, setOpenAtLogin] = useState(false);
  const [startupSupported, setStartupSupported] = useState(false);

  useEffect(() => {
    if (!open) return undefined;
    const cfg = security?.config;
    if (cfg) {
      setUnlockThreshold(cfg.unlock_threshold ?? 0.48);
      setKeepaliveThreshold(cfg.keepalive_threshold ?? 0.39);
      setAbsenceSeconds(cfg.absence_lock_seconds ?? 8);
      setLockOnStartup(cfg.lock_on_startup ?? true);
      setContinuousGuard(cfg.continuous_guard_enabled ?? true);
      setLivenessMode(cfg.liveness_mode ?? (cfg.strict_liveness === false ? "off" : "challenge"));
      setCameraIndex(cfg.camera_index ?? 0);
    }

    if (window.vortexDesktop?.getStartupSettings) {
      setStartupSupported(true);
      window.vortexDesktop
        .getStartupSettings()
        .then((res) => setOpenAtLogin(Boolean(res?.openAtLogin)))
        .catch(() => {});
    }

    const onKeyDown = (event) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
    // Sync initial form state only when opening panel so live polling never resets user edits
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const activePose = CALIBRATION_POSES[poseIndex] || CALIBRATION_POSES[0];

  const handleStartEnrollment = async () => {
    setBusy(true);
    setErrorMsg("");
    setFeedback("");
    try {
      const res = await beginFaceEnrollment(true);
      setEnrollingActive(true);
      setPoseIndex(0);
      setFeedback(res.detail || "Enrollment started.");
      if (res.security) onSecurityUpdated(res.security);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleCapturePose = async (label) => {
    setBusy(true);
    setErrorMsg("");
    try {
      if (!enrollingActive) {
        await beginFaceEnrollment(false);
        setEnrollingActive(true);
      }
      const res = await captureFaceSample(label);
      setFeedback(res.detail || "Sample captured.");
      if (res.security) onSecurityUpdated(res.security);
      if (poseIndex < CALIBRATION_POSES.length - 1) {
        setPoseIndex((prev) => prev + 1);
      }
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSaveEnrollment = async (mode) => {
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await completeFaceEnrollment(mode);
      setEnrollingActive(false);
      setFeedback(res.detail || "Face profile saved.");
      if (res.security) onSecurityUpdated(res.security);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleQuickAddLightingSample = async () => {
    setBusy(true);
    setErrorMsg("");
    try {
      await beginFaceEnrollment(true);
      const cap = await captureFaceSample("current-lighting");
      if (cap.security) onSecurityUpdated(cap.security);
      const done = await completeFaceEnrollment("append");
      setEnrollingActive(false);
      setFeedback(done.detail || "Added current lighting template.");
      if (done.security) onSecurityUpdated(done.security);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleResetFace = async () => {
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await resetFaceProfile();
      setEnrollingActive(false);
      setFeedback(res.detail || "Face profile cleared.");
      if (res.security) onSecurityUpdated(res.security);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSavePin = async (event) => {
    event.preventDefault();
    if (!newPin.trim()) return;
    setBusy(true);
    setErrorMsg("");
    setFeedback("");
    try {
      const res = await setBackupPin({ newPin: newPin.trim(), currentPin: currentPin.trim() });
      setNewPin("");
      setCurrentPin("");
      setFeedback(res.detail || "Backup PIN saved.");
      if (res.security) onSecurityUpdated(res.security);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSaveGuardSettings = async () => {
    setBusy(true);
    setErrorMsg("");
    setFeedback("");
    try {
      const res = await updateSecuritySettings({
        unlock_threshold: unlockThreshold,
        keepalive_threshold: keepaliveThreshold,
        absence_lock_seconds: absenceSeconds,
        lock_on_startup: lockOnStartup,
        continuous_guard_enabled: continuousGuard,
        strict_liveness: livenessMode !== "off",
        liveness_mode: livenessMode,
        camera_index: cameraIndex,
      });
      setFeedback(res.detail || "Security settings updated.");
      if (res.security) onSecurityUpdated(res.security);
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleToggleOpenAtLogin = async () => {
    if (!window.vortexDesktop?.setOpenAtLogin) return;
    const next = !openAtLogin;
    const result = await window.vortexDesktop.setOpenAtLogin(next);
    setOpenAtLogin(Boolean(result?.openAtLogin));
    setFeedback(
      result?.openAtLogin
        ? "VORTEX will now auto-launch & lock when you log into Windows."
        : "Windows login auto-launch disabled.",
    );
  };

  const handleLockNow = async () => {
    const nextState = await lockLaptopNow("manual_lock");
    onSecurityUpdated(nextState);
    window.vortexDesktop?.syncLockState?.(true);
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-[1200] flex items-center justify-center bg-slate-950/75 px-6 py-8 backdrop-blur-md"
      onClick={onClose}
    >
      <div
        className="max-h-[90vh] w-full max-w-5xl overflow-hidden rounded-2xl border border-cyan-400/25 bg-[linear-gradient(180deg,rgba(12,17,40,0.97),rgba(8,12,28,0.96))] shadow-[0_32px_120px_rgba(0,0,0,0.55)]"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2 text-sm text-slate-300 transition hover:border-cyan-300/30 hover:text-cyan-100"
            >
              <ArrowLeft className="h-4 w-4" />
              Back
            </button>
            <Shield className="h-5 w-5 text-cyan-300" />
            <div>
              <h2 className="font-['Orbitron'] text-lg font-bold uppercase tracking-[0.16em] text-white">
                Face Guard & Lock Control
              </h2>
              <p className="text-xs text-slate-400">
                Calibrate multi-angle face templates for laptop cameras, backup PIN, and login auto-launch.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleLockNow}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/35 bg-rose-500/15 px-3 py-2 text-xs font-medium uppercase tracking-[0.1em] text-rose-100 transition hover:bg-rose-500/25"
            >
              <Lock className="h-3.5 w-3.5" />
              Lock Now
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-white/10 bg-white/[0.03] p-2 text-slate-300 transition hover:border-cyan-300/30 hover:text-cyan-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="max-h-[calc(90vh-80px)] overflow-y-auto p-6">
          {feedback ? (
            <div className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-400/30 bg-emerald-400/10 px-4 py-3 text-sm text-emerald-100">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{feedback}</span>
            </div>
          ) : null}
          {errorMsg ? (
            <div className="mb-4 rounded-xl border border-rose-400/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
              {errorMsg}
            </div>
          ) : null}

          <div className="grid gap-6 lg:grid-cols-[1.1fr_0.9fr]">
            {/* Left: Multi-Condition Face Calibration */}
            <section className="space-y-4 rounded-2xl border border-cyan-400/18 bg-cyan-400/[0.03] p-5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Camera className="h-4 w-4 text-cyan-300" />
                  <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.15em] text-white">
                    Face Calibration ({security?.template_count ?? 0}{" "}
                    {security?.profile_source === "legacy_faceprint" ? "Legacy Template" : "Saved Templates"})
                  </h3>
                </div>
                <span className="text-xs text-cyan-200">
                  Staged: {security?.staging_sample_count ?? 0}
                </span>
              </div>

              <div className="relative aspect-[4/3] overflow-hidden rounded-xl border border-white/10 bg-slate-950">
                {security?.camera_available !== false ? (
                  <CameraFeed
                    active={open}
                    overlay
                    fps={16}
                    alt="Face calibration preview"
                    emptyTitle="Starting webcam preview..."
                  />
                ) : (
                  <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-sm text-slate-400">
                    <Camera className="h-8 w-8 text-amber-300" />
                    <span>Webcam unavailable. Check Windows Camera Privacy or camera index.</span>
                    <button
                      type="button"
                      onClick={() => window.vortexDesktop?.openSystemSettings?.("camera-privacy")}
                      className="rounded-lg border border-cyan-400/30 px-3 py-1.5 text-xs text-cyan-200"
                    >
                      Open Windows Camera Privacy
                    </button>
                  </div>
                )}
                <div className="absolute bottom-2 left-2 right-2 flex items-center justify-between rounded-lg bg-slate-950/80 px-3 py-1.5 text-xs text-slate-300">
                  <span>
                    Sharpness: {security?.sharpness ?? 0} · Frontal: {security?.frontal_score ?? 0}
                  </span>
                  <span>
                    Score: {Math.round((security?.score || 0) * 100)}%
                  </span>
                </div>
              </div>

              <div className="rounded-xl border border-white/10 bg-slate-950/60 p-4">
                <div className="text-xs uppercase tracking-[0.14em] text-cyan-300">
                  Guided Step ({poseIndex + 1}/{CALIBRATION_POSES.length})
                </div>
                <div className="mt-1 text-sm font-medium text-white">{activePose.title}</div>
                <div className="mt-0.5 text-xs text-slate-400">{activePose.hint}</div>

                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleStartEnrollment}
                    className="rounded-lg border border-white/15 bg-white/[0.04] px-3 py-2 text-xs text-slate-200 hover:border-cyan-300/40"
                  >
                    <RotateCcw className="mr-1.5 inline h-3.5 w-3.5" />
                    Start Fresh Calibration
                  </button>
                  <button
                    type="button"
                    disabled={busy || !security?.camera_available}
                    onClick={() => handleCapturePose(activePose.id)}
                    className="rounded-lg bg-cyan-400 px-4 py-2 text-xs font-semibold text-slate-950 hover:brightness-110 disabled:opacity-50"
                  >
                    Capture Step Sample
                  </button>
                  <button
                    type="button"
                    disabled={busy || !security?.camera_available}
                    onClick={handleQuickAddLightingSample}
                    className="rounded-lg border border-cyan-400/35 bg-cyan-400/10 px-3 py-2 text-xs text-cyan-100 hover:bg-cyan-400/20 disabled:opacity-50"
                  >
                    + Add Current Room Lighting
                  </button>
                </div>

                {(security?.staging_sample_count || 0) > 0 ? (
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-white/10 pt-3">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleSaveEnrollment("replace")}
                      className="rounded-lg bg-emerald-400 px-3 py-2 text-xs font-semibold text-slate-950 hover:brightness-110"
                    >
                      Save & Replace Face Profile ({security.staging_sample_count})
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleSaveEnrollment("append")}
                      className="rounded-lg border border-emerald-400/40 bg-emerald-400/10 px-3 py-2 text-xs text-emerald-100 hover:bg-emerald-400/20"
                    >
                      Append to Existing Profile
                    </button>
                  </div>
                ) : null}
              </div>

              <div className="flex items-center justify-between pt-1">
                <span className="text-xs text-slate-400">
                  Tip: Capture 4–6 poses across both bright and dim monitor lighting for rock-solid recognition.
                </span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleResetFace}
                  className="inline-flex items-center gap-1 rounded-lg border border-rose-400/25 px-2.5 py-1.5 text-xs text-rose-300 hover:bg-rose-500/10"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Clear Face
                </button>
              </div>
            </section>

            {/* Right: Backup PIN, Auto-Launch & Threshold Tuning */}
            <section className="space-y-5">
              <form
                onSubmit={handleSavePin}
                className="space-y-3 rounded-2xl border border-violet-400/18 bg-violet-400/[0.03] p-5"
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <KeyRound className="h-4 w-4 text-violet-300" />
                    <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.15em] text-white">
                      Backup PIN {security?.has_pin ? "(Configured)" : "(Required)"}
                    </h3>
                  </div>
                </div>
                {security?.has_pin ? (
                  <input
                    type="password"
                    value={currentPin}
                    onChange={(event) => setCurrentPin(event.target.value)}
                    placeholder="Current PIN (optional while unlocked)"
                    className="w-full rounded-xl border border-white/10 bg-slate-950/75 px-3.5 py-2.5 text-sm text-slate-100 outline-none focus:border-violet-300/40"
                  />
                ) : null}
                <input
                  type="password"
                  value={newPin}
                  onChange={(event) => setNewPin(event.target.value)}
                  placeholder="New backup PIN / passphrase (min 4 chars)"
                  className="w-full rounded-xl border border-white/10 bg-slate-950/75 px-3.5 py-2.5 text-sm text-slate-100 outline-none focus:border-violet-300/40"
                />
                <button
                  type="submit"
                  disabled={busy || newPin.trim().length < 4}
                  className="w-full rounded-xl border border-violet-400/35 bg-violet-400/15 px-4 py-2.5 text-sm font-medium text-violet-100 transition hover:bg-violet-400/25 disabled:opacity-50"
                >
                  {security?.has_pin ? "Update Backup PIN" : "Set Backup PIN"}
                </button>
              </form>

              <div className="space-y-3 rounded-2xl border border-white/10 bg-white/[0.03] p-5">
                <div className="flex items-center gap-2">
                  <Power className="h-4 w-4 text-cyan-300" />
                  <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.15em] text-white">
                    Windows Login Startup
                  </h3>
                </div>
                <p className="text-xs leading-5 text-slate-400">
                  Enable this once you have calibrated your face and tested unlocking. VORTEX will launch
                  automatically on Windows login and lock all monitors until your face is verified.
                </p>
                <button
                  type="button"
                  disabled={!startupSupported}
                  onClick={handleToggleOpenAtLogin}
                  className={`w-full rounded-xl border px-4 py-3 text-left text-sm transition ${
                    openAtLogin
                      ? "border-cyan-400/45 bg-cyan-400/15 text-cyan-100"
                      : "border-white/10 bg-slate-950/60 text-slate-300"
                  }`}
                >
                  {startupSupported
                    ? openAtLogin
                      ? "Auto-launch on Windows login: ENABLED"
                      : "Auto-launch on Windows login: DISABLED (Click to enable)"
                    : "Open VORTEX via Electron desktop app to toggle Windows startup"}
                </button>
              </div>

              <div className="space-y-4 rounded-2xl border border-white/10 bg-white/[0.03] p-5">
                <div className="flex items-center gap-2">
                  <Sliders className="h-4 w-4 text-cyan-300" />
                  <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.15em] text-white">
                    24/7 Guard Tuning
                  </h3>
                </div>

                <label className="block space-y-1">
                  <div className="flex justify-between text-xs text-slate-300">
                    <span>Unlock Strictness Threshold</span>
                    <span>{Math.round(unlockThreshold * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0.34"
                    max="0.62"
                    step="0.01"
                    value={unlockThreshold}
                    onChange={(e) => setUnlockThreshold(Number(e.target.value))}
                    className="w-full accent-cyan-300"
                  />
                  <span className="block text-[11px] text-slate-400">
                    Recommended 42–48% for noisy laptop cameras (lower = easier in dim light).
                  </span>
                </label>

                <label className="block space-y-1">
                  <div className="flex justify-between text-xs text-slate-300">
                    <span>Keep-Alive Threshold</span>
                    <span>{Math.round(keepaliveThreshold * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0.28"
                    max="0.55"
                    step="0.01"
                    value={keepaliveThreshold}
                    onChange={(e) => setKeepaliveThreshold(Number(e.target.value))}
                    className="w-full accent-cyan-300"
                  />
                </label>

                <label className="block space-y-1">
                  <div className="flex justify-between text-xs text-slate-300">
                    <span>Auto-Lock When Absent</span>
                    <span>{absenceSeconds}s</span>
                  </div>
                  <input
                    type="range"
                    min="3"
                    max="60"
                    step="1"
                    value={absenceSeconds}
                    onChange={(e) => setAbsenceSeconds(Number(e.target.value))}
                    className="w-full accent-cyan-300"
                  />
                </label>

                <div className="grid grid-cols-2 gap-2 text-xs">
                  <button
                    type="button"
                    onClick={() => setLockOnStartup((v) => !v)}
                    className={`rounded-lg border px-3 py-2 text-left ${
                      lockOnStartup
                        ? "border-cyan-400/40 bg-cyan-400/10 text-cyan-100"
                        : "border-white/10 text-slate-400"
                    }`}
                  >
                    Lock on startup: {lockOnStartup ? "ON" : "OFF"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setContinuousGuard((v) => !v)}
                    className={`rounded-lg border px-3 py-2 text-left ${
                      continuousGuard
                        ? "border-cyan-400/40 bg-cyan-400/10 text-cyan-100"
                        : "border-white/10 text-slate-400"
                    }`}
                  >
                    24/7 Face Guard: {continuousGuard ? "ON" : "OFF"}
                  </button>
                  <label className="col-span-2 block space-y-1.5 rounded-lg border border-white/10 bg-slate-950/50 p-3">
                    <div className="flex items-center justify-between text-slate-200">
                      <span>Anti-Photo & Liveness Mode</span>
                      <span className="text-[11px] text-cyan-200">
                        {security?.liveness?.landmarks_106_ready ? "106-pt Eye + 3D Active" : "5-pt 3D Active"}
                      </span>
                    </div>
                    <div className="grid grid-cols-3 gap-1.5 pt-1">
                      {[
                        { id: "challenge", label: "Active Challenge" },
                        { id: "passive", label: "Passive Guard" },
                        { id: "off", label: "Off" },
                      ].map((modeOpt) => (
                        <button
                          key={modeOpt.id}
                          type="button"
                          onClick={() => setLivenessMode(modeOpt.id)}
                          className={`rounded-md border px-2 py-1.5 text-center transition ${
                            livenessMode === modeOpt.id
                              ? "border-cyan-300/60 bg-cyan-400/20 font-medium text-cyan-100"
                              : "border-white/10 text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          {modeOpt.label}
                        </button>
                      ))}
                    </div>
                    <span className="block text-[11px] text-slate-400">
                      Active Challenge blocks printed photos, phone screens, and videos with a quick randomized blink or 3D head turn.
                    </span>
                  </label>
                  <label className="col-span-2 flex items-center justify-between rounded-lg border border-white/10 px-3 py-2 text-slate-300">
                    <span>Camera Index</span>
                    <input
                      type="number"
                      min="0"
                      max="10"
                      value={cameraIndex}
                      onChange={(e) => setCameraIndex(Number(e.target.value))}
                      className="w-12 bg-transparent text-right text-cyan-200 outline-none"
                    />
                  </label>
                </div>

                <button
                  type="button"
                  disabled={busy}
                  onClick={handleSaveGuardSettings}
                  className="w-full rounded-xl bg-gradient-to-r from-cyan-400 to-sky-400 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:brightness-110 disabled:opacity-50"
                >
                  Save Guard Settings
                </button>
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}
