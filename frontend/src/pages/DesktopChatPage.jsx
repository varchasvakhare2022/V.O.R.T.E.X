import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUp,
  Cpu,
  Globe,
  Lock,
  Maximize2,
  Mic,
  MicOff,
  Minus,
  PanelLeft,
  Power,
  Radio,
  Shield,
  Sliders,
  Sparkles,
  Terminal,
  Volume2,
  VolumeX,
} from "lucide-react";
import AssistantMessageCard from "@/components/AssistantMessageCard";
import InlineNotice from "@/components/InlineNotice";
import LiveTelemetryRail from "@/components/LiveTelemetryRail";
import SecurityLockOverlay from "@/components/SecurityLockOverlay";
import SecuritySettingsPanel from "@/components/SecuritySettingsPanel";
import VoiceSettingsPanel from "@/components/VoiceSettingsPanel";
import VortexSpiralLogo from "@/components/VortexSpiralLogo";
import WorkspaceSidebar from "@/components/WorkspaceSidebar";
import { useAutoScroll } from "@/hooks/useAutoScroll";
import { useAlwaysOnMic } from "@/hooks/useAlwaysOnMic";
import {
  addNote,
  deleteNote,
  fetchNotes,
  fetchSystemTelemetry,
  transcribeAudio,
} from "@/services/chatService";
import { fetchSecurityStatus, lockLaptopNow } from "@/services/securityService";
import { useChatStore } from "@/store/chatStore";

const CAPABILITY_CARDS = [
  {
    icon: Terminal,
    title: "App & Windows Control",
    desc: "Launch apps, adjust volume or brightness, inspect active windows, or take screenshots.",
    prompt: "Check battery & RAM",
  },
  {
    icon: Globe,
    title: "Live Web & Research",
    desc: "Real-time search, Wikipedia synthesis, deep URL reading, and live market quotes.",
    prompt: "What is the price of Tesla stock today?",
  },
  {
    icon: Cpu,
    title: "Code & Local Files",
    desc: "Inspect project files, read documentation, debug code, and explain architectures.",
    prompt: "Inspect project context",
  },
  {
    icon: Sparkles,
    title: "Memory & Bilingual Voice",
    desc: "Remember personal notes semantically and talk naturally in English, Hindi, or Hinglish.",
    prompt: "Show my notes",
  },
];

const QUICK_CHIPS = [
  { label: "Check Battery & RAM", prompt: "Check battery and RAM", runNow: true },
  { label: "What's on screen?", prompt: "What is on my screen?", runNow: true },
  { label: "Open Chrome", prompt: "Open Chrome", runNow: true },
  { label: "Inspect Repo", prompt: "Inspect project context", runNow: true },
  { label: "Search Web", prompt: "Search the web for ", runNow: false },
  { label: "Remember Note", prompt: "Remember that ", runNow: false },
];

function getSpeechRecognition() {
  if (typeof window === "undefined") return null;
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function resolveSpeechLanguage(language) {
  if (language === "hinglish") return "en-IN";
  return language || "en-IN";
}

function getPreferredAudioMimeType() {
  if (typeof window === "undefined" || typeof MediaRecorder === "undefined") return "";
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
  ];
  return candidates.find((type) => MediaRecorder.isTypeSupported?.(type)) || "";
}

function describePendingAction(rawText) {
  const lowered = String(rawText || "").toLowerCase().trim();
  if (!lowered) return "";
  if (/\b(lock laptop|lock screen|lock pc|lock computer|lock vortex)\b/.test(lowered)) {
    return "Locking the laptop now.";
  }
  const openMatch = lowered.match(/\b(?:open|launch|start)\s+([a-z0-9 ]{2,24})/);
  if (openMatch && !lowered.includes("how to")) {
    return `Opening ${openMatch[1].trim()}.`;
  }
  const closeMatch = lowered.match(/\b(?:close|quit|kill)\s+([a-z0-9 ]{2,24})/);
  if (closeMatch) {
    return `Closing ${closeMatch[1].trim()}.`;
  }
  if (lowered.includes("mute") || lowered.includes("unmute")) {
    return "Toggling system audio mute.";
  }
  if (lowered.includes("volume") && (lowered.includes("up") || lowered.includes("increase") || lowered.includes("louder"))) {
    return "Increasing system volume.";
  }
  if (lowered.includes("volume") && (lowered.includes("down") || lowered.includes("decrease") || lowered.includes("lower"))) {
    return "Decreasing system volume.";
  }
  if (lowered.includes("brightness")) {
    return "Adjusting screen brightness.";
  }
  if (lowered.includes("play music") || lowered.includes("pause music") || lowered.includes("play media") || lowered.includes("pause media")) {
    return "Toggling media playback.";
  }
  if (lowered.includes("next track") || lowered.includes("next song")) {
    return "Skipping to the next track.";
  }
  if (lowered.includes("battery") || lowered.includes("ram") || lowered.includes("system health") || lowered.includes("disk")) {
    return "Checking live system telemetry.";
  }
  if (lowered.includes("screen") || lowered.includes("screenshot") || lowered.includes("active window")) {
    return "Observing your current screen.";
  }
  if (lowered.includes("deep research") || lowered.includes("search ")) {
    return "Searching for live information.";
  }
  if (lowered.startsWith("remember ") || lowered.startsWith("note that")) {
    return "Saving that to your memory.";
  }
  if (lowered.includes("inspect project") || lowered.startsWith("read ")) {
    return "Reading workspace files.";
  }
  return "";
}

export default function DesktopChatPage() {
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [commandInput, setCommandInput] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [securityPanelOpen, setSecurityPanelOpen] = useState(false);
  const [security, setSecurity] = useState(null);
  const [securityError, setSecurityError] = useState("");
  const [telemetry, setTelemetry] = useState({});
  const [notes, setNotes] = useState([]);

  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [autoSpeakReplies, setAutoSpeakReplies] = useState(true);
  const [autoSendVoice, setAutoSendVoice] = useState(false);
  const [alwaysOnMic, setAlwaysOnMic] = useState(true);
  const [requireWakeWord, setRequireWakeWord] = useState(true);
  const [voiceEnrollBusy, setVoiceEnrollBusy] = useState(false);
  const [sentinelStatus, setSentinelStatus] = useState({ state: "standby", label: "Sentinel ready" });
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const [sttSupported, setSttSupported] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState("Voice ready");
  const [voices, setVoices] = useState([]);
  const [selectedVoiceURI, setSelectedVoiceURI] = useState("");
  const [speechRate, setSpeechRate] = useState(1);
  const [speechPitch, setSpeechPitch] = useState(1);
  const [speechLanguage, setSpeechLanguage] = useState("hinglish");
  const [inputDevices, setInputDevices] = useState([]);
  const [outputDevices, setOutputDevices] = useState([]);
  const [selectedInputDeviceId, setSelectedInputDeviceId] = useState("");

  const prevLockedRef = useRef(true);
  const lastSpokenMessageIdRef = useRef(null);
  const lastSecurityEventIdRef = useRef(0);
  const ttsCooldownUntilRef = useRef(0);
  const transcriptRef = useRef(null);
  const composerRef = useRef(null);
  const recognitionRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const audioChunksRef = useRef([]);

  const {
    sessions,
    activeSessionId,
    messagesBySession,
    latestLiveReply,
    isHydrating,
    isLoadingMessages,
    isSending,
    typingSessionId,
    error,
    connectionLabel,
    globalSearchQuery,
    hydrateSessions,
    selectSession,
    createSession,
    deleteSession,
    clearUnpinnedSessions,
    sendCurrentMessage,
    retryMessage,
    clearError,
    setGlobalSearchQuery,
  } = useChatStore();

  const activeSession = useMemo(
    () => sessions.find((item) => item.id === activeSessionId) || sessions[0] || null,
    [sessions, activeSessionId],
  );

  const activeMessages = activeSession ? messagesBySession[activeSession.id] || [] : [];
  const showThinking = typingSessionId === activeSessionId || isSending;
  const isSecurityLocked = Boolean(security?.locked ?? true);

  const filteredMessages = useMemo(() => {
    const query = globalSearchQuery.trim().toLowerCase();
    if (!query) return activeMessages;
    return activeMessages.filter((message) => message.content.toLowerCase().includes(query));
  }, [activeMessages, globalSearchQuery]);

  useAutoScroll(transcriptRef, `${filteredMessages.length}-${showThinking}`);

  const refreshNotes = useCallback(async () => {
    try {
      const list = await fetchNotes();
      setNotes(list);
    } catch {
      // Ignore while locked or offline
    }
  }, []);

  const refreshTelemetry = useCallback(async () => {
    try {
      const data = await fetchSystemTelemetry();
      setTelemetry(data);
    } catch {
      // Ignore telemetry fetch failures
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const saved = window.localStorage.getItem("vortex-voice-settings");
    if (!saved) return undefined;
    try {
      const parsed = JSON.parse(saved);
      setVoiceEnabled(parsed.voiceEnabled ?? true);
      setAutoSpeakReplies(parsed.autoSpeakReplies ?? true);
      setAutoSendVoice(parsed.autoSendVoice ?? false);
      setAlwaysOnMic(parsed.alwaysOnMic ?? true);
      setRequireWakeWord(parsed.requireWakeWord ?? true);
      setSelectedVoiceURI(parsed.selectedVoiceURI ?? "");
      setSpeechRate(parsed.speechRate ?? 1);
      setSpeechPitch(parsed.speechPitch ?? 1);
      setSpeechLanguage(parsed.speechLanguage ?? "hinglish");
      setSelectedInputDeviceId(parsed.selectedInputDeviceId ?? "");
    } catch {
      // Ignore malformed settings
    }
    return undefined;
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(
      "vortex-voice-settings",
      JSON.stringify({
        voiceEnabled,
        autoSpeakReplies,
        autoSendVoice,
        alwaysOnMic,
        requireWakeWord,
        selectedVoiceURI,
        speechRate,
        speechPitch,
        speechLanguage,
        selectedInputDeviceId,
      }),
    );
  }, [
    voiceEnabled,
    autoSpeakReplies,
    autoSendVoice,
    alwaysOnMic,
    requireWakeWord,
    selectedVoiceURI,
    speechRate,
    speechPitch,
    speechLanguage,
    selectedInputDeviceId,
  ]);

  useEffect(() => {
    hydrateSessions();
  }, [hydrateSessions]);

  useEffect(() => {
    let active = true;
    let timerId = null;

    const unsubscribe = window.vortexDesktop?.onLockStatePush?.((payload) => {
      if (!active || !payload?.security) return;
      setSecurity(payload.security);
      setSecurityError("");
    });

    const pollSecurity = async () => {
      let nextDelay = 1200;
      try {
        const status = await fetchSecurityStatus();
        if (!active) return;
        setSecurity(status);
        setSecurityError("");

        const lockedNow = Boolean(status?.locked);
        if (lockedNow !== prevLockedRef.current) {
          prevLockedRef.current = lockedNow;
          window.vortexDesktop?.syncLockState?.(lockedNow);
          if (!lockedNow) {
            hydrateSessions();
            refreshNotes();
            refreshTelemetry();
          } else if (typeof window !== "undefined") {
            if (!status?.event?.speech) {
              window.speechSynthesis?.cancel();
            }
            setSettingsOpen(false);
            setSecurityPanelOpen(false);
          }
        }

        const absentCountdown =
          status?.seconds_until_lock !== null &&
          status?.seconds_until_lock !== undefined &&
          status.seconds_until_lock < (status?.config?.absence_lock_seconds ?? 8) - 1;
        nextDelay = lockedNow || status?.enrolling || absentCountdown ? 550 : 1400;
      } catch (err) {
        if (active) {
          setSecurityError(err.message || "Waiting for security service...");
          nextDelay = 1000;
        }
      }
      if (active) {
        timerId = setTimeout(pollSecurity, nextDelay);
      }
    };

    pollSecurity();
    return () => {
      active = false;
      if (timerId) clearTimeout(timerId);
      unsubscribe?.();
    };
  }, [hydrateSessions, refreshNotes, refreshTelemetry]);

  useEffect(() => {
    if (isSecurityLocked) return undefined;
    refreshNotes();
    refreshTelemetry();
    const timer = setInterval(refreshTelemetry, 10000);
    return () => clearInterval(timer);
  }, [isSecurityLocked, refreshNotes, refreshTelemetry]);

  const refreshAudioDevices = async () => {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.enumerateDevices) {
      setVoiceStatus("Device API unavailable");
      return;
    }
    try {
      try {
        await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch {
        // Ignore denied labels
      }
      const devices = await navigator.mediaDevices.enumerateDevices();
      setInputDevices(devices.filter((d) => d.kind === "audioinput"));
      setOutputDevices(devices.filter((d) => d.kind === "audiooutput"));
    } catch {
      setVoiceStatus("Unable to read devices");
    }
  };

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    setSpeechSupported(typeof window.speechSynthesis !== "undefined");
    setSttSupported(
      typeof navigator !== "undefined" &&
        Boolean(navigator.mediaDevices?.getUserMedia) &&
        typeof MediaRecorder !== "undefined",
    );
    if (!window.speechSynthesis) return undefined;

    const updateVoices = () => setVoices(window.speechSynthesis.getVoices());
    updateVoices();
    window.speechSynthesis.addEventListener?.("voiceschanged", updateVoices);
    refreshAudioDevices();
    return () => {
      window.speechSynthesis?.removeEventListener?.("voiceschanged", updateVoices);
    };
  }, []);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop?.();
      mediaRecorderRef.current?.stop?.();
      mediaStreamRef.current?.getTracks?.().forEach((track) => track.stop());
      if (typeof window !== "undefined") {
        window.speechSynthesis?.cancel();
      }
    };
  }, []);

  const speakText = useCallback(
    (text, { interrupt = true } = {}) => {
      if (!speechSupported || !text || typeof window === "undefined" || !window.speechSynthesis) return;
      const utterance = new SpeechSynthesisUtterance(text);
      const preferredVoice =
        voices.find((voice) => voice.voiceURI === selectedVoiceURI) ||
        voices.find((voice) => /en-in|india/i.test(`${voice.lang} ${voice.name}`)) ||
        voices.find((voice) => /en/i.test(voice.lang)) ||
        null;
      if (preferredVoice) {
        utterance.voice = preferredVoice;
        utterance.lang = preferredVoice.lang;
      } else {
        utterance.lang = resolveSpeechLanguage(speechLanguage) || "en-US";
      }
      utterance.rate = speechRate;
      utterance.pitch = speechPitch;
      utterance.onstart = () => {
        ttsCooldownUntilRef.current = Date.now() + 15000;
        setVoiceStatus("Speaking");
      };
      utterance.onend = () => {
        ttsCooldownUntilRef.current = Date.now() + 750;
        setVoiceStatus("Voice ready");
      };
      utterance.onerror = () => {
        ttsCooldownUntilRef.current = Date.now() + 500;
        setVoiceStatus("Voice unavailable");
      };

      ttsCooldownUntilRef.current = Date.now() + 15000;
      if (interrupt) {
        window.speechSynthesis.cancel();
      }
      window.speechSynthesis.speak(utterance);
    },
    [speechSupported, voices, selectedVoiceURI, speechLanguage, speechRate, speechPitch],
  );

  const sendPrompt = useCallback(
    async (textToSend) => {
      const trimmed = String(textToSend || "").trim();
      if (!trimmed || isSending) return;
      const preAnnouncement = describePendingAction(trimmed);
      if (preAnnouncement && voiceEnabled) {
        speakText(preAnnouncement, { interrupt: true });
      }
      await sendCurrentMessage(trimmed);
      refreshNotes();
    },
    [isSending, voiceEnabled, speakText, sendCurrentMessage, refreshNotes],
  );

  useAlwaysOnMic({
    enabled: alwaysOnMic && !isSecurityLocked && !listening && !transcribing && !voiceEnrollBusy && !isSending,
    deviceId: selectedInputDeviceId,
    language: speechLanguage,
    requireWakeWord,
    ttsCooldownUntilRef,
    onStatus: setSentinelStatus,
    onWakeOnly: (res) => {
      setSentinelStatus({
        state: "followup",
        label: `Listening window (${Math.ceil(res.followup_seconds_remaining || 12)}s)`,
      });
      if (voiceEnabled) {
        speakText("Yes, listening.", { interrupt: true });
      }
    },
    onSleep: () => {
      setSentinelStatus({ state: "standby", label: "Sentinel standby ('Vortex')" });
      if (voiceEnabled) {
        speakText("Okay, standing by.", { interrupt: true });
      }
    },
    onCommand: (cmd, res) => {
      setSentinelStatus({
        state: "accepted",
        label: `Executed (${res.reason}): "${cmd}"`,
      });
      sendPrompt(cmd);
    },
  });

  useEffect(() => {
    if (!voiceEnabled || !security?.event?.id) return;
    if (security.event.id <= lastSecurityEventIdRef.current) return;
    lastSecurityEventIdRef.current = security.event.id;
    if (security.event.speech) {
      speakText(security.event.speech, { interrupt: true });
    }
  }, [voiceEnabled, security?.event?.id, security?.event?.speech, speakText]);

  useEffect(() => {
    if (isSecurityLocked) return;
    if (!voiceEnabled || !autoSpeakReplies || !latestLiveReply?.id || !latestLiveReply?.content) return;
    if (lastSpokenMessageIdRef.current === latestLiveReply.id) return;
    lastSpokenMessageIdRef.current = latestLiveReply.id;
    speakText(latestLiveReply.content, { interrupt: false });
  }, [isSecurityLocked, voiceEnabled, autoSpeakReplies, latestLiveReply, speakText]);

  const submit = async () => {
    const trimmed = commandInput.trim();
    if (!trimmed || isSending) return;
    setCommandInput("");
    await sendPrompt(trimmed);
  };

  const toggleVoiceOutput = () => {
    if (!speechSupported) {
      setVoiceStatus("Speaker not supported");
      return;
    }
    setVoiceEnabled((current) => {
      const next = !current;
      if (!next && typeof window !== "undefined") {
        window.speechSynthesis?.cancel();
        setVoiceStatus("Voice muted");
      } else if (next) {
        setVoiceStatus("Voice ready");
      }
      return next;
    });
  };

  const startBrowserSpeechFallback = () => {
    const Recognition = getSpeechRecognition();
    if (!Recognition) {
      setVoiceStatus("Mic not supported");
      return;
    }
    if (listening) {
      recognitionRef.current?.stop?.();
      return;
    }

    const recognition = new Recognition();
    recognition.lang = resolveSpeechLanguage(speechLanguage);
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;
    recognitionRef.current = recognition;
    let latestTranscript = "";

    setListening(true);
    setVoiceStatus("Listening");

    recognition.onresult = (event) => {
      let transcriptText = "";
      for (let idx = event.resultIndex; idx < event.results.length; idx += 1) {
        transcriptText += event.results[idx][0].transcript;
      }
      latestTranscript = transcriptText.trim();
      setCommandInput(latestTranscript);
    };
    recognition.onerror = () => {
      setListening(false);
      setVoiceStatus("Mic error");
    };
    recognition.onend = () => {
      setListening(false);
      setVoiceStatus("Voice ready");
      recognitionRef.current = null;
      if (autoSendVoice && latestTranscript) {
        setCommandInput("");
        sendPrompt(latestTranscript);
      }
    };
    recognition.start();
  };

  const startVoiceInput = async () => {
    if (transcribing) return;
    if (mediaRecorderRef.current && listening) {
      mediaRecorderRef.current.stop();
      return;
    }
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      startBrowserSpeechFallback();
      return;
    }

    try {
      const constraints = selectedInputDeviceId
        ? {
            audio: {
              deviceId: { exact: selectedInputDeviceId },
              channelCount: 1,
              noiseSuppression: true,
              echoCancellation: true,
            },
          }
        : {
            audio: {
              channelCount: 1,
              noiseSuppression: true,
              echoCancellation: true,
            },
          };

      const stream = await navigator.mediaDevices.getUserMedia(constraints);
      const mimeType = getPreferredAudioMimeType();
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      mediaStreamRef.current = stream;
      mediaRecorderRef.current = recorder;
      audioChunksRef.current = [];

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          audioChunksRef.current.push(event.data);
        }
      };

      recorder.onerror = async () => {
        setListening(false);
        setVoiceStatus("Mic error");
        stream.getTracks().forEach((track) => track.stop());
        mediaRecorderRef.current = null;
        mediaStreamRef.current = null;
        await refreshAudioDevices();
      };

      recorder.onstop = async () => {
        setListening(false);
        setTranscribing(true);
        setVoiceStatus("Transcribing");

        const audioBlob = new Blob(audioChunksRef.current, {
          type: mimeType || "audio/webm",
        });

        stream.getTracks().forEach((track) => track.stop());
        mediaRecorderRef.current = null;
        mediaStreamRef.current = null;

        try {
          const result = await transcribeAudio(audioBlob, speechLanguage);
          const transcriptText = (result.text || "").trim();
          if (!transcriptText) {
            setVoiceStatus("No speech detected");
            return;
          }
          setCommandInput(transcriptText);
          setVoiceStatus(`Transcribed ${result.language || "audio"}`);
          if (autoSendVoice) {
            setCommandInput("");
            await sendPrompt(transcriptText);
          }
        } catch {
          setVoiceStatus("Backend STT failed");
          startBrowserSpeechFallback();
        } finally {
          setTranscribing(false);
          audioChunksRef.current = [];
        }
      };

      recorder.start();
      setListening(true);
      setVoiceStatus("Recording");
    } catch {
      setVoiceStatus("Mic unavailable");
      startBrowserSpeechFallback();
    }
  };

  const handleManualLock = async () => {
    try {
      const next = await lockLaptopNow("manual_lock");
      setSecurity(next);
      prevLockedRef.current = Boolean(next?.locked);
      window.vortexDesktop?.syncLockState?.(true);
    } catch {
      window.vortexDesktop?.syncLockState?.(true);
    }
  };

  const absenceWarning =
    !isSecurityLocked &&
    security?.config?.continuous_guard_enabled &&
    security?.has_enrolled_face &&
    security?.seconds_until_lock !== null &&
    security?.seconds_until_lock !== undefined &&
    security.seconds_until_lock < Math.max(2, (security.config.absence_lock_seconds || 8) - 1.5);

  return (
    <div className="relative flex h-screen w-screen flex-col overflow-hidden bg-[#030712] text-slate-100">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_top_left,rgba(34,211,238,0.11),transparent_36%),radial-gradient(circle_at_bottom_right,rgba(139,92,246,0.10),transparent_40%)]" />

      <VoiceSettingsPanel
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        speechSupported={speechSupported}
        sttSupported={sttSupported}
        voiceEnabled={voiceEnabled}
        setVoiceEnabled={setVoiceEnabled}
        autoSpeakReplies={autoSpeakReplies}
        setAutoSpeakReplies={setAutoSpeakReplies}
        autoSendVoice={autoSendVoice}
        setAutoSendVoice={setAutoSendVoice}
        alwaysOnMic={alwaysOnMic}
        setAlwaysOnMic={setAlwaysOnMic}
        requireWakeWord={requireWakeWord}
        setRequireWakeWord={setRequireWakeWord}
        setVoiceEnrollBusy={setVoiceEnrollBusy}
        transcribing={transcribing}
        selectedVoiceURI={selectedVoiceURI}
        setSelectedVoiceURI={setSelectedVoiceURI}
        speechRate={speechRate}
        setSpeechRate={setSpeechRate}
        speechPitch={speechPitch}
        setSpeechPitch={setSpeechPitch}
        speechLanguage={speechLanguage}
        setSpeechLanguage={setSpeechLanguage}
        inputDevices={inputDevices}
        outputDevices={outputDevices}
        selectedInputDeviceId={selectedInputDeviceId}
        setSelectedInputDeviceId={setSelectedInputDeviceId}
        refreshAudioDevices={refreshAudioDevices}
        onOpenSoundSettings={() => window.vortexDesktop?.openSystemSettings?.("sound")}
      />

      <SecuritySettingsPanel
        open={securityPanelOpen}
        onClose={() => setSecurityPanelOpen(false)}
        security={security}
        onSecurityUpdated={(next) => {
          setSecurity(next);
          prevLockedRef.current = Boolean(next?.locked);
          window.vortexDesktop?.syncLockState?.(Boolean(next?.locked));
        }}
      />

      {isSecurityLocked ? (
        <SecurityLockOverlay
          security={security}
          securityError={securityError}
          onSecurityUpdated={(next) => {
            setSecurity(next);
            prevLockedRef.current = Boolean(next?.locked);
            window.vortexDesktop?.syncLockState?.(Boolean(next?.locked));
          }}
          onOpenSetupAfterBypass={() => setSecurityPanelOpen(true)}
        />
      ) : null}

      {/* Top Frameless HUD Header */}
      <header className="drag-region relative z-20 flex h-14 shrink-0 items-center justify-between border-b border-white/10 bg-slate-950/80 px-4 backdrop-blur-xl">
        <div className="no-drag flex items-center gap-3">
          <button
            type="button"
            onClick={() => setSidebarOpen((v) => !v)}
            className="rounded-lg border border-white/10 bg-white/[0.03] p-2 text-slate-300 transition hover:border-cyan-400/35 hover:text-cyan-200"
            title="Toggle workspace sidebar"
          >
            <PanelLeft className="h-4 w-4" />
          </button>

          <div className="flex items-center gap-2.5">
            <VortexSpiralLogo size={28} glow={false} />
            <span className="font-['Orbitron'] text-sm font-bold tracking-[0.22em] text-cyan-300">
              VORTEX
            </span>
          </div>

          <span className="hidden rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-xs text-slate-300 sm:inline-flex">
            {activeSession?.icon} {activeSession?.title}
          </span>
        </div>

        {/* Live Status Pill */}
        <div className="hidden items-center gap-2 rounded-full border border-white/10 bg-slate-900/80 px-3.5 py-1.5 text-xs md:flex">
          <span
            className={`h-2 w-2 rounded-full ${
              absenceWarning
                ? "animate-pulse bg-amber-400 shadow-[0_0_10px_#fbbf24]"
                : "bg-cyan-400 shadow-[0_0_10px_#22d3ee]"
            }`}
          />
          <span className={absenceWarning ? "font-medium text-amber-200" : "text-slate-200"}>
            {absenceWarning
              ? `Owner away · Locking in ${Math.ceil(security.seconds_until_lock)}s`
              : security?.config?.continuous_guard_enabled && security?.has_enrolled_face
                ? `24/7 Face Guard ON (${Math.round((security?.score || 0) * 100)}%)`
                : "Face Guard Ready"}
          </span>
          <span className="text-slate-500">·</span>
          <span className="text-slate-400">{connectionLabel}</span>
        </div>

        {/* Right Controls */}
        <div className="no-drag flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setAlwaysOnMic((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs transition ${
              alwaysOnMic
                ? "border-emerald-400/35 bg-emerald-400/10 text-emerald-200 hover:bg-emerald-400/20"
                : "border-white/10 bg-white/[0.03] text-slate-400 hover:border-cyan-400/35"
            }`}
            title={
              alwaysOnMic
                ? "Always-On Selective Mic ACTIVE (Say 'Vortex' to command)"
                : "Always-On Selective Mic OFF"
            }
          >
            <Radio className={`h-3.5 w-3.5 ${alwaysOnMic ? "animate-pulse" : ""}`} />
            <span className="hidden sm:inline">{alwaysOnMic ? "Mic Guard" : "Mic Off"}</span>
          </button>

          <button
            type="button"
            onClick={toggleVoiceOutput}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-cyan-400/35 hover:text-cyan-200"
            title={voiceEnabled ? "Mute voice replies" : "Enable voice replies"}
          >
            {voiceEnabled ? <Volume2 className="h-3.5 w-3.5 text-cyan-300" /> : <VolumeX className="h-3.5 w-3.5" />}
            <span className="hidden sm:inline">{voiceEnabled ? "Voice" : "Muted"}</span>
          </button>

          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-1.5 text-xs text-slate-300 transition hover:border-cyan-400/35 hover:text-cyan-200"
            title="Voice & Audio Settings"
          >
            <Sliders className="h-3.5 w-3.5" />
            <span className="hidden lg:inline">Voice Lab</span>
          </button>

          <button
            type="button"
            onClick={() => setSecurityPanelOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-400/25 bg-cyan-400/10 px-2.5 py-1.5 text-xs text-cyan-100 transition hover:bg-cyan-400/20"
            title="Face Calibration, PIN & Startup Settings"
          >
            <Shield className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Security</span>
          </button>

          <button
            type="button"
            onClick={handleManualLock}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/30 bg-rose-500/15 px-2.5 py-1.5 text-xs text-rose-100 transition hover:bg-rose-500/25"
            title="Lock Laptop Now"
          >
            <Lock className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Lock</span>
          </button>

          <div className="ml-1 flex items-center gap-1 border-l border-white/10 pl-2">
            <button
              type="button"
              onClick={() => window.vortexDesktop?.minimizeWindow?.()}
              className="rounded-lg p-1.5 text-slate-400 transition hover:bg-white/[0.08] hover:text-white"
              title="Minimize window"
            >
              <Minus className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => window.vortexDesktop?.toggleFullscreen?.()}
              className="rounded-lg p-1.5 text-slate-400 transition hover:bg-white/[0.08] hover:text-white"
              title="Toggle fullscreen"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => window.vortexDesktop?.quitApp?.()}
              className="rounded-lg p-1.5 text-slate-400 transition hover:bg-rose-500/25 hover:text-rose-200"
              title="Quit VORTEX (unlocked only)"
            >
              <Power className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </header>

      {/* Main 3-Column Full-Screen Body */}
      <div className="relative z-10 flex min-h-0 flex-1 overflow-hidden">
        <WorkspaceSidebar
          open={sidebarOpen}
          sessions={sessions}
          activeSessionId={activeSessionId}
          searchQuery={globalSearchQuery}
          notes={notes}
          onSearchChange={setGlobalSearchQuery}
          onCreateSession={createSession}
          onSelectSession={selectSession}
          onDeleteSession={deleteSession}
          onClearRecentSessions={clearUnpinnedSessions}
          onAddNote={async (text) => {
            await addNote(text, "note");
            await refreshNotes();
          }}
          onDeleteNote={async (id) => {
            await deleteNote(id);
            await refreshNotes();
          }}
          onUsePrompt={(text) => {
            setCommandInput(text);
            composerRef.current?.focus();
          }}
        />

        {/* Center Command Canvas */}
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="px-6 pt-3">
            <InlineNotice
              message={error}
              onDismiss={clearError}
              onRetry={
                error && activeMessages.length
                  ? () => retryMessage(activeMessages[activeMessages.length - 1]?.id)
                  : null
              }
            />
          </div>

          <div ref={transcriptRef} className="min-h-0 flex-1 overflow-y-auto px-6 py-4">
            <div className="mx-auto flex w-full max-w-4xl flex-col gap-5">
              {filteredMessages.length <= 1 && !globalSearchQuery ? (
                <section className="rounded-3xl border border-white/10 bg-[linear-gradient(160deg,rgba(10,16,38,0.85),rgba(5,9,22,0.9))] p-6 shadow-[0_24px_80px_rgba(0,0,0,0.4)]">
                  <div className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
                    <div className="flex items-center gap-4">
                      <VortexSpiralLogo size={54} animated glow />
                      <div>
                        <h1 className="text-xl font-semibold tracking-tight text-white">
                          VORTEX Personal Command Center
                        </h1>
                        <p className="mt-1 text-sm text-slate-400">
                          Voice, desktop automation, live web research, local files, and continuous face security.
                        </p>
                      </div>
                    </div>
                  </div>

                  <div className="mt-5 grid gap-3 sm:grid-cols-2">
                    {CAPABILITY_CARDS.map((card) => {
                      const Icon = card.icon;
                      return (
                        <button
                          key={card.title}
                          type="button"
                          onClick={() => sendPrompt(card.prompt)}
                          className="rounded-2xl border border-white/8 bg-white/[0.03] p-4 text-left transition hover:border-cyan-400/35 hover:bg-cyan-400/[0.06]"
                        >
                          <div className="flex items-center gap-2 text-sm font-medium text-cyan-200">
                            <Icon className="h-4 w-4" />
                            <span>{card.title}</span>
                          </div>
                          <p className="mt-1.5 text-xs leading-5 text-slate-400">{card.desc}</p>
                        </button>
                      );
                    })}
                  </div>
                </section>
              ) : null}

              {isHydrating || isLoadingMessages ? (
                <div className="rounded-2xl border border-white/10 bg-white/[0.03] px-5 py-4 text-sm text-slate-400">
                  Synchronizing session history...
                </div>
              ) : (
                filteredMessages.map((message) => (
                  <AssistantMessageCard
                    key={message.id}
                    message={message}
                    onSpeak={speechSupported ? speakText : null}
                    onRetry={() => retryMessage(message.id)}
                  />
                ))
              )}

              {showThinking ? (
                <div className="inline-flex w-fit items-center gap-2.5 rounded-full border border-cyan-400/25 bg-cyan-400/10 px-4 py-2 text-xs text-cyan-200">
                  <span className="h-2 w-2 animate-ping rounded-full bg-cyan-300" />
                  <span>VORTEX processing...</span>
                </div>
              ) : null}
            </div>
          </div>

          {/* Bottom Unified Command Dock */}
          <div className="shrink-0 border-t border-white/10 bg-slate-950/75 px-6 py-4 backdrop-blur-xl">
            <div className="mx-auto w-full max-w-4xl">
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  {QUICK_CHIPS.map((chip) => (
                    <button
                      key={chip.label}
                      type="button"
                      onClick={() => {
                        if (chip.runNow) {
                          sendPrompt(chip.prompt);
                        } else {
                          setCommandInput(chip.prompt);
                          composerRef.current?.focus();
                        }
                      }}
                      className="rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-[11px] text-slate-300 transition hover:border-cyan-400/35 hover:bg-cyan-400/10 hover:text-cyan-100"
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
                {alwaysOnMic ? (
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] ${
                      sentinelStatus.state === "followup" || sentinelStatus.state === "accepted"
                        ? "border-emerald-400/40 bg-emerald-400/15 text-emerald-200"
                        : sentinelStatus.state === "filtered"
                          ? "border-amber-400/35 bg-amber-400/10 text-amber-200"
                          : "border-white/10 bg-white/[0.03] text-slate-400"
                    }`}
                  >
                    {sentinelStatus.label}
                  </span>
                ) : null}
              </div>

              <div className="flex items-end gap-2.5 rounded-2xl border border-cyan-400/25 bg-slate-900/85 p-2.5 shadow-[0_12px_40px_rgba(0,0,0,0.45)] focus-within:border-cyan-300/55">
                <textarea
                  ref={composerRef}
                  rows={1}
                  value={commandInput}
                  onChange={(e) => setCommandInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      submit();
                    }
                  }}
                  placeholder="Ask VORTEX anything — open apps, check RAM, search the web, summarize files, remember notes..."
                  lang={resolveSpeechLanguage(speechLanguage)}
                  className="max-h-36 min-h-[44px] flex-1 resize-none bg-transparent px-2.5 py-2 text-sm leading-6 text-slate-100 outline-none placeholder:text-slate-500"
                />

                <button
                  type="button"
                  onClick={startVoiceInput}
                  disabled={transcribing || (!sttSupported && !getSpeechRecognition())}
                  title={listening ? "Stop recording" : voiceStatus}
                  className={`flex h-11 items-center gap-1.5 rounded-xl border px-3 text-xs font-medium transition ${
                    listening
                      ? "animate-pulse border-rose-400/60 bg-rose-500/20 text-rose-100"
                      : "border-violet-400/30 bg-violet-400/10 text-violet-100 hover:bg-violet-400/20"
                  } disabled:opacity-40`}
                >
                  {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
                  <span className="hidden sm:inline">
                    {transcribing ? "Transcribing..." : listening ? "Stop" : "Speak"}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={submit}
                  disabled={!commandInput.trim() || isSending}
                  aria-label="Send command"
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400 to-sky-400 text-slate-950 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <ArrowUp className="h-5 w-5" />
                </button>
              </div>
            </div>
          </div>
        </main>

        <LiveTelemetryRail
          security={security}
          telemetry={telemetry}
          isThinking={showThinking}
          onOpenSecurity={() => setSecurityPanelOpen(true)}
          onLockNow={handleManualLock}
          onRunCommand={sendPrompt}
        />
      </div>
    </div>
  );
}
