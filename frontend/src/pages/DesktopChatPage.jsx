import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUp,
  Cpu,
  Globe,
  Lock,
  Maximize2,
  Minus,
  MousePointerClick,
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
import LiveWaveformBars from "@/components/LiveWaveformBars";
import SecurityLockOverlay from "@/components/SecurityLockOverlay";
import SecuritySettingsPanel from "@/components/SecuritySettingsPanel";
import VoiceSettingsPanel from "@/components/VoiceSettingsPanel";
import VortexCoreCanvas from "@/components/VortexCoreCanvas";
import VortexSpiralLogo from "@/components/VortexSpiralLogo";
import WorkspaceSidebar from "@/components/WorkspaceSidebar";
import { vortexCues } from "@/utils/vortexAudio";
import { useAutoScroll } from "@/hooks/useAutoScroll";
import { useAlwaysOnMic } from "@/hooks/useAlwaysOnMic";
import {
  addNote,
  deleteNote,
  fetchNotes,
  fetchProactiveEvents,
  fetchSystemTelemetry,
} from "@/services/chatService";
import { fetchSecurityStatus, lockLaptopNow } from "@/services/securityService";
import { useChatStore } from "@/store/chatStore";

const CAPABILITY_CARDS = [
  {
    icon: MousePointerClick,
    title: "Open, Close, Click & Type",
    desc: "Control Windows natively — open/close any app, click buttons on screen, type text, scroll, and trigger hotkeys.",
    prompt: "List open windows",
  },
  {
    icon: Terminal,
    title: "System & Window Mastery",
    desc: "Adjust volume, brightness, or media, focus or snap windows, lock laptop, or inspect live hardware vitals.",
    prompt: "Check battery & RAM",
  },
  {
    icon: Globe,
    title: "Live Web & Research",
    desc: "Real-time search, YouTube/Google browsing, Wikipedia synthesis, deep URL reading, and live market quotes.",
    prompt: "What is the price of Tesla stock today?",
  },
  {
    icon: Sparkles,
    title: "Memory & Bilingual Voice",
    desc: "Remember personal notes semantically and talk naturally in English, Hindi, or Hinglish.",
    prompt: "Inspect project context",
  },
];

const QUICK_CHIPS = [
  { label: "What's On Screen?", prompt: "What's on my screen right now?", runNow: true },
  { label: "Focus Mode", prompt: "Start focus mode", runNow: true },
  { label: "Check Battery & RAM", prompt: "Check battery and RAM", runNow: true },
  { label: "List Windows", prompt: "List open windows", runNow: true },
  { label: "Open Settings", prompt: "Open settings", runNow: true },
  { label: "Remember Note", prompt: "Remember that ", runNow: false },
];

function cleanSpeechForTts(text) {
  return String(text || "")
    .replace(/https?:\/\/[^\s)]+/g, "the link")
    .replace(/[`*_#]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function extractCompleteSpeechChunks(slice, flushAll = false) {
  const source = String(slice || "");
  if (!source.trim()) return { chunks: [], consumed: 0 };

  const chunks = [];
  let cursor = 0;
  const splitter = /([.!?]+(?:\s+|$)|\n+)/g;
  let match;
  while ((match = splitter.exec(source)) !== null) {
    const endIdx = match.index + match[0].length;
    const candidate = source.slice(cursor, endIdx).trim();
    if (candidate.length >= 12 || flushAll) {
      chunks.push(candidate);
      cursor = endIdx;
    }
  }
  if (flushAll && cursor < source.length) {
    const tail = source.slice(cursor).trim();
    if (tail) {
      chunks.push(tail);
    }
    cursor = source.length;
  }
  return { chunks, consumed: cursor };
}

function getTimeGreeting() {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function resolveSpeechLanguage(language) {
  if (language === "hinglish") return "en-IN";
  return language || "en-IN";
}

function describePendingAction(rawText) {
  const lowered = String(rawText || "").toLowerCase().trim();
  if (!lowered) return "";
  if (/\b(lock laptop|lock screen|lock pc|lock computer|lock vortex)\b/.test(lowered)) {
    return "Locking the laptop now.";
  }
  const openMatch = lowered.match(/\b(?:open|launch|start)\s+([a-z0-9 ]{2,28})/);
  if (openMatch && !lowered.includes("how to")) {
    return `Opening ${openMatch[1].trim()}.`;
  }
  const closeMatch = lowered.match(/\b(?:close|quit|kill|exit)\s+([a-z0-9 ]{2,28})/);
  if (closeMatch) {
    return `Closing ${closeMatch[1].trim()}.`;
  }
  if (/\b(?:double[\s-]?click|right[\s-]?click|left[\s-]?click|click)\b/.test(lowered)) {
    return "Clicking on screen.";
  }
  if (/\bscroll\s+(?:down|up|left|right)\b/.test(lowered)) {
    return "Scrolling.";
  }
  if (/\b(?:type|write)\s+/.test(lowered)) {
    return "Typing that now.";
  }
  if (/\b(?:press|hit|tap)\s+[a-z0-9+\- ]+/.test(lowered) || /\b(?:new tab|close tab|switch window|alt tab|undo|redo|save file|select all)\b/.test(lowered)) {
    return "Executing shortcut.";
  }
  if (/\b(?:minimize|maximize|snap left|snap right|show desktop)\b/.test(lowered)) {
    return "Updating window layout.";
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
  const [orbPinned, setOrbPinned] = useState(false);
  const [security, setSecurity] = useState(null);
  const [securityError, setSecurityError] = useState("");
  const [telemetry, setTelemetry] = useState({});
  const [notes, setNotes] = useState([]);

  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [autoSpeakReplies, setAutoSpeakReplies] = useState(true);
  const [alwaysOnMic, setAlwaysOnMic] = useState(true);
  const [listenMode, setListenMode] = useState("smart");
  const [voiceEnrollBusy, setVoiceEnrollBusy] = useState(false);
  const [sentinelStatus, setSentinelStatus] = useState({
    state: "standby",
    label: "Always listening — say any command",
  });
  const [audioLevel, setAudioLevel] = useState(0);
  const [isSpeaking, setIsSpeaking] = useState(false);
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
  const lastProactiveIdRef = useRef(0);
  const proactiveInitializedRef = useRef(false);
  const ttsCooldownUntilRef = useRef(0);
  const ttsSafetyTimerRef = useRef(null);
  const speechStartTimerRef = useRef(null);
  const speechSeqRef = useRef(0);
  const speechQueueRef = useRef([]);
  const isSpeakingRef = useRef(false);
  const streamSpeechStateRef = useRef({ streamKey: null, offset: 0, cancelled: false });
  const [proactiveToast, setProactiveToast] = useState(null);
  const closeVoiceSettings = useCallback(() => setSettingsOpen(false), []);
  const closeSecuritySettings = useCallback(() => setSecurityPanelOpen(false), []);
  const transcriptRef = useRef(null);
  const composerRef = useRef(null);

  const {
    sessions,
    activeSessionId,
    messagesBySession,
    latestLiveReply,
    streamingReply,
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
    receiveProactiveEvent,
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
      setListenMode(parsed.listenMode ?? (parsed.requireWakeWord === false ? "open" : "smart"));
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
        listenMode,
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
    listenMode,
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
            if (voiceEnabled) vortexCues.unlock();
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
        nextDelay = lockedNow ? 320 : status?.enrolling || absentCountdown ? 550 : 1400;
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
    useEffect(() => {
    window.vortexDesktop?.syncOrbState?.({
      locked: isSecurityLocked,
      coreState,
      audioLevel,
      isSpeaking,
      alwaysOnMic,
      sentinelLabel: sentinelStatus.label,
      presenceStatus: security?.presence_status || "unknown",
      score: security?.score || 0,
      toast: proactiveToast,
    });
  }, [
    isSecurityLocked,
    coreState,
    audioLevel,
    isSpeaking,
    alwaysOnMic,
    sentinelStatus.label,
    security?.presence_status,
    security?.score,
    proactiveToast,
  ]);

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
    useEffect(() => {
    window.vortexDesktop?.syncOrbState?.({
      locked: isSecurityLocked,
      coreState,
      audioLevel,
      isSpeaking,
      alwaysOnMic,
      sentinelLabel: sentinelStatus.label,
      presenceStatus: security?.presence_status || "unknown",
      score: security?.score || 0,
      toast: proactiveToast,
    });
  }, [
    isSecurityLocked,
    coreState,
    audioLevel,
    isSpeaking,
    alwaysOnMic,
    sentinelStatus.label,
    security?.presence_status,
    security?.score,
    proactiveToast,
  ]);

  return () => clearInterval(timer);
  }, [isSecurityLocked, refreshNotes, refreshTelemetry]);

  const refreshAudioDevices = async () => {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.enumerateDevices) {
      setVoiceStatus("Device API unavailable");
      return;
    }
    try {
      let devices = await navigator.mediaDevices.enumerateDevices();
      const hasLabeledMic = devices.some((d) => d.kind === "audioinput" && d.label);
      if (!hasLabeledMic) {
        try {
          const tempStream = await navigator.mediaDevices.getUserMedia({ audio: true });
          tempStream.getTracks().forEach((t) => t.stop());
          devices = await navigator.mediaDevices.enumerateDevices();
        } catch {
          // Ignore denied labels
        }
      }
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
        typeof (window.AudioContext || window.webkitAudioContext) !== "undefined",
    );
    if (!window.speechSynthesis) return undefined;

    const updateVoices = () => setVoices(window.speechSynthesis.getVoices());
    updateVoices();
    window.speechSynthesis.addEventListener?.("voiceschanged", updateVoices);
    refreshAudioDevices();
    useEffect(() => {
    window.vortexDesktop?.syncOrbState?.({
      locked: isSecurityLocked,
      coreState,
      audioLevel,
      isSpeaking,
      alwaysOnMic,
      sentinelLabel: sentinelStatus.label,
      presenceStatus: security?.presence_status || "unknown",
      score: security?.score || 0,
      toast: proactiveToast,
    });
  }, [
    isSecurityLocked,
    coreState,
    audioLevel,
    isSpeaking,
    alwaysOnMic,
    sentinelStatus.label,
    security?.presence_status,
    security?.score,
    proactiveToast,
  ]);

  return () => {
      window.speechSynthesis?.removeEventListener?.("voiceschanged", updateVoices);
    };
  }, []);

  useEffect(() => {
    useEffect(() => {
    window.vortexDesktop?.syncOrbState?.({
      locked: isSecurityLocked,
      coreState,
      audioLevel,
      isSpeaking,
      alwaysOnMic,
      sentinelLabel: sentinelStatus.label,
      presenceStatus: security?.presence_status || "unknown",
      score: security?.score || 0,
      toast: proactiveToast,
    });
  }, [
    isSecurityLocked,
    coreState,
    audioLevel,
    isSpeaking,
    alwaysOnMic,
    sentinelStatus.label,
    security?.presence_status,
    security?.score,
    proactiveToast,
  ]);

  return () => {
      if (ttsSafetyTimerRef.current) clearTimeout(ttsSafetyTimerRef.current);
      if (speechStartTimerRef.current) clearTimeout(speechStartTimerRef.current);
      if (typeof window !== "undefined") {
        window.speechSynthesis?.cancel();
      }
    };
  }, []);

  const clearSpeechTimers = useCallback(() => {
    if (speechStartTimerRef.current) {
      clearTimeout(speechStartTimerRef.current);
      speechStartTimerRef.current = null;
    }
    if (ttsSafetyTimerRef.current) {
      clearTimeout(ttsSafetyTimerRef.current);
      ttsSafetyTimerRef.current = null;
    }
  }, []);

  const stopAllSpeech = useCallback(
    (statusLabel = "Voice ready") => {
      speechSeqRef.current += 1;
      speechQueueRef.current = [];
      streamSpeechStateRef.current.cancelled = true;
      clearSpeechTimers();
      if (typeof window !== "undefined") {
        window.speechSynthesis?.cancel();
      }
      ttsCooldownUntilRef.current = 0;
      isSpeakingRef.current = false;
      setIsSpeaking(false);
      setVoiceStatus(statusLabel);
    },
    [clearSpeechTimers],
  );

  const startUtterance = useCallback(
    (rawText) => {
      const text = cleanSpeechForTts(rawText);
      if (!speechSupported || !text || typeof window === "undefined" || !window.speechSynthesis) {
        isSpeakingRef.current = false;
        setIsSpeaking(false);
        setVoiceStatus("Voice ready");
        return;
      }

      const synth = window.speechSynthesis;
      const seq = (speechSeqRef.current += 1);
      clearSpeechTimers();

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

      const finishOrAdvance = () => {
        if (seq !== speechSeqRef.current) return;
        clearSpeechTimers();
        const nextQueued = speechQueueRef.current.shift();
        if (nextQueued) {
          startUtterance(nextQueued);
          return;
        }
        ttsCooldownUntilRef.current = Date.now() + 450;
        isSpeakingRef.current = false;
        setIsSpeaking(false);
        setVoiceStatus("Voice ready");
      };

      const maxExpectedMs = Math.min(11000, Math.max(2000, text.length * 80));
      utterance.onstart = () => {
        if (seq !== speechSeqRef.current) return;
        ttsCooldownUntilRef.current = Date.now() + maxExpectedMs;
        isSpeakingRef.current = true;
        setIsSpeaking(true);
        setVoiceStatus("Speaking");
        ttsSafetyTimerRef.current = setTimeout(() => {
          if (seq === speechSeqRef.current && !synth.speaking) {
            finishOrAdvance();
          }
        }, maxExpectedMs);
      };
      utterance.onend = finishOrAdvance;
      utterance.onerror = finishOrAdvance;

      if (synth.paused) {
        try {
          synth.resume();
        } catch {
          // Ignore resume failures
        }
      }
      isSpeakingRef.current = true;
      setIsSpeaking(true);
      setVoiceStatus("Speaking");
      ttsCooldownUntilRef.current = Date.now() + 1800;
      synth.speak(utterance);
      ttsSafetyTimerRef.current = setTimeout(() => {
        if (seq === speechSeqRef.current && !synth.speaking) {
          finishOrAdvance();
        }
      }, 2400);
    },
    [clearSpeechTimers, speechSupported, voices, selectedVoiceURI, speechLanguage, speechRate, speechPitch],
  );

  const speakText = useCallback(
    (text, { interrupt = true, queue = false } = {}) => {
      const clean = cleanSpeechForTts(text);
      if (!speechSupported || !clean || typeof window === "undefined" || !window.speechSynthesis) return;
      const synth = window.speechSynthesis;

      if (interrupt) {
        speechSeqRef.current += 1;
        speechQueueRef.current = [];
        clearSpeechTimers();
        if (synth.speaking || synth.pending) {
          synth.cancel();
          speechStartTimerRef.current = setTimeout(() => startUtterance(clean), 45);
          return;
        }
        startUtterance(clean);
        return;
      }

      if (queue && (isSpeakingRef.current || synth.speaking || synth.pending || speechStartTimerRef.current)) {
        speechQueueRef.current.push(clean);
        return;
      }

      startUtterance(clean);
    },
    [speechSupported, clearSpeechTimers, startUtterance],
  );

  const sendPrompt = useCallback(
    async (textToSend) => {
      const trimmed = String(textToSend || "").trim();
      if (!trimmed || isSending) return;
      if (voiceEnabled) vortexCues.action();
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
    enabled: alwaysOnMic && !isSecurityLocked && !voiceEnrollBusy,
    paused: false,
    deviceId: selectedInputDeviceId,
    language: speechLanguage,
    requireWakeWord: listenMode !== "open",
    listenMode,
    ttsCooldownUntilRef,
    onStatus: setSentinelStatus,
    onAudioLevel: setAudioLevel,
    onBargeIn: () => {
      stopAllSpeech("Interrupted");
      if (voiceEnabled) vortexCues.wake();
    },
    onWakeOnly: (res) => {
      setSentinelStatus({
        state: "followup",
        label: `Listening window (${Math.ceil(res.followup_seconds_remaining || 12)}s)`,
      });
      if (voiceEnabled) {
        vortexCues.wake();
        speakText("Yes, listening.", { interrupt: true });
      }
    },
    onSleep: () => {
      setSentinelStatus({
        state: "standby",
        label: listenMode === "strict" ? "Listening for 'Vortex'" : "Always listening — say any command",
      });
      if (voiceEnabled) {
        vortexCues.standby();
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
    const kind = security.event.kind || "";
    if (kind.includes("warning") || kind.includes("locked") || kind.includes("intruder") || kind.includes("spoof") || kind.includes("failed")) {
      vortexCues.alert();
    }
    if (security.event.speech) {
      speakText(security.event.speech, { interrupt: true });
    }
  }, [voiceEnabled, security?.event?.id, security?.event?.kind, security?.event?.speech, speakText]);

  useEffect(() => {
    if (isSecurityLocked || !voiceEnabled || !autoSpeakReplies || !streamingReply) return;
    const cursor = streamSpeechStateRef.current;
    if (cursor.streamKey !== streamingReply.streamKey) {
      streamSpeechStateRef.current = { streamKey: streamingReply.streamKey, offset: 0, cancelled: false };
    }
    if (streamSpeechStateRef.current.cancelled) {
      if (streamingReply.done && latestLiveReply?.id) {
        lastSpokenMessageIdRef.current = latestLiveReply.id;
      }
      return;
    }

    const slice = String(streamingReply.text || "").slice(streamSpeechStateRef.current.offset);
    const { chunks, consumed } = extractCompleteSpeechChunks(slice, Boolean(streamingReply.done));
    if (consumed > 0) {
      streamSpeechStateRef.current.offset += consumed;
      for (const chunk of chunks) {
        speakText(chunk, { interrupt: false, queue: true });
      }
    }
    if (streamingReply.done && latestLiveReply?.id) {
      lastSpokenMessageIdRef.current = latestLiveReply.id;
    }
  }, [isSecurityLocked, voiceEnabled, autoSpeakReplies, streamingReply, latestLiveReply?.id, speakText]);

  useEffect(() => {
    if (isSecurityLocked) return;
    if (!voiceEnabled || !autoSpeakReplies || !latestLiveReply?.id || !latestLiveReply?.content) return;
    if (latestLiveReply.streamedViaId) return;
    if (lastSpokenMessageIdRef.current === latestLiveReply.id) return;
    lastSpokenMessageIdRef.current = latestLiveReply.id;
    speakText(latestLiveReply.content, { interrupt: false, queue: true });
  }, [isSecurityLocked, voiceEnabled, autoSpeakReplies, latestLiveReply, speakText]);

  useEffect(() => {
    if (isSecurityLocked) return undefined;
    let active = true;
    let toastTimer = null;

    const pollProactive = async () => {
      try {
        const res = await fetchProactiveEvents(lastProactiveIdRef.current);
        if (!active) return;
        const events = Array.isArray(res?.events) ? res.events : [];
        if (typeof res?.last_id === "number" && res.last_id > lastProactiveIdRef.current) {
          lastProactiveIdRef.current = res.last_id;
        }
        const nowEpoch = Date.now() / 1000;
        for (const ev of events) {
          const isRecent = nowEpoch - Number(ev.created_at || 0) < 60;
          if (!proactiveInitializedRef.current && !isRecent) continue;
          receiveProactiveEvent(ev);
          setProactiveToast({ id: ev.id, title: ev.title, message: ev.message, kind: ev.kind });
          if (toastTimer) clearTimeout(toastTimer);
          toastTimer = setTimeout(() => setProactiveToast(null), 9000);
          if (voiceEnabled && ev.speech) {
            if (ev.kind === "battery_low") {
              vortexCues.alert();
            } else {
              vortexCues.wake();
            }
            speakText(ev.speech, { interrupt: false, queue: true });
          }
        }
        proactiveInitializedRef.current = true;
      } catch {
        // Ignore transient offline errors
      }
    };

    pollProactive();
    const timer = setInterval(pollProactive, 3500);
    return () => {
      active = false;
      clearInterval(timer);
      if (toastTimer) clearTimeout(toastTimer);
    };
  }, [isSecurityLocked, voiceEnabled, speakText, receiveProactiveEvent]);

  const stopAllSpeechRef = useRef(stopAllSpeech);
  stopAllSpeechRef.current = stopAllSpeech;
  const sendPromptRef = useRef(sendPrompt);
  sendPromptRef.current = sendPrompt;

  useEffect(() => {
    const unsubscribe = window.vortexDesktop?.onOrbCommand?.((action) => {
      if (action === "stop_speaking") {
        stopAllSpeechRef.current?.("Voice ready");
      } else if (action === "toggle_mic") {
        setAlwaysOnMic((v) => !v);
      } else if (action === "focus_mode") {
        sendPromptRef.current?.("Start focus mode");
      } else if (action === "whats_on_screen") {
        sendPromptRef.current?.("What's on my screen right now?");
      }
    });
    return () => unsubscribe?.();
  }, []);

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
      if (!next) {
        stopAllSpeech("Voice muted");
      } else {
        setVoiceStatus("Voice ready");
      }
      return next;
    });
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

  const coreState = useMemo(() => {
    if (isSecurityLocked) return "locked";
    if (absenceWarning || security?.presence_status === "unknown" || security?.presence_status === "obstructed") {
      return "warning";
    }
    if (showThinking || sentinelStatus.state === "analyzing") return "thinking";
    if (isSpeaking) return "speaking";
    if (sentinelStatus.state === "hearing" || sentinelStatus.state === "followup") {
      return "listening";
    }
    return "standby";
  }, [
    isSecurityLocked,
    absenceWarning,
    security?.presence_status,
    showThinking,
    isSpeaking,
    sentinelStatus.state,
  ]);

  const livePresenceHeadline = useMemo(() => {
    if (absenceWarning) {
      return `Owner stepped away · Auto-locking in ${Math.ceil(security?.seconds_until_lock || 0)}s`;
    }
    if (coreState === "thinking") return "Identifying command and driving desktop pipeline...";
    if (coreState === "speaking") return "Speaking response live...";
    if (coreState === "listening") return "Listening attentively to your voice...";
    const listenDesc =
      listenMode === "strict"
        ? "Listening for 'Vortex'"
        : listenMode === "open"
          ? "Open Mic always active"
          : "Always listening — say any command";
    if (security?.presence_status === "owner") {
      return alwaysOnMic
        ? `Eyes on you (${Math.round((security?.score || 0) * 100)}%) · ${listenDesc}`
        : `Face verified (${Math.round((security?.score || 0) * 100)}%) · Mic muted`;
    }
    return alwaysOnMic
      ? `Standing by · ${listenDesc}`
      : "Core online · Mic muted";
  }, [absenceWarning, security?.seconds_until_lock, security?.presence_status, security?.score, coreState, alwaysOnMic, listenMode]);

  useEffect(() => {
    window.vortexDesktop?.syncOrbState?.({
      locked: isSecurityLocked,
      coreState,
      audioLevel,
      isSpeaking,
      alwaysOnMic,
      sentinelLabel: sentinelStatus.label,
      presenceStatus: security?.presence_status || "unknown",
      score: security?.score || 0,
      toast: proactiveToast,
    });
  }, [
    isSecurityLocked,
    coreState,
    audioLevel,
    isSpeaking,
    alwaysOnMic,
    sentinelStatus.label,
    security?.presence_status,
    security?.score,
    proactiveToast,
  ]);

  return (
    <div className="vortex-grid relative flex h-screen w-screen flex-col overflow-hidden bg-[#030712] text-slate-100">
      <div className="vortex-aurora pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_top_left,rgba(34,211,238,0.14),transparent_38%),radial-gradient(circle_at_bottom_right,rgba(139,92,246,0.13),transparent_42%),radial-gradient(circle_at_center,rgba(14,165,233,0.06),transparent_55%)]" />

      <VoiceSettingsPanel
        open={settingsOpen}
        onClose={closeVoiceSettings}
        speechSupported={speechSupported}
        sttSupported={sttSupported}
        voiceEnabled={voiceEnabled}
        setVoiceEnabled={setVoiceEnabled}
        autoSpeakReplies={autoSpeakReplies}
        setAutoSpeakReplies={setAutoSpeakReplies}
        alwaysOnMic={alwaysOnMic}
        setAlwaysOnMic={setAlwaysOnMic}
        listenMode={listenMode}
        setListenMode={setListenMode}
        setVoiceEnrollBusy={setVoiceEnrollBusy}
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
        onClose={closeSecuritySettings}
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
                ? "Always-On Command Mic ACTIVE (click to pause temporarily)"
                : "Always-On Command Mic paused (click to resume)"
            }
          >
            <Radio className={`h-3.5 w-3.5 ${alwaysOnMic ? "animate-pulse" : ""}`} />
            <span className="hidden sm:inline">{alwaysOnMic ? "Voice Active" : "Mic Paused"}</span>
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

          {typeof window !== "undefined" && window.vortexDesktop?.toggleOrbWindow ? (
            <button
              type="button"
              onClick={async () => {
                const res = await window.vortexDesktop.toggleOrbWindow();
                if (typeof res?.orbPinnedAlways === "boolean") {
                  setOrbPinned(res.orbPinnedAlways);
                }
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs transition ${
                orbPinned
                  ? "border-cyan-400/45 bg-cyan-400/20 text-cyan-100"
                  : "border-white/10 bg-white/[0.03] text-slate-300 hover:border-cyan-400/35 hover:text-cyan-200"
              }`}
              title="Pin or unpin Floating Desktop Orb HUD (auto-shows when minimized/unfocused)"
            >
              <Sparkles className="h-3.5 w-3.5 text-cyan-300" />
              <span className="hidden xl:inline">{orbPinned ? "Orb Pinned" : "Orb"}</span>
            </button>
          ) : null}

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
          {/* Compact Always-Alive Presence Strip */}
          {filteredMessages.length > 1 || globalSearchQuery ? (
            <div className="mx-6 mt-3 flex items-center justify-between gap-3 rounded-2xl border border-cyan-400/18 bg-[linear-gradient(90deg,rgba(10,18,40,0.85),rgba(13,24,52,0.72),rgba(10,18,40,0.85))] px-4 py-2 backdrop-blur-md">
              <div className="flex min-w-0 items-center gap-3">
                <VortexCoreCanvas state={coreState} audioLevel={audioLevel} size={40} />
                <div className="min-w-0">
                  <div className="truncate text-xs font-medium text-cyan-100">
                    {livePresenceHeadline}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    {getTimeGreeting()}, Varchasva · Full desktop, voice & biometric control online
                  </div>
                </div>
              </div>
              <LiveWaveformBars
                level={audioLevel}
                active={alwaysOnMic}
                speaking={isSpeaking}
                thinking={showThinking || sentinelStatus.state === "analyzing"}
                bars={11}
                className="shrink-0"
              />
            </div>
          ) : null}

          <div className="px-6 pt-3 space-y-2">
            {proactiveToast ? (
              <div className="flex items-center justify-between gap-3 rounded-xl border border-cyan-400/35 bg-cyan-500/10 px-4 py-2 text-xs text-cyan-100 shadow-[0_8px_28px_rgba(34,211,238,0.12)]">
                <div className="min-w-0">
                  <span className="font-semibold text-cyan-200">{proactiveToast.title || "VORTEX Proactive"}: </span>
                  <span className="text-slate-200">{proactiveToast.message}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setProactiveToast(null)}
                  className="shrink-0 rounded-md border border-white/10 px-2 py-0.5 text-[11px] text-slate-300 hover:text-white"
                >
                  Dismiss
                </button>
              </div>
            ) : null}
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
                <section className="relative overflow-hidden rounded-3xl border border-cyan-400/20 bg-[linear-gradient(160deg,rgba(10,18,42,0.9),rgba(5,9,22,0.94))] p-6 shadow-[0_24px_90px_rgba(6,182,212,0.12)]">
                  <div className="flex flex-col items-center gap-6 text-center sm:flex-row sm:items-center sm:text-left">
                    <div className="relative flex shrink-0 items-center justify-center">
                      <div className="pointer-events-none absolute inset-0 rounded-full bg-cyan-400/10 blur-2xl" />
                      <VortexCoreCanvas state={coreState} audioLevel={audioLevel} size={136} />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="inline-flex items-center gap-2 rounded-full border border-cyan-400/25 bg-cyan-400/10 px-3 py-1 text-[11px] uppercase tracking-[0.16em] text-cyan-200">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
                        <span>V.O.R.T.E.X Neural OS Online</span>
                        <LiveWaveformBars
                          level={audioLevel}
                          active={alwaysOnMic}
                          speaking={isSpeaking}
                          thinking={showThinking}
                          bars={7}
                        />
                      </div>
                      <h1 className="mt-3 text-2xl font-semibold tracking-tight text-white">
                        {getTimeGreeting()}, Varchasva
                      </h1>
                      <p className="mt-1.5 text-sm text-cyan-100/85">
                        {livePresenceHeadline}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        Speak any command naturally anytime (e.g. <span className="text-cyan-200">&ldquo;Open Chrome&rdquo;</span>,{" "}
                        <span className="text-cyan-200">&ldquo;Check RAM&rdquo;</span>) or say{" "}
                        <span className="text-cyan-200">&ldquo;Hey Vortex&rdquo;</span> while casual background chatter stays ignored.
                      </p>
                    </div>
                  </div>

                  <div className="mt-6 grid gap-3 sm:grid-cols-2">
                    {CAPABILITY_CARDS.map((card) => {
                      const Icon = card.icon;
                      useEffect(() => {
    window.vortexDesktop?.syncOrbState?.({
      locked: isSecurityLocked,
      coreState,
      audioLevel,
      isSpeaking,
      alwaysOnMic,
      sentinelLabel: sentinelStatus.label,
      presenceStatus: security?.presence_status || "unknown",
      score: security?.score || 0,
      toast: proactiveToast,
    });
  }, [
    isSecurityLocked,
    coreState,
    audioLevel,
    isSpeaking,
    alwaysOnMic,
    sentinelStatus.label,
    security?.presence_status,
    security?.score,
    proactiveToast,
  ]);

  return (
                        <button
                          key={card.title}
                          type="button"
                          onClick={() => sendPrompt(card.prompt)}
                          className="group rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-left transition-all duration-200 hover:-translate-y-0.5 hover:border-cyan-400/40 hover:bg-cyan-400/[0.07] hover:shadow-[0_12px_32px_rgba(34,211,238,0.10)]"
                        >
                          <div className="flex items-center gap-2 text-sm font-medium text-cyan-200 group-hover:text-cyan-100">
                            <Icon className="h-4 w-4 transition-transform group-hover:scale-110" />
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
                filteredMessages.map((message, idx) => (
                  <AssistantMessageCard
                    key={message.id}
                    message={message}
                    isLatest={idx === filteredMessages.length - 1 && message.role === "assistant"}
                    onSpeak={speechSupported ? speakText : null}
                    onConfirmAction={() => sendPrompt("confirm")}
                    onCancelAction={() => sendPrompt("cancel")}
                    onRetry={() => retryMessage(message.id)}
                  />
                ))
              )}

              {showThinking ? (
                <div className="inline-flex w-fit items-center gap-2.5 rounded-full border border-violet-400/35 bg-violet-500/10 px-4 py-1.5 text-xs text-cyan-100 shadow-[0_0_24px_rgba(168,85,247,0.2)]">
                  <VortexCoreCanvas state="thinking" size={26} />
                  <span>VORTEX thinking & executing...</span>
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
                      className="rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-[11px] text-slate-300 transition hover:border-cyan-400/35 hover:bg-cyan-400/10 hover:text-cyan-100 active:scale-95"
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
                {alwaysOnMic ? (
                  <span
                    className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[11px] transition ${
                      sentinelStatus.state === "followup" || sentinelStatus.state === "accepted"
                        ? "border-emerald-400/40 bg-emerald-400/15 text-emerald-200"
                        : sentinelStatus.state === "hearing"
                          ? "border-cyan-400/45 bg-cyan-400/15 text-cyan-100"
                          : sentinelStatus.state === "filtered"
                            ? "border-amber-400/35 bg-amber-400/10 text-amber-200"
                            : "border-white/10 bg-white/[0.03] text-slate-300"
                    }`}
                  >
                    <LiveWaveformBars
                      level={audioLevel}
                      active={alwaysOnMic}
                      speaking={isSpeaking}
                      thinking={showThinking || sentinelStatus.state === "analyzing"}
                      bars={6}
                    />
                    <span>{sentinelStatus.label}</span>
                  </span>
                ) : null}
              </div>

              <div className="flex items-end gap-2.5 rounded-2xl border border-cyan-400/25 bg-slate-900/85 p-2.5 shadow-[0_12px_40px_rgba(0,0,0,0.45)] transition focus-within:border-cyan-300/60 focus-within:shadow-[0_0_32px_rgba(34,211,238,0.16)]">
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
                  placeholder="Say any command anytime or type here — open Chrome, click Save, scroll down, check RAM..."
                  lang={resolveSpeechLanguage(speechLanguage)}
                  className="max-h-36 min-h-[44px] flex-1 resize-none bg-transparent px-2.5 py-2 text-sm leading-6 text-slate-100 outline-none placeholder:text-slate-500"
                />

                <button
                  type="button"
                  onClick={submit}
                  disabled={!commandInput.trim() || isSending}
                  aria-label="Send command"
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400 to-sky-400 text-slate-950 shadow-[0_0_20px_rgba(34,211,238,0.3)] transition hover:brightness-110 active:scale-95 disabled:cursor-not-allowed disabled:opacity-40 disabled:shadow-none"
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
          coreState={coreState}
          audioLevel={audioLevel}
          alwaysOnMic={alwaysOnMic}
          onOpenSecurity={() => setSecurityPanelOpen(true)}
          onLockNow={handleManualLock}
          onRunCommand={sendPrompt}
        />
      </div>
    </div>
  );
}
