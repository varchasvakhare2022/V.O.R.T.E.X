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
import LedMeter from "@/components/LedMeter";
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
  const [armResetFace, setArmResetFace] = useState(false);

  useEffect(() => {
    if (!armResetFace) return undefined;
    const t = setTimeout(() => setArmResetFace(false), 4000);
    return () => clearTimeout(t);
  }, [armResetFace]);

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
    setArmResetFace(false);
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

  const posePct = Math.round(((poseIndex + 1) / CALIBRATION_POSES.length) * 100);

  return (
    <div
      className="fixed inset-0 z-[1200] flex items-center justify-center bg-[#030b0d]/85 px-6 py-8 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="px px-panel crt-on flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden p-[2px] shadow-[0_24px_90px_rgba(0,0,0,0.65)]"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex shrink-0 items-center justify-between border-b border-dashed border-[#1d4a48] px-5 py-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onClose}
              className="px px-btn inline-flex items-center gap-2 px-3 py-1.5 text-xs text-[#b4d8d1]"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back
            </button>
            <span className="px-led on" />
            <Shield className="h-4 w-4 text-[#78ffe2]" />
            <div>
              <h2 className="font-display text-lg font-black uppercase tracking-[0.1em] text-[#e8fffa]">
                Face Guard & Lock Control
              </h2>
              <p className="text-[11px] text-[#8ab8b0]">
                Calibrate multi-angle templates, backup PIN, and Windows auto-launch.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleLockNow}
              className="px px-btn px-btn-danger inline-flex items-center gap-1.5 px-3 py-1.5 text-[11px]"
            >
              <Lock className="h-3.5 w-3.5" />
              Lock Now
            </button>
            <button
              type="button"
              onClick={onClose}
              className="px px-btn p-2 text-[#b4d8d1]"
              aria-label="Close security settings"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          {feedback ? (
            <div
              style={{ "--bc": "#78ffe2", "--fill": "#0a2a28" }}
              className="px mb-4 flex items-center gap-2 px-4 py-2.5 text-xs text-[#e8fffa]"
            >
              <CheckCircle2 className="h-4 w-4 shrink-0 text-[#78ffe2]" />
              <span>{feedback}</span>
            </div>
          ) : null}
          {errorMsg ? (
            <div
              style={{ "--bc": "#ffb4a8", "--fill": "#281110" }}
              className="px mb-4 px-4 py-2.5 text-xs text-[#ffb4a8]"
            >
              {errorMsg}
            </div>
          ) : null}

          <div className="grid gap-5 lg:grid-cols-[1.1fr_0.9fr]">
            {/* Left: Multi-Condition Face Calibration */}
            <section className="px px-card-hot space-y-4 p-4">
              <div className="flex items-center justify-between border-b border-dashed border-[#12302e] pb-2">
                <div className="flex items-center gap-2">
                  <Camera className="h-3.5 w-3.5 text-[#78ffe2]" />
                  <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                    Face Calibration ({security?.template_count ?? 0}{" "}
                    {security?.profile_source === "legacy_faceprint" ? "Legacy" : "Templates"})
                  </h3>
                </div>
                <span className="text-[11px] text-[#78ffe2]">
                  Staged: {security?.staging_sample_count ?? 0}
                </span>
              </div>

              <div
                style={{ "--bc": "#4fbfa9", "--fill": "#030c0d" }}
                className="px relative aspect-[4/3] overflow-hidden p-[2px]"
              >
                {security?.camera_available !== false ? (
                  <CameraFeed
                    active={open}
                    overlay
                    fps={16}
                    alt="Face calibration preview"
                    emptyTitle="Starting webcam preview..."
                  />
                ) : (
                  <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-xs text-[#8ab8b0]">
                    <Camera className="h-8 w-8 text-[#ffd480]" />
                    <span>Webcam unavailable. Check Windows Camera Privacy or camera index.</span>
                    <button
                      type="button"
                      onClick={() => window.vortexDesktop?.openSystemSettings?.("camera-privacy")}
                      className="px px-btn px-3 py-1.5 text-[11px] text-[#78ffe2]"
                    >
                      Open Windows Camera Privacy
                    </button>
                  </div>
                )}
                <div
                  style={{ "--bc": "#1d4a48", "--fill": "rgba(5, 18, 20, 0.88)" }}
                  className="px absolute bottom-2 left-2 right-2 flex items-center justify-between px-3 py-1.5 text-[11px] text-[#b4d8d1]"
                >
                  <span>
                    Sharpness: {security?.sharpness ?? 0} · Frontal: {security?.frontal_score ?? 0}
                  </span>
                  <span className="text-[#78ffe2]">
                    Score: {Math.round((security?.score || 0) * 100)}%
                  </span>
                </div>
              </div>

              <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px space-y-2.5 p-3.5">
                <div className="flex items-center justify-between text-[11px] uppercase tracking-[0.1em] text-[#78ffe2]">
                  <span>Guided Step ({poseIndex + 1}/{CALIBRATION_POSES.length})</span>
                  <span>{posePct}%</span>
                </div>
                <LedMeter value={posePct} segments={CALIBRATION_POSES.length} />
                <div className="pt-1 text-xs font-bold text-[#e8fffa]">{activePose.title}</div>
                <div className="text-[11px] text-[#8ab8b0]">{activePose.hint}</div>

                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleStartEnrollment}
                    className="px px-btn px-3 py-1.5 text-[11px] text-[#b4d8d1]"
                  >
                    <RotateCcw className="mr-1.5 inline h-3 w-3" />
                    Fresh Start
                  </button>
                  <button
                    type="button"
                    disabled={busy || !security?.camera_available}
                    onClick={() => handleCapturePose(activePose.id)}
                    className="px px-btn px-btn-primary px-3.5 py-1.5 text-[11px]"
                  >
                    Capture Sample
                  </button>
                  <button
                    type="button"
                    disabled={busy || !security?.camera_available}
                    onClick={handleQuickAddLightingSample}
                    className="px px-btn px-3 py-1.5 text-[11px] text-[#78ffe2]"
                  >
                    + Lighting Sample
                  </button>
                </div>

                {(security?.staging_sample_count || 0) > 0 ? (
                  <div className="mt-2 flex flex-wrap gap-2 border-t border-dashed border-[#12302e] pt-3">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleSaveEnrollment("replace")}
                      className="px px-btn px-btn-primary px-3 py-1.5 text-[11px]"
                    >
                      Save & Replace ({security.staging_sample_count})
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleSaveEnrollment("append")}
                      className="px px-btn px-btn-active px-3 py-1.5 text-[11px]"
                    >
                      Append
                    </button>
                  </div>
                ) : null}
              </div>

              <div className="flex items-center justify-between pt-1">
                <span className="text-[11px] text-[#8ab8b0]">
                  Capture 4–6 poses across bright and dim monitor lighting.
                </span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    if (armResetFace) handleResetFace();
                    else setArmResetFace(true);
                  }}
                  className={`px px-btn inline-flex items-center gap-1 px-2.5 py-1.5 text-[11px] ${
                    armResetFace ? "px-btn-danger-hot" : "px-btn-danger"
                  }`}
                >
                  <Trash2 className="h-3 w-3" />
                  {armResetFace ? "Confirm" : "Clear Face"}
                </button>
              </div>
            </section>

            {/* Right: Backup PIN, Auto-Launch & Threshold Tuning */}
            <section className="space-y-4">
              <form onSubmit={handleSavePin} className="px px-card space-y-2.5 p-4">
                <div className="flex items-center gap-2 border-b border-dashed border-[#12302e] pb-2">
                  <KeyRound className="h-3.5 w-3.5 text-[#78ffe2]" />
                  <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                    Backup PIN {security?.has_pin ? "(Configured)" : "(Required)"}
                  </h3>
                </div>
                {security?.has_pin ? (
                  <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-3 py-2">
                    <input
                      type="password"
                      value={currentPin}
                      onChange={(event) => setCurrentPin(event.target.value)}
                      placeholder="Current PIN (optional unlocked)"
                      className="w-full bg-transparent text-xs text-[#e8fffa] outline-none placeholder:text-[#8ab8b0]"
                    />
                  </div>
                ) : null}
                <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-3 py-2">
                  <input
                    type="password"
                    value={newPin}
                    onChange={(event) => setNewPin(event.target.value)}
                    placeholder="New backup PIN (min 4 chars)"
                    className="w-full bg-transparent text-xs text-[#e8fffa] outline-none placeholder:text-[#8ab8b0]"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busy || newPin.trim().length < 4}
                  className="px px-btn w-full px-4 py-2 text-[11px] text-[#78ffe2]"
                >
                  {security?.has_pin ? "Update Backup PIN" : "Set Backup PIN"}
                </button>
              </form>

              <div className="px px-card space-y-2.5 p-4">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                      <Power className="h-3.5 w-3.5 text-[#78ffe2]" />
                      Windows Login Auto-Launch
                    </div>
                    <p className="mt-1 text-[11px] leading-5 text-[#8ab8b0]">
                      {startupSupported
                        ? "Launch and lock all monitors automatically when signing into Windows."
                        : "Launch via Electron desktop app to toggle Windows startup."}
                    </p>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    disabled={!startupSupported}
                    aria-checked={String(openAtLogin)}
                    onClick={handleToggleOpenAtLogin}
                    className="px px-switch shrink-0"
                  />
                </div>
              </div>

              <div className="px px-card space-y-3 p-4">
                <div className="flex items-center gap-2 border-b border-dashed border-[#12302e] pb-2">
                  <Sliders className="h-3.5 w-3.5 text-[#78ffe2]" />
                  <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                    24/7 Guard Tuning
                  </h3>
                </div>

                <label className="block space-y-1">
                  <div className="flex justify-between text-[11px] text-[#b4d8d1]">
                    <span>Unlock Strictness Threshold</span>
                    <span className="text-[#78ffe2]">{Math.round(unlockThreshold * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0.34"
                    max="0.62"
                    step="0.01"
                    value={unlockThreshold}
                    onChange={(e) => setUnlockThreshold(Number(e.target.value))}
                    className="px-slider"
                  />
                </label>

                <label className="block space-y-1">
                  <div className="flex justify-between text-[11px] text-[#b4d8d1]">
                    <span>Keep-Alive Threshold</span>
                    <span className="text-[#78ffe2]">{Math.round(keepaliveThreshold * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0.28"
                    max="0.55"
                    step="0.01"
                    value={keepaliveThreshold}
                    onChange={(e) => setKeepaliveThreshold(Number(e.target.value))}
                    className="px-slider"
                  />
                </label>

                <label className="block space-y-1">
                  <div className="flex justify-between text-[11px] text-[#b4d8d1]">
                    <span>Auto-Lock When Absent</span>
                    <span className="text-[#78ffe2]">{absenceSeconds}s</span>
                  </div>
                  <input
                    type="range"
                    min="3"
                    max="60"
                    step="1"
                    value={absenceSeconds}
                    onChange={(e) => setAbsenceSeconds(Number(e.target.value))}
                    className="px-slider"
                  />
                </label>

                <div className="space-y-2 border-t border-dashed border-[#12302e] pt-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-[#e8fffa]">Lock on startup</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={String(lockOnStartup)}
                      onClick={() => setLockOnStartup((v) => !v)}
                      className="px px-switch"
                    />
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[#e8fffa]">24/7 Continuous Face Guard</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={String(continuousGuard)}
                      onClick={() => setContinuousGuard((v) => !v)}
                      className="px px-switch"
                    />
                  </div>
                </div>

                <div className="space-y-2 border-t border-dashed border-[#12302e] pt-2.5">
                  <div className="flex items-center justify-between text-[11px] text-[#b4d8d1]">
                    <span>Anti-Photo Liveness</span>
                    <span className="text-[#78ffe2]">
                      {security?.liveness?.landmarks_106_ready ? "106-pt 3D Active" : "5-pt 3D Active"}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-1.5 text-[11px]">
                    {[
                      { id: "challenge", label: "Active Challenge" },
                      { id: "passive", label: "Passive" },
                      { id: "off", label: "Off" },
                    ].map((modeOpt) => (
                      <button
                        key={modeOpt.id}
                        type="button"
                        onClick={() => setLivenessMode(modeOpt.id)}
                        className={`px px-btn px-2 py-1.5 text-center ${
                          livenessMode === modeOpt.id ? "px-btn-active" : "text-[#8ab8b0]"
                        }`}
                      >
                        {modeOpt.label}
                      </button>
                    ))}
                  </div>
                </div>

                <label className="flex items-center justify-between border-t border-dashed border-[#12302e] pt-2.5 text-xs text-[#b4d8d1]">
                  <span>Camera Index</span>
                  <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-2 py-1">
                    <input
                      type="number"
                      min="0"
                      max="10"
                      value={cameraIndex}
                      onChange={(e) => setCameraIndex(Number(e.target.value))}
                      className="w-12 bg-transparent text-right text-xs text-[#78ffe2] outline-none"
                    />
                  </div>
                </label>

                <button
                  type="button"
                  disabled={busy}
                  onClick={handleSaveGuardSettings}
                  className="px px-btn px-btn-primary w-full px-4 py-2 text-xs"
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
