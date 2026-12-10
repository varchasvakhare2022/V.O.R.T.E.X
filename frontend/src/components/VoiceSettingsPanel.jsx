import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Mic, Radio, RefreshCcw, Settings2, ShieldCheck, Trash2, Volume2, X } from "lucide-react";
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
  const wavRecorderRef = useRef(null);
  const sampleTimerRef = useRef(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const setVoiceEnrollBusyRef = useRef(setVoiceEnrollBusy);
  setVoiceEnrollBusyRef.current = setVoiceEnrollBusy;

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
          "Your Windows microphone is MUTED. Click 'Unmute Windows Mic' above or turn off your headset/mic hardware mute switch, then record again.",
        );
        return;
      }

      setVoiceMsg("Preparing microphone...");
      // Allow always-on mic hook to release active stream cleanly first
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
      className="fixed inset-0 z-[1200] flex items-center justify-center bg-slate-950/70 px-6 py-8 backdrop-blur-md"
      onClick={onClose}
    >
      <div
        className="max-h-[88vh] w-full max-w-4xl overflow-hidden rounded-2xl border border-cyan-400/20 bg-[linear-gradient(180deg,rgba(12,17,40,0.96),rgba(9,13,32,0.92))] shadow-[0_32px_120px_rgba(0,0,0,0.45)]"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-white/10 px-6 py-5">
          <div>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={onClose}
                className="inline-flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2 text-sm text-slate-300 transition hover:border-cyan-300/30 hover:text-cyan-100"
              >
                <ArrowLeft className="h-4 w-4" />
                Back
              </button>
              <Settings2 className="h-5 w-5 text-cyan-300" />
              <h2 className="font-['Orbitron'] text-xl font-bold uppercase tracking-[0.18em] text-white">
                Voice Settings
              </h2>
            </div>
            <p className="mt-2 text-sm text-slate-400">
              Tune speech behavior, recognition language, and device-related controls for VORTEX.
              Press <span className="text-cyan-200">Esc</span> or click outside to return.
            </p>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-white/10 bg-white/[0.03] p-2 text-slate-300 transition hover:border-cyan-300/30 hover:text-cyan-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[calc(88vh-88px)] overflow-y-auto">
          <div className="grid gap-6 p-6 lg:grid-cols-[1.15fr_0.85fr]">
          <section className="space-y-6">
            <div className="rounded-2xl border border-cyan-400/15 bg-cyan-400/[0.03] p-5">
              <div className="mb-4 flex items-center gap-3">
                <Volume2 className="h-4 w-4 text-cyan-300" />
                <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.16em] text-white">
                  Speech Output
                </h3>
              </div>

              <div className="grid gap-4 md:grid-cols-2">
                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Output state
                  </span>
                  <button
                    type="button"
                    onClick={() => setVoiceEnabled(!voiceEnabled)}
                    className={`w-full rounded-xl border px-4 py-3 text-left text-sm transition ${
                      voiceEnabled
                        ? "border-cyan-400/40 bg-cyan-400/[0.08] text-cyan-100"
                        : "border-white/10 bg-white/[0.03] text-slate-300"
                    }`}
                  >
                    {voiceEnabled ? "Voice output enabled" : "Voice output muted"}
                  </button>
                </label>

                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Auto-speak replies
                  </span>
                  <button
                    type="button"
                    onClick={() => setAutoSpeakReplies(!autoSpeakReplies)}
                    className={`w-full rounded-xl border px-4 py-3 text-left text-sm transition ${
                      autoSpeakReplies
                        ? "border-cyan-400/40 bg-cyan-400/[0.08] text-cyan-100"
                        : "border-white/10 bg-white/[0.03] text-slate-300"
                    }`}
                  >
                    {autoSpeakReplies ? "Speak every assistant reply" : "Manual voice output only"}
                  </button>
                </label>
              </div>

              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Voice
                  </span>
                  <select
                    value={selectedVoiceURI}
                    onChange={(event) => setSelectedVoiceURI(event.target.value)}
                    disabled={!speechSupported}
                    className="w-full rounded-xl border border-white/10 bg-slate-950/70 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-cyan-300/40"
                  >
                    <option value="">System preferred voice</option>
                    {speechSupported &&
                      window.speechSynthesis?.getVoices().map((voice) => (
                        <option key={voice.voiceURI} value={voice.voiceURI}>
                          {voice.name} ({voice.lang})
                        </option>
                      ))}
                  </select>
                </label>

                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Recognition language
                  </span>
                  <select
                    value={speechLanguage}
                    onChange={(event) => setSpeechLanguage(event.target.value)}
                    className="w-full rounded-xl border border-white/10 bg-slate-950/70 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-cyan-300/40"
                  >
                    <option value="hinglish">Hinglish (English + Hindi mix)</option>
                    <option value="en-IN">English (India)</option>
                    <option value="en-US">English (US)</option>
                    <option value="en-GB">English (UK)</option>
                    <option value="hi-IN">Hindi (India)</option>
                  </select>
                </label>
              </div>

              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Speech rate: {speechRate.toFixed(1)}x
                  </span>
                  <input
                    type="range"
                    min="0.7"
                    max="1.3"
                    step="0.1"
                    value={speechRate}
                    onChange={(event) => setSpeechRate(Number(event.target.value))}
                    className="w-full accent-cyan-300"
                  />
                </label>

                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Speech pitch: {speechPitch.toFixed(1)}
                  </span>
                  <input
                    type="range"
                    min="0.7"
                    max="1.3"
                    step="0.1"
                    value={speechPitch}
                    onChange={(event) => setSpeechPitch(Number(event.target.value))}
                    className="w-full accent-cyan-300"
                  />
                </label>
              </div>
            </div>

            <div className="rounded-2xl border border-violet-400/15 bg-violet-400/[0.03] p-5">
              <div className="mb-4 flex items-center gap-3">
                <Mic className="h-4 w-4 text-violet-300" />
                <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.16em] text-white">
                  Speech Input
                </h3>
              </div>

              <div className="grid gap-4 md:grid-cols-2">
                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Voice input mode
                  </span>
                  <div className="rounded-xl border border-emerald-400/30 bg-emerald-400/[0.08] px-4 py-3 text-sm text-emerald-100">
                    {sttSupported
                      ? alwaysOnMic
                        ? "Always-active hands-free command capture"
                        : "Mic paused (click Voice Active in top bar to resume)"
                      : "Mic recognition unavailable"}
                  </div>
                </label>

                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Command execution
                  </span>
                  <div className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 text-sm text-slate-300">
                    Automatic on recognized owner commands
                  </div>
                </label>
              </div>

              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Preferred microphone
                  </span>
                  <select
                    value={selectedInputDeviceId}
                    onChange={(event) => setSelectedInputDeviceId(event.target.value)}
                    className="w-full rounded-xl border border-white/10 bg-slate-950/70 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-violet-300/40"
                  >
                    <option value="">System default microphone</option>
                    {inputDevices.map((device) => (
                      <option key={device.deviceId} value={device.deviceId}>
                        {device.label || "Unnamed microphone"}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-2">
                  <span className="text-xs uppercase tracking-[0.14em] text-slate-400">
                    Speaker routing
                  </span>
                  <div className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 text-sm text-slate-300">
                    TTS currently follows the system default speaker.
                  </div>
                </label>
              </div>

              <p className="mt-4 text-sm leading-6 text-slate-400">
                VORTEX records microphone audio and uses local faster-whisper + Resemblyzer speaker verification.
              </p>
            </div>

            <div className="rounded-2xl border border-emerald-400/20 bg-emerald-400/[0.03] p-5">
              <div className="mb-4 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <Radio className="h-4 w-4 text-emerald-300" />
                  <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.16em] text-white">
                    Always-On Selective Mic & Voice ID
                  </h3>
                </div>
                <span className="text-xs text-emerald-200">
                  {voiceProfile?.has_voiceprint
                    ? `${voiceProfile.profile_source} (${voiceProfile.template_count})`
                    : "No voiceprint"}
                </span>
              </div>

              {recordingSample ? (
                <div className="mb-3 rounded-xl border border-cyan-400/25 bg-slate-950/60 px-3.5 py-2.5">
                  <div className="mb-1.5 flex items-center justify-between text-[11px] text-cyan-200">
                    <span>Live Mic Input</span>
                    <span>{sampleLevel}%</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-cyan-400 to-emerald-400 transition-all duration-100"
                      style={{ width: `${Math.max(4, sampleLevel)}%` }}
                    />
                  </div>
                </div>
              ) : null}

              {micStatus?.muted ||
              (typeof micStatus?.volume_percent === "number" && micStatus.volume_percent <= 5) ? (
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-400/40 bg-amber-500/15 px-3.5 py-2.5 text-xs text-amber-100">
                  <div className="min-w-0 flex-1">
                    <div className="font-semibold text-amber-200">
                      Windows Microphone{" "}
                      {micStatus?.muted
                        ? "is MUTED"
                        : `Gain Too Low (${micStatus?.volume_percent}%)`}
                    </div>
                    <div className="mt-0.5 text-[11px] text-amber-100/85">
                      Zero audio is reaching VORTEX ({micStatus?.volume_percent ?? "--"}% level).
                      Unmute in Windows or check your mic&apos;s physical mute switch.
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={unmutingMic}
                    onClick={handleUnmuteMic}
                    className="shrink-0 rounded-lg border border-amber-300/50 bg-amber-400/20 px-3 py-1.5 text-xs font-semibold text-amber-100 transition hover:bg-amber-400/35 disabled:opacity-50"
                  >
                    {unmutingMic ? "Unmuting..." : "Unmute Windows Mic"}
                  </button>
                </div>
              ) : null}

              {voiceMsg ? (
                <div className="mb-3 rounded-xl border border-emerald-400/25 bg-emerald-400/10 px-3.5 py-2 text-xs text-emerald-100">
                  {voiceMsg}
                </div>
              ) : null}
              {voiceErr ? (
                <div className="mb-3 rounded-xl border border-rose-400/25 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-200">
                  {voiceErr}
                </div>
              ) : null}

              <div className="space-y-3">
                <button
                  type="button"
                  onClick={() => setAlwaysOnMic(!alwaysOnMic)}
                  className={`w-full rounded-xl border px-4 py-3 text-left text-sm transition ${
                    micStatus?.muted
                      ? "border-amber-400/40 bg-amber-400/10 text-amber-100"
                      : alwaysOnMic
                        ? "border-emerald-400/45 bg-emerald-400/10 text-emerald-100"
                        : "border-white/10 bg-white/[0.03] text-slate-300"
                  }`}
                >
                  Always-Active Mic Sentinel:{" "}
                  {micStatus?.muted ? "OS MIC MUTED" : alwaysOnMic ? "LISTENING 24/7" : "PAUSED"}
                </button>

                <div className="rounded-xl border border-white/10 bg-slate-950/45 p-3">
                  <div className="mb-2 flex items-center justify-between text-xs text-slate-300">
                    <span className="uppercase tracking-[0.12em]">Command Identification Mode</span>
                    <span className="text-cyan-200">
                      {listenMode === "smart"
                        ? "Auto Commands + 'Vortex'"
                        : listenMode === "strict"
                          ? "Wake Word Only"
                          : "Open Mic"}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-xs">
                    {[
                      { id: "smart", label: "Smart Commands" },
                      { id: "strict", label: "Strict 'Vortex'" },
                      { id: "open", label: "Open Mic" },
                    ].map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setListenMode(opt.id)}
                        className={`rounded-lg border px-2.5 py-2 text-center transition ${
                          listenMode === opt.id
                            ? "border-cyan-400/60 bg-cyan-400/20 font-medium text-cyan-100"
                            : "border-white/10 text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                  <p className="mt-2 text-[11px] leading-5 text-slate-400">
                    Smart Commands executes direct commands (&ldquo;open Chrome&rdquo;, &ldquo;check RAM&rdquo;,
                    &ldquo;volume up&rdquo;) and &ldquo;Hey Vortex ...&rdquo; automatically while ignoring casual
                    chat and phone calls.
                  </p>
                </div>
              </div>

              <div className="mt-3 grid gap-3 md:grid-cols-2">
                <button
                  type="button"
                  onClick={handleToggleSpeakerGuard}
                  className={`inline-flex items-center gap-2 rounded-xl border px-4 py-3 text-left text-sm transition ${
                    voiceProfile?.guard_enabled
                      ? "border-violet-400/45 bg-violet-400/10 text-violet-100"
                      : "border-white/10 bg-white/[0.03] text-slate-300"
                  }`}
                >
                  <ShieldCheck className="h-4 w-4 shrink-0" />
                  <span>Owner Voice ID: {voiceProfile?.guard_enabled ? "ON" : "OFF"}</span>
                </button>

                <label className="space-y-1 rounded-xl border border-white/10 bg-slate-950/40 px-4 py-2.5">
                  <div className="flex justify-between text-xs text-slate-300">
                    <span>Speaker match strictness</span>
                    <span>{Math.round(voiceThreshold * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0.48"
                    max="0.78"
                    step="0.01"
                    value={voiceThreshold}
                    onChange={(e) => handleSaveThreshold(Number(e.target.value))}
                    className="w-full accent-emerald-300"
                  />
                </label>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-white/10 pt-4">
                <button
                  type="button"
                  disabled={recordingSample}
                  onClick={recordVoiceEnrollSample}
                  className="rounded-xl bg-emerald-400 px-4 py-2 text-xs font-semibold text-slate-950 transition hover:brightness-110 disabled:opacity-50"
                >
                  {recordingSample
                    ? "Recording 3s sample..."
                    : `Record 3s Voice Sample (${voiceProfile?.staging_count || 0} staged)`}
                </button>
                {(voiceProfile?.staging_count || 0) > 0 ? (
                  <>
                    <button
                      type="button"
                      onClick={() => handleSaveVoiceProfile("replace")}
                      className="rounded-xl border border-emerald-400/40 bg-emerald-400/15 px-3 py-2 text-xs text-emerald-100"
                    >
                      Save Voice Profile
                    </button>
                    <button
                      type="button"
                      onClick={() => handleSaveVoiceProfile("append")}
                      className="rounded-xl border border-cyan-400/40 bg-cyan-400/15 px-3 py-2 text-xs text-cyan-100"
                    >
                      Append Sample
                    </button>
                  </>
                ) : null}
                {voiceProfile?.has_voiceprint ? (
                  <button
                    type="button"
                    onClick={handleResetVoice}
                    className="ml-auto inline-flex items-center gap-1 rounded-xl border border-rose-400/25 px-3 py-2 text-xs text-rose-300 hover:bg-rose-500/10"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Clear Voice
                  </button>
                ) : null}
              </div>
            </div>
          </section>

          <aside className="space-y-6">
            <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-5">
              <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.16em] text-white">
                Device Diagnostics
              </h3>
              <div className="mt-4 space-y-3 text-sm text-slate-300">
                <div className="flex items-center justify-between rounded-xl border border-white/8 bg-slate-950/40 px-4 py-3">
                  <span>Input devices</span>
                  <span>{inputDevices.length}</span>
                </div>
                <div className="flex items-center justify-between rounded-xl border border-white/8 bg-slate-950/40 px-4 py-3">
                  <span>Windows mic state</span>
                  <span className={micStatus?.muted ? "font-medium text-amber-300" : "text-emerald-300"}>
                    {micStatus?.supported
                      ? micStatus.muted
                        ? `MUTED (${micStatus.volume_percent ?? "--"}%)`
                        : `Live (${micStatus.volume_percent ?? "--"}%)`
                      : "System default"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-xl border border-white/8 bg-slate-950/40 px-4 py-3">
                  <span>Output devices</span>
                  <span>{outputDevices.length}</span>
                </div>
                <div className="flex items-center justify-between rounded-xl border border-white/8 bg-slate-950/40 px-4 py-3">
                  <span>Speech synthesis</span>
                  <span>{speechSupported ? "Ready" : "Unavailable"}</span>
                </div>
                <div className="flex items-center justify-between rounded-xl border border-white/8 bg-slate-950/40 px-4 py-3">
                  <span>Speech recognition</span>
                  <span>{sttSupported ? (alwaysOnMic ? "Listening 24/7" : "Paused") : "Unavailable"}</span>
                </div>
              </div>

              <div className="mt-5 flex flex-col gap-3">
                <button
                  type="button"
                  onClick={refreshAudioDevices}
                  className="inline-flex items-center justify-center gap-2 rounded-xl border border-cyan-400/25 bg-cyan-400/[0.06] px-4 py-3 text-sm text-cyan-100 transition hover:border-cyan-300/40 hover:bg-cyan-400/[0.1]"
                >
                  <RefreshCcw className="h-4 w-4" />
                  Refresh devices
                </button>

                <button
                  type="button"
                  onClick={onOpenSoundSettings}
                  className="inline-flex items-center justify-center rounded-xl border border-violet-400/25 bg-violet-400/[0.06] px-4 py-3 text-sm text-violet-100 transition hover:border-violet-300/40 hover:bg-violet-400/[0.1]"
                >
                  Open system sound settings
                </button>
              </div>
            </div>

            <div className="rounded-2xl border border-amber-400/15 bg-amber-400/[0.03] p-5">
              <h3 className="font-['Orbitron'] text-sm uppercase tracking-[0.16em] text-white">
                Honest Notes
              </h3>
              <ul className="mt-4 space-y-3 text-sm leading-6 text-slate-400">
                <li>VORTEX can already speak replies through your speakers.</li>
                <li>VORTEX now captures microphone audio and sends it to a backend transcription model.</li>
                <li>Browser speech recognition remains only as a fallback path.</li>
                <li>Preferred microphone selection now matters for recorded audio capture.</li>
                <li>True per-speaker TTS routing is also OS-controlled with speech synthesis.</li>
                <li>The settings panel exposes the real controls and the remaining limitations honestly.</li>
              </ul>
            </div>
          </aside>
          </div>
        </div>
      </div>
    </div>
  );
}
