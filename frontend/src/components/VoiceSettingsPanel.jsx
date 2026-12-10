import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Mic, Radio, RefreshCcw, Settings2, ShieldCheck, Trash2, Volume2, X } from "lucide-react";
import LedMeter from "@/components/LedMeter";
import {
  completeVoiceEnrollment,
  enrollVoiceSample,
  fetchMicStatus,
  fetchVoiceProfileStatus,
  resetVoiceProfile,
  unmuteWindowsMic,
  updateVoiceGuardSettings,
} from "@/services/chatService";
import { startWavStreamRecorder } from "@/utils/audioCapture";

export default function VoiceSettingsPanel({
  open,
  onClose,
  speechSupported,
  sttSupported,
  voiceEnabled,
  setVoiceEnabled,
  autoSpeakReplies,
  setAutoSpeakReplies,
  alwaysOnMic,
  setAlwaysOnMic,
  listenMode,
  setListenMode,
  setVoiceEnrollBusy,
  selectedVoiceURI,
  setSelectedVoiceURI,
  speechRate,
  setSpeechRate,
  speechPitch,
  setSpeechPitch,
  speechLanguage,
  setSpeechLanguage,
  inputDevices,
  outputDevices,
  selectedInputDeviceId,
  setSelectedInputDeviceId,
  refreshAudioDevices,
  onOpenSoundSettings,
}) {
  const [voiceProfile, setVoiceProfile] = useState(null);
  const [micStatus, setMicStatus] = useState(null);
  const [unmutingMic, setUnmutingMic] = useState(false);
  const [recordingSample, setRecordingSample] = useState(false);
  const [sampleLevel, setSampleLevel] = useState(0);
  const [voiceMsg, setVoiceMsg] = useState("");
  const [voiceErr, setVoiceErr] = useState("");
  const [voiceThreshold, setVoiceThreshold] = useState(0.62);
  const [armResetVoice, setArmResetVoice] = useState(false);
  const wavRecorderRef = useRef(null);
  const sampleTimerRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const setVoiceEnrollBusyRef = useRef(setVoiceEnrollBusy);
  setVoiceEnrollBusyRef.current = setVoiceEnrollBusy;

  useEffect(() => {
    if (!armResetVoice) return undefined;
    const t = setTimeout(() => setArmResetVoice(false), 4000);
    return () => clearTimeout(t);
  }, [armResetVoice]);

  useEffect(() => {
    if (!open) return undefined;

    fetchVoiceProfileStatus()
      .then((res) => {
        setVoiceProfile(res);
        if (typeof res?.threshold === "number") setVoiceThreshold(res.threshold);
      })
      .catch(() => {});

    fetchMicStatus()
      .then((res) => setMicStatus(res))
      .catch(() => {});

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        onCloseRef.current?.();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      if (sampleTimerRef.current) {
        clearTimeout(sampleTimerRef.current);
        sampleTimerRef.current = null;
      }
      wavRecorderRef.current?.cancel?.();
      wavRecorderRef.current = null;
      setRecordingSample(false);
      setSampleLevel(0);
      setVoiceEnrollBusyRef.current?.(false);
    };
  }, [open]);

  const handleUnmuteMic = async () => {
    setUnmutingMic(true);
    setVoiceErr("");
    try {
      const res = await unmuteWindowsMic();
      if (res?.mic) setMicStatus(res.mic);
      if (res?.ok) {
        setVoiceMsg(res.detail || "Windows microphone unmuted.");
      } else {
        setVoiceErr(res?.detail || "Could not unmute Windows microphone.");
      }
    } catch (err) {
      setVoiceErr(err?.message || "Failed to unmute Windows microphone.");
    } finally {
      setUnmutingMic(false);
    }
  };

  const recordVoiceEnrollSample = async () => {
    if (recordingSample || !navigator.mediaDevices?.getUserMedia) return;
    setVoiceErr("");
    setVoiceMsg("Checking microphone state...");
    setSampleLevel(0);
    setRecordingSample(true);
    setVoiceEnrollBusy?.(true);

    try {
      const latestMic = await fetchMicStatus().catch(() => null);
      if (latestMic) setMicStatus(latestMic);
      if (latestMic?.muted) {
        setVoiceMsg("");
        setRecordingSample(false);
        setVoiceEnrollBusy?.(false);
        setVoiceErr(
          "Your Windows microphone is MUTED. Click 'Unmute Windows Mic' above or turn off your mic's mute switch, then record again.",
        );
        return;
      }

      setVoiceMsg("Preparing microphone...");
      await new Promise((resolve) => setTimeout(resolve, 380));
      const controller = await startWavStreamRecorder({
        deviceId: selectedInputDeviceId,
        echoCancellation: true,
        onLevel: (rms) => {
          setSampleLevel(Math.min(100, Math.round(rms * 4200)));
        },
        onTrackMuteChange: (muted) => {
          if (muted) {
            setMicStatus((prev) => ({ ...(prev || {}), muted: true }));
          }
        },
      });
      wavRecorderRef.current = controller;
      setVoiceMsg("Listening now (3s): Speak 'Hey Vortex, open Chrome and check my system'...");

      sampleTimerRef.current = setTimeout(async () => {
        sampleTimerRef.current = null;
        const active = wavRecorderRef.current;
        wavRecorderRef.current = null;
        if (!active) return;

        try {
          const trackMutedDuringCapture = active.isTrackMuted?.();
          const { blob } = active.stop();
          if (trackMutedDuringCapture) {
            fetchMicStatus().then((m) => setMicStatus(m)).catch(() => {});
          }
          setVoiceMsg("Saving voiceprint sample...");
          const isFirst = (voiceProfile?.staging_count || 0) === 0;
          const res = await enrollVoiceSample(blob, isFirst);
          setVoiceProfile(res.voice);
          if (res?.mic) setMicStatus(res.mic);
          setVoiceErr("");
          setVoiceMsg(res.detail || "Sample recorded.");
        } catch (err) {
          fetchMicStatus().then((m) => setMicStatus(m)).catch(() => {});
          setVoiceMsg("");
          setVoiceErr(err.message || "Failed to enroll voice sample.");
        } finally {
          setRecordingSample(false);
          setSampleLevel(0);
          setVoiceEnrollBusy?.(false);
        }
      }, 3200);
    } catch (err) {
      setVoiceMsg("");
      setRecordingSample(false);
      setSampleLevel(0);
      setVoiceEnrollBusy?.(false);
      setVoiceErr(err?.message || "Could not access microphone for enrollment.");
    }
  };

  const handleSaveVoiceProfile = async (mode = "replace") => {
    setVoiceErr("");
    try {
      const res = await completeVoiceEnrollment(mode);
      setVoiceProfile(res.voice);
      setVoiceMsg(res.detail || "Voice profile saved.");
    } catch (err) {
      setVoiceErr(err.message || "Could not save voice profile.");
    }
  };

  const handleResetVoice = async () => {
    setVoiceErr("");
    setArmResetVoice(false);
    try {
      const res = await resetVoiceProfile();
      setVoiceProfile(res.voice);
      setVoiceMsg(res.detail || "Voice profile cleared.");
    } catch (err) {
      setVoiceErr(err.message || "Could not reset voice profile.");
    }
  };

  const handleToggleSpeakerGuard = async () => {
    const next = !(voiceProfile?.guard_enabled ?? true);
    try {
      const res = await updateVoiceGuardSettings({ guardEnabled: next, threshold: voiceThreshold });
      setVoiceProfile(res.voice);
      setVoiceMsg(next ? "Owner voice verification enabled." : "Owner voice verification paused.");
    } catch (err) {
      setVoiceErr(err.message);
    }
  };

  const handleSaveThreshold = async (val) => {
    setVoiceThreshold(val);
    try {
      const res = await updateVoiceGuardSettings({ threshold: val });
      setVoiceProfile(res.voice);
    } catch {
      // Ignore transient errors
    }
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[1200] flex items-center justify-center bg-[#030b0d]/85 px-6 py-8 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="px px-panel crt-on flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden p-[2px] shadow-[0_24px_90px_rgba(0,0,0,0.65)]"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex shrink-0 items-center justify-between border-b border-dashed border-[#1d4a48] px-5 py-4">
          <div>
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
              <Settings2 className="h-4 w-4 text-[#78ffe2]" />
              <h2 className="font-display text-lg font-black uppercase tracking-[0.1em] text-[#e8fffa]">
                Voice Lab
              </h2>
            </div>
            <p className="mt-1.5 text-[11px] text-[#8ab8b0]">
              Speech synthesis, STT model, microphone diagnostics, and speaker verification.
              Press <span className="text-[#78ffe2]">Esc</span> or click outside to return.
            </p>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="px px-btn p-2 text-[#b4d8d1]"
            aria-label="Close voice settings"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="grid gap-5 p-5 lg:grid-cols-[1.15fr_0.85fr]">
            <section className="space-y-5">
              {/* Speech Output */}
              <div className="px px-card p-4">
                <div className="mb-3 flex items-center gap-2.5 border-b border-dashed border-[#12302e] pb-2">
                  <Volume2 className="h-3.5 w-3.5 text-[#78ffe2]" />
                  <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                    Speech Output
                  </h3>
                </div>

                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-3 border-b border-dashed border-[#12302e] pb-2.5">
                    <div>
                      <div className="text-xs text-[#e8fffa]">Voice Output</div>
                      <div className="text-[11px] text-[#8ab8b0]">Speak VORTEX replies and announcements aloud</div>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={String(voiceEnabled)}
                      onClick={() => setVoiceEnabled(!voiceEnabled)}
                      className="px px-switch shrink-0"
                    />
                  </div>

                  <div className="flex items-center justify-between gap-3 pb-1">
                    <div>
                      <div className="text-xs text-[#e8fffa]">Auto-Speak Replies</div>
                      <div className="text-[11px] text-[#8ab8b0]">Read streamed sentences live as responses arrive</div>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={String(autoSpeakReplies)}
                      onClick={() => setAutoSpeakReplies(!autoSpeakReplies)}
                      className="px px-switch shrink-0"
                    />
                  </div>
                </div>

                <div className="mt-3 grid gap-3 border-t border-dashed border-[#12302e] pt-3 md:grid-cols-2">
                  <label className="space-y-1.5">
                    <span className="text-[11px] uppercase tracking-[0.08em] text-[#8ab8b0]">Voice</span>
                    <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-2.5 py-2">
                      <select
                        value={selectedVoiceURI}
                        onChange={(event) => setSelectedVoiceURI(event.target.value)}
                        disabled={!speechSupported}
                        className="w-full bg-[#030c0d] text-xs text-[#e8fffa] outline-none"
                      >
                        <option value="">System preferred voice</option>
                        {speechSupported &&
                          window.speechSynthesis?.getVoices().map((voice) => (
                            <option key={voice.voiceURI} value={voice.voiceURI}>
                              {voice.name} ({voice.lang})
                            </option>
                          ))}
                      </select>
                    </div>
                  </label>

                  <label className="space-y-1.5">
                    <span className="text-[11px] uppercase tracking-[0.08em] text-[#8ab8b0]">
                      Recognition language
                    </span>
                    <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-2.5 py-2">
                      <select
                        value={speechLanguage}
                        onChange={(event) => setSpeechLanguage(event.target.value)}
                        className="w-full bg-[#030c0d] text-xs text-[#e8fffa] outline-none"
                      >
                        <option value="hinglish">Hinglish (English + Hindi mix)</option>
                        <option value="en-IN">English (India)</option>
                        <option value="en-US">English (US)</option>
                        <option value="en-GB">English (UK)</option>
                        <option value="hi-IN">Hindi (India)</option>
                      </select>
                    </div>
                  </label>
                </div>

                <div className="mt-3 grid gap-4 md:grid-cols-2">
                  <label className="space-y-1.5">
                    <span className="text-[11px] text-[#b4d8d1]">
                      Rate: {speechRate.toFixed(1)}x
                    </span>
                    <input
                      type="range"
                      min="0.7"
                      max="1.3"
                      step="0.1"
                      value={speechRate}
                      onChange={(event) => setSpeechRate(Number(event.target.value))}
                      className="px-slider"
                    />
                  </label>

                  <label className="space-y-1.5">
                    <span className="text-[11px] text-[#b4d8d1]">
                      Pitch: {speechPitch.toFixed(1)}
                    </span>
                    <input
                      type="range"
                      min="0.7"
                      max="1.3"
                      step="0.1"
                      value={speechPitch}
                      onChange={(event) => setSpeechPitch(Number(event.target.value))}
                      className="px-slider"
                    />
                  </label>
                </div>
              </div>

              {/* Speech Input */}
              <div className="px px-card p-4">
                <div className="mb-3 flex items-center gap-2.5 border-b border-dashed border-[#12302e] pb-2">
                  <Mic className="h-3.5 w-3.5 text-[#78ffe2]" />
                  <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                    Speech Input
                  </h3>
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                  <label className="space-y-1.5">
                    <span className="text-[11px] uppercase tracking-[0.08em] text-[#8ab8b0]">
                      Preferred microphone
                    </span>
                    <div style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }} className="px px-2.5 py-2">
                      <select
                        value={selectedInputDeviceId}
                        onChange={(event) => setSelectedInputDeviceId(event.target.value)}
                        className="w-full bg-[#030c0d] text-xs text-[#e8fffa] outline-none"
                      >
                        <option value="">System default microphone</option>
                        {inputDevices.map((device) => (
                          <option key={device.deviceId} value={device.deviceId}>
                            {device.label || "Unnamed microphone"}
                          </option>
                        ))}
                      </select>
                    </div>
                  </label>

                  <div className="space-y-1.5">
                    <span className="text-[11px] uppercase tracking-[0.08em] text-[#8ab8b0]">
                      Pipeline
                    </span>
                    <div
                      style={{ "--bc": "#1d4a48", "--fill": "#030c0d" }}
                      className="px px-3 py-2 text-[11px] text-[#b4d8d1]"
                    >
                      faster-whisper + Resemblyzer
                    </div>
                  </div>
                </div>
              </div>

              {/* Always-On Mic Sentinel & Voice ID */}
              <div className="px px-card-hot p-4">
                <div className="mb-3 flex items-center justify-between border-b border-dashed border-[#12302e] pb-2">
                  <div className="flex items-center gap-2">
                    <Radio className="h-3.5 w-3.5 text-[#78ffe2]" />
                    <h3 className="text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                      Selective Mic & Voice ID
                    </h3>
                  </div>
                  <span className="text-[11px] text-[#78ffe2]">
                    {voiceProfile?.has_voiceprint
                      ? `${voiceProfile.profile_source} (${voiceProfile.template_count})`
                      : "No voiceprint"}
                  </span>
                </div>

                {micStatus?.muted ||
                (typeof micStatus?.volume_percent === "number" && micStatus.volume_percent <= 5) ? (
                  <div
                    style={{ "--bc": "#ffd480", "--fill": "rgba(32, 24, 10, 0.94)" }}
                    className="px mb-3 flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs text-[#ffe8b3]"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="font-bold text-[#ffd480]">
                        Windows Microphone{" "}
                        {micStatus?.muted
                          ? "is MUTED"
                          : `Gain Too Low (${micStatus?.volume_percent}%)`}
                      </div>
                      <div className="mt-0.5 text-[11px] text-[#ffe8b3]/85">
                        Zero audio reaching VORTEX ({micStatus?.volume_percent ?? "--"}% gain). Unmute or check your mic&apos;s switch.
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={unmutingMic}
                      onClick={handleUnmuteMic}
                      className="px px-btn px-btn-primary shrink-0 px-3 py-1.5 text-[11px]"
                    >
                      {unmutingMic ? "Unmuting..." : "Unmute Windows Mic"}
                    </button>
                  </div>
                ) : null}

                {recordingSample ? (
                  <div style={{ "--bc": "#78ffe2", "--fill": "#030c0d" }} className="px mb-3 px-3.5 py-2.5">
                    <div className="mb-1.5 flex items-center justify-between text-[11px] text-[#78ffe2]">
                      <span>Live Mic Input</span>
                      <span>{sampleLevel}%</span>
                    </div>
                    <LedMeter value={sampleLevel} segments={20} tone="accent" />
                  </div>
                ) : null}

                {voiceMsg ? (
                  <div
                    style={{ "--bc": "#78ffe2", "--fill": "#0a2a28" }}
                    className="px mb-3 px-3.5 py-2 text-xs text-[#e8fffa]"
                  >
                    {voiceMsg}
                  </div>
                ) : null}
                {voiceErr ? (
                  <div
                    style={{ "--bc": "#ffb4a8", "--fill": "#281110" }}
                    className="px mb-3 px-3.5 py-2 text-xs text-[#ffb4a8]"
                  >
                    {voiceErr}
                  </div>
                ) : null}

                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-3 border-b border-dashed border-[#12302e] pb-2.5">
                    <div>
                      <div className="text-xs text-[#e8fffa]">Always-Active Mic Sentinel</div>
                      <div className="text-[11px] text-[#8ab8b0]">
                        {micStatus?.muted
                          ? "Paused — Windows microphone muted"
                          : alwaysOnMic
                            ? "Listening 24/7 hands-free"
                            : "Mic sentinel paused"}
                      </div>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={String(alwaysOnMic)}
                      onClick={() => setAlwaysOnMic(!alwaysOnMic)}
                      className="px px-switch shrink-0"
                    />
                  </div>

                  <div>
                    <div className="mb-2 flex items-center justify-between text-[11px] text-[#8ab8b0]">
                      <span className="uppercase tracking-[0.08em]">Command Identification</span>
                      <span className="text-[#78ffe2]">
                        {listenMode === "smart"
                          ? "Auto + 'Vortex'"
                          : listenMode === "strict"
                            ? "Wake Word Only"
                            : "Open Mic"}
                      </span>
                    </div>
                    <div className="grid grid-cols-3 gap-2 text-[11px]">
                      {[
                        { id: "smart", label: "Smart" },
                        { id: "strict", label: "Strict 'Vortex'" },
                        { id: "open", label: "Open Mic" },
                      ].map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => setListenMode(opt.id)}
                          className={`px px-btn px-2.5 py-2 text-center ${
                            listenMode === opt.id ? "px-btn-active" : "text-[#8ab8b0]"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="mt-3 grid gap-3 border-t border-dashed border-[#12302e] pt-3 md:grid-cols-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-xs text-[#e8fffa]">
                      <ShieldCheck className="h-3.5 w-3.5 text-[#78ffe2]" />
                      Owner Voice ID
                    </span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={String(Boolean(voiceProfile?.guard_enabled))}
                      onClick={handleToggleSpeakerGuard}
                      className="px px-switch shrink-0"
                    />
                  </div>

                  <label className="space-y-1">
                    <div className="flex justify-between text-[11px] text-[#b4d8d1]">
                      <span>Match strictness</span>
                      <span className="text-[#78ffe2]">{Math.round(voiceThreshold * 100)}%</span>
                    </div>
                    <input
                      type="range"
                      min="0.48"
                      max="0.78"
                      step="0.01"
                      value={voiceThreshold}
                      onChange={(e) => handleSaveThreshold(Number(e.target.value))}
                      className="px-slider"
                    />
                  </label>
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-dashed border-[#12302e] pt-3">
                  <button
                    type="button"
                    disabled={recordingSample}
                    onClick={recordVoiceEnrollSample}
                    className="px px-btn px-btn-primary px-3.5 py-2 text-[11px]"
                  >
                    {recordingSample
                      ? "Recording 3s..."
                      : `Record 3s Sample (${voiceProfile?.staging_count || 0})`}
                  </button>
                  {(voiceProfile?.staging_count || 0) > 0 ? (
                    <>
                      <button
                        type="button"
                        onClick={() => handleSaveVoiceProfile("replace")}
                        className="px px-btn px-btn-active px-3 py-2 text-[11px]"
                      >
                        Save Profile
                      </button>
                      <button
                        type="button"
                        onClick={() => handleSaveVoiceProfile("append")}
                        className="px px-btn px-3 py-2 text-[11px] text-[#b4d8d1]"
                      >
                        Append
                      </button>
                    </>
                  ) : null}
                  {voiceProfile?.has_voiceprint ? (
                    <button
                      type="button"
                      onClick={() => {
                        if (armResetVoice) handleResetVoice();
                        else setArmResetVoice(true);
                      }}
                      className={`px px-btn ml-auto inline-flex items-center gap-1 px-3 py-2 text-[11px] ${
                        armResetVoice ? "px-btn-danger-hot" : "px-btn-danger"
                      }`}
                    >
                      <Trash2 className="h-3 w-3" />
                      {armResetVoice ? "Confirm" : "Clear"}
                    </button>
                  ) : null}
                </div>
              </div>
            </section>

            {/* Right Diagnostics Column */}
            <aside className="space-y-5">
              <div className="px px-card p-4">
                <h3 className="border-b border-dashed border-[#12302e] pb-2 text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                  Device Diagnostics
                </h3>
                <div className="mt-2 divide-y divide-dashed divide-[#12302e] text-xs text-[#b4d8d1]">
                  <div className="flex items-center justify-between py-2.5">
                    <span>Input devices</span>
                    <span className="text-[#e8fffa]">{inputDevices.length}</span>
                  </div>
                  <div className="flex items-center justify-between py-2.5">
                    <span>Windows mic state</span>
                    <span className={micStatus?.muted ? "font-bold text-[#ffd480]" : "text-[#78ffe2]"}>
                      {micStatus?.supported
                        ? micStatus.muted
                          ? `MUTED (${micStatus.volume_percent ?? "--"}%)`
                          : `Live (${micStatus.volume_percent ?? "--"}%)`
                        : "System default"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between py-2.5">
                    <span>Output devices</span>
                    <span className="text-[#e8fffa]">{outputDevices.length}</span>
                  </div>
                  <div className="flex items-center justify-between py-2.5">
                    <span>Speech synthesis</span>
                    <span className="text-[#78ffe2]">{speechSupported ? "Ready" : "Unavailable"}</span>
                  </div>
                  <div className="flex items-center justify-between py-2.5">
                    <span>Speech recognition</span>
                    <span className="text-[#e8fffa]">
                      {sttSupported ? (alwaysOnMic ? "Listening 24/7" : "Paused") : "Unavailable"}
                    </span>
                  </div>
                </div>

                <div className="mt-4 flex flex-col gap-2">
                  <button
                    type="button"
                    onClick={refreshAudioDevices}
                    className="px px-btn inline-flex items-center justify-center gap-2 px-4 py-2.5 text-[11px] text-[#78ffe2]"
                  >
                    <RefreshCcw className="h-3.5 w-3.5" />
                    Refresh devices
                  </button>

                  <button
                    type="button"
                    onClick={onOpenSoundSettings}
                    className="px px-btn inline-flex items-center justify-center px-4 py-2.5 text-[11px] text-[#b4d8d1]"
                  >
                    System sound settings
                  </button>
                </div>
              </div>

              <div className="px px-card p-4">
                <h3 className="border-b border-dashed border-[#12302e] pb-2 text-xs font-bold uppercase tracking-[0.1em] text-[#e8fffa]">
                  Audio Architecture
                </h3>
                <ul className="mt-3 space-y-2 text-[11.5px] leading-5 text-[#8ab8b0]">
                  <li className="flex items-start gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 bg-[#78ffe2]" />
                    <span>Streaming TTS reads sentences as responses generate, with voice barge-in interruption.</span>
                  </li>
                  <li className="flex items-start gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 bg-[#78ffe2]" />
                    <span>Passive speech routes locally through faster-whisper and Resemblyzer verification.</span>
                  </li>
                  <li className="flex items-start gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 bg-[#78ffe2]" />
                    <span>Smart Mode accepts direct laptop commands automatically while ignoring casual chat.</span>
                  </li>
                </ul>
              </div>
            </aside>
          </div>
        </div>
      </div>
    </div>
  );
}
