import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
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
import CommandActivityBox from "@/components/CommandActivityBox";
import CompanionHubModal from "@/components/CompanionHubModal";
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
  askScreenRegion,
  deleteNote,
  extendSpeechFollowup,
  fetchNotes,
  fetchProactiveEvents,
  fetchSystemTelemetry,
  snoozeReminder,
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
  if (lowered.includes("deep research") || lowered.includes("search ")) {
    return "Searching that for you now.";
  }
  if (lowered.includes("inspect project") || lowered.startsWith("read ")) {
    return "Checking those files now.";
  }
  return "";
}

export default function DesktopChatPage() {
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [commandInput, setCommandInput] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [securityPanelOpen, setSecurityPanelOpen] = useState(false);
  const [hubOpen, setHubOpen] = useState(false);
  const [companionLook, setCompanionLook] = useState(() => {
    try {
      return window.localStorage.getItem("vortex-companion-look") || "jarvis";
    } catch {
      return "jarvis";
    }
  });
  const [snipDismissAt, setSnipDismissAt] = useState(0);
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
  const queuedVoicePromptRef = useRef("");
  const activeSnipRegionRef = useRef(null);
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
    liveActivity,
    isHydrating,
    isLoadingMessages,
    isSending,
    typingSessionId,
    error,
    connectionLabel,
    globalSearchQuery,
    hydrateSessions,
    sendCurrentMessage,
    receiveProactiveEvent,
    retryMessage,
    clearError,
    dismissActivity,
    submitTeachScreenClick,
    recordCircleRegionTurn,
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

  const shouldAutoScroll = filteredMessages.length > 1 || showThinking || Boolean(liveActivity);
  useAutoScroll(
    transcriptRef,
    `${filteredMessages.length}-${showThinking}-${liveActivity?.phase || ""}-${liveActivity?.steps?.length || 0}`,
    shouldAutoScroll,
  );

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
    try {
      window.localStorage.setItem("vortex-companion-look", companionLook);
    } catch {
      // Ignore storage failure
    }
  }, [companionLook]);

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
    try {
      window.localStorage.setItem("vortex-companion-look", companionLook);
    } catch {
      // Ignore storage failure
    }
  }, [companionLook]);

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
    return () => {
      window.speechSynthesis?.removeEventListener?.("voiceschanged", updateVoices);
    };
  }, []);

  useEffect(() => {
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

      const liveVoices = voices.length ? voices : synth.getVoices?.() || [];
      const utterance = new SpeechSynthesisUtterance(text);
      const preferredVoice =
        liveVoices.find((voice) => voice.voiceURI === selectedVoiceURI) ||
        liveVoices.find((voice) => /natural|neural|online/i.test(voice.name) && /en-in|india/i.test(`${voice.lang} ${voice.name}`)) ||
        liveVoices.find((voice) => /natural|neural|online/i.test(voice.name) && /en/i.test(voice.lang)) ||
        liveVoices.find((voice) => /mark|aria|jenny|neerja|prabhat/i.test(voice.name) && /en/i.test(voice.lang)) ||
        liveVoices.find((voice) => /en-in|india/i.test(`${voice.lang} ${voice.name}`)) ||
        liveVoices.find((voice) => /en/i.test(voice.lang)) ||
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
        ttsCooldownUntilRef.current = Date.now() + 1150;
        isSpeakingRef.current = false;
        setIsSpeaking(false);
        setVoiceStatus("Voice ready");
        if (alwaysOnMic && !isSecurityLocked && listenMode !== "strict") {
          extendSpeechFollowup(22)
            .then((res) => {
              if (res?.followup_active) {
                setSentinelStatus((prev) =>
                  prev.state === "muted" || prev.state === "error"
                    ? prev
                    : {
                        state: "followup",
                        label: `Listening window (${Math.ceil(res.followup_seconds_remaining || 22)}s)`,
                        followupActive: true,
                      },
                );
              }
            })
            .catch(() => {});
        }
      };

      const maxExpectedMs = Math.min(18000, Math.max(2600, text.length * 85));
      utterance.onstart = () => {
        if (seq !== speechSeqRef.current) return;
        if (ttsSafetyTimerRef.current) {
          clearTimeout(ttsSafetyTimerRef.current);
          ttsSafetyTimerRef.current = null;
        }
        ttsCooldownUntilRef.current = Date.now() + maxExpectedMs;
        isSpeakingRef.current = true;
        setIsSpeaking(true);
        setVoiceStatus("Speaking");
        ttsSafetyTimerRef.current = setTimeout(() => {
          if (seq === speechSeqRef.current && !synth.speaking && !synth.pending) {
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
      ttsCooldownUntilRef.current = Date.now() + maxExpectedMs + 800;
      synth.speak(utterance);
      ttsSafetyTimerRef.current = setTimeout(() => {
        if (seq === speechSeqRef.current && !synth.speaking && !synth.pending) {
          finishOrAdvance();
        }
      }, 3600);
    },
    [clearSpeechTimers, speechSupported, voices, selectedVoiceURI, speechLanguage, speechRate, speechPitch, alwaysOnMic, isSecurityLocked, listenMode],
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
          speechStartTimerRef.current = setTimeout(() => startUtterance(clean), 95);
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
      if (!trimmed) return;
      if (isSending) {
        queuedVoicePromptRef.current = trimmed;
        return;
      }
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

  useEffect(() => {
    if (!isSending && !isSecurityLocked && queuedVoicePromptRef.current) {
      const next = queuedVoicePromptRef.current;
      queuedVoicePromptRef.current = "";
      sendPrompt(next);
    }
  }, [isSending, isSecurityLocked, sendPrompt]);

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
        label: `Listening window (${Math.ceil(res.followup_seconds_remaining || 24)}s)`,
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
    onCommand: async (cmd, res) => {
      const snip = activeSnipRegionRef.current;
      const cleanLow = String(cmd || "").trim().toLowerCase().replace(/[.!?]+$/, "");
      const isConfirmReply = ["confirm", "yes", "approve", "cancel", "no", "abort", "stop"].includes(cleanLow);
      if (snip && Date.now() - snip.ts < 45000 && !isConfirmReply) {
        activeSnipRegionRef.current = null;
        setSnipDismissAt(Date.now());
        setSentinelStatus({
          state: "accepted",
          label: `Circled action: "${cmd}"`,
        });
        try {
          const regionRes = await askScreenRegion({ ...snip.rect, question: cmd });
          recordCircleRegionTurn({
            question: cmd,
            answer: regionRes.answer,
            confirmationPending: regionRes.confirmation_pending || null,
          });
        } catch {
          sendPrompt(cmd);
        }
        return;
      }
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
          setProactiveToast({ id: ev.id, title: ev.title, message: ev.message, kind: ev.kind, meta: ev.meta || null });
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
      if (action && typeof action === "object" && action.type === "submit_prompt" && action.text) {
        sendPromptRef.current?.(String(action.text));
      } else if (action && typeof action === "object" && action.type === "snip_region_active" && action.rect) {
        activeSnipRegionRef.current = { rect: action.rect, ts: Date.now() };
      } else if (action && typeof action === "object" && action.type === "snip_region_cleared") {
        activeSnipRegionRef.current = null;
      } else if (action && typeof action === "object" && action.type === "dismiss_activity") {
        dismissActivity();
      } else if (action === "stop_speaking") {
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
  }, [dismissActivity]);

  useEffect(() => {
    const unsubscribe = window.vortexDesktop?.onTeachClickResult?.(async (res) => {
      if (!res || res.cancelled) {
        await sendPromptRef.current?.("cancel");
        return;
      }
      try {
        await submitTeachScreenClick({
          x: res.x,
          y: res.y,
          goal: res.goal || "",
          executeNow: true,
        });
        refreshNotes();
      } catch {
        // Ignore transient teach click errors
      }
    });
    return () => unsubscribe?.();
  }, [submitTeachScreenClick, refreshNotes]);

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

  const absenceWarnThreshold = Math.min(
    4.0,
    Math.max(2.0, (security?.config?.absence_lock_seconds || 8) * 0.55),
  );
  const absenceWarning =
    !isSecurityLocked &&
    security?.config?.continuous_guard_enabled &&
    security?.has_enrolled_face &&
    security?.presence_status !== "owner" &&
    security?.seconds_until_lock !== null &&
    security?.seconds_until_lock !== undefined &&
    security.seconds_until_lock <= absenceWarnThreshold;

  const coreState = useMemo(() => {
    if (isSecurityLocked) return "locked";
    if (absenceWarning || security?.presence_status === "unknown" || security?.presence_status === "obstructed") {
      return "warning";
    }
    if (showThinking || sentinelStatus.state === "analyzing" || (liveActivity && liveActivity.phase !== "complete" && liveActivity.phase !== "error")) {
      return "thinking";
    }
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
    liveActivity,
    isSpeaking,
    sentinelStatus.state,
  ]);

  const coreForm = useMemo(() => {
    if (isSecurityLocked) return "sphere";
    if (liveActivity && liveActivity.phase !== "complete" && liveActivity.phase !== "error") {
      return liveActivity.form || "sphere";
    }
    if (sentinelStatus.state === "analyzing") return "search";
    return "sphere";
  }, [isSecurityLocked, liveActivity, sentinelStatus.state]);

  const coreGlyph = useMemo(() => {
    if (absenceWarning || coreState === "warning") return "excl";
    if (liveActivity?.glyph) return liveActivity.glyph;
    return null;
  }, [absenceWarning, coreState, liveActivity?.glyph]);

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
      coreForm,
      coreGlyph,
      companionLook,
      audioLevel,
      isSpeaking,
      alwaysOnMic,
      sentinelLabel: sentinelStatus.label,
      presenceStatus: security?.presence_status || "unknown",
      score: security?.score || 0,
      toast: proactiveToast,
      activity: liveActivity,
      streamingText:
        streamingReply && !streamingReply.done ? streamingReply.text : null,
      latestReplyText:
        latestLiveReply?.content ? latestLiveReply.content.slice(0, 800) : null,
      latestReplyId: latestLiveReply?.id || null,
      latestDiagram: latestLiveReply?.diagram || null,
      screenAnnotations: latestLiveReply?.screenAnnotations || [],
      teachPending: latestLiveReply?.teachPending || null,
      confirmationPending: latestLiveReply?.confirmationPending || null,
      snipDismissAt,
    });
  }, [
    isSecurityLocked,
    coreState,
    coreForm,
    coreGlyph,
    companionLook,
    audioLevel,
    isSpeaking,
    alwaysOnMic,
    sentinelStatus.label,
    security?.presence_status,
    security?.score,
    proactiveToast,
    liveActivity,
    streamingReply,
    latestLiveReply?.id,
    latestLiveReply?.content,
    latestLiveReply?.diagram,
    latestLiveReply?.screenAnnotations,
    latestLiveReply?.teachPending,
    latestLiveReply?.confirmationPending,
    snipDismissAt,
  ]);

  return (
    <div className="vortex-led-bg relative flex h-screen w-screen flex-col overflow-hidden text-[#e8fffa]">
      <CompanionHubModal
        open={hubOpen}
        onClose={() => setHubOpen(false)}
        companionLook={companionLook}
        setCompanionLook={setCompanionLook}
        onRunPrompt={sendPrompt}
      />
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

      {/* Top Frameless Hardware HUD Header */}
      <header className="drag-region relative z-20 flex h-14 shrink-0 items-center justify-between border-b border-dashed border-[#1d4a48] bg-[#051214]/95 px-4">
        <div className="no-drag flex items-center gap-3">
          <button
            type="button"
            onClick={() => setSidebarOpen((v) => !v)}
            className="px px-btn p-2 text-[#b4d8d1]"
            title="Toggle workspace sidebar"
          >
            <PanelLeft className="h-3.5 w-3.5" />
          </button>

          <div className="flex items-center gap-2.5">
            <VortexSpiralLogo size={24} glow={false} />
            <span className="font-display text-lg font-black tracking-[0.14em] text-[#78ffe2] drop-shadow-[0_0_10px_rgba(120,255,226,0.35)]">
              VORTEX
            </span>
          </div>
        </div>

        {/* Live Biometric Status LED Strip */}
        <div
          style={{ "--bc": absenceWarning ? "#ffd480" : "#1d4a48", "--fill": "#071a1c" }}
          className="px hidden items-center gap-2 px-3.5 py-1.5 text-[11px] uppercase tracking-[0.06em] md:flex"
        >
          <span className={`px-led ${absenceWarning ? "warn" : "on"}`} />
          <span className={absenceWarning ? "font-bold text-[#ffd480]" : "text-[#e8fffa]"}>
            {absenceWarning
              ? `Owner away · Locking in ${Math.ceil(security.seconds_until_lock)}s`
              : security?.config?.continuous_guard_enabled && security?.has_enrolled_face
                ? `Face Guard ON (${Math.round((security?.score || 0) * 100)}%)`
                : "Face Guard Ready"}
          </span>
          <span className="text-[#1d4a48]">|</span>
          <span className="text-[#8ab8b0]">{connectionLabel}</span>
        </div>

        {/* Right Controls */}
        <div className="no-drag flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setAlwaysOnMic((v) => !v)}
            className={`px px-btn inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] ${
              alwaysOnMic ? "px-btn-active" : "text-[#8ab8b0]"
            }`}
            title={
              alwaysOnMic
                ? "Always-On Command Mic ACTIVE (click to pause temporarily)"
                : "Always-On Command Mic paused (click to resume)"
            }
          >
            <span className={`px-led ${alwaysOnMic ? "busy" : ""}`} />
            <Radio className="h-3 w-3" />
            <span className="hidden sm:inline">{alwaysOnMic ? "Mic On" : "Mic Off"}</span>
          </button>

          <button
            type="button"
            onClick={toggleVoiceOutput}
            className={`px px-btn inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] ${
              voiceEnabled ? "text-[#e8fffa]" : "text-[#8ab8b0]"
            }`}
            title={voiceEnabled ? "Mute voice replies" : "Enable voice replies"}
          >
            {voiceEnabled ? <Volume2 className="h-3 w-3 text-[#78ffe2]" /> : <VolumeX className="h-3 w-3" />}
            <span className="hidden sm:inline">{voiceEnabled ? "Voice" : "Muted"}</span>
          </button>

          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            className="px px-btn inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] text-[#b4d8d1]"
            title="Voice & Audio Settings"
          >
            <Sliders className="h-3 w-3 text-[#78ffe2]" />
            <span className="hidden lg:inline">Voice Lab</span>
          </button>

          <button
            type="button"
            onClick={() => setHubOpen(true)}
            className="px px-btn inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] text-[#78ffe2]"
            title="Companion Looks, Focus Policing, Skills, Agents & Diagnostics"
          >
            <Sparkles className="h-3 w-3" />
            <span className="hidden lg:inline">Abilities</span>
          </button>

          <button
            type="button"
            onClick={() => setSecurityPanelOpen(true)}
            className="px px-btn inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] text-[#78ffe2]"
            title="Face Calibration, PIN & Startup Settings"
          >
            <Shield className="h-3 w-3" />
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
              className={`px px-btn inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[11px] ${
                orbPinned ? "px-btn-active" : "text-[#b4d8d1]"
              }`}
              title="Pin or unpin Floating Desktop Orb HUD (auto-shows when minimized/unfocused)"
            >
              <Sparkles className="h-3 w-3 text-[#78ffe2]" />
              <span className="hidden xl:inline">{orbPinned ? "Orb On" : "Orb"}</span>
            </button>
          ) : null}

          <button
            type="button"
            onClick={handleManualLock}
            className="px px-btn px-btn-danger inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[11px]"
            title="Lock Laptop Now"
          >
            <Lock className="h-3 w-3" />
            <span className="hidden sm:inline">Lock</span>
          </button>

          <div className="ml-1 flex items-center gap-1 border-l border-dashed border-[#1d4a48] pl-2">
            <button
              type="button"
              onClick={() => window.vortexDesktop?.minimizeWindow?.()}
              className="px px-btn p-1.5 text-[#8ab8b0]"
              title="Minimize window"
            >
              <Minus className="h-3 w-3" />
            </button>
            <button
              type="button"
              onClick={() => window.vortexDesktop?.toggleFullscreen?.()}
              className="px px-btn p-1.5 text-[#8ab8b0]"
              title="Toggle fullscreen"
            >
              <Maximize2 className="h-3 w-3" />
            </button>
            <button
              type="button"
              onClick={() => window.vortexDesktop?.quitApp?.()}
              className="px px-btn px-btn-danger p-1.5"
              title="Quit VORTEX (unlocked only)"
            >
              <Power className="h-3 w-3" />
            </button>
          </div>
        </div>
      </header>

      {/* Main 3-Column Full-Screen Body */}
      <div className="relative z-10 flex min-h-0 flex-1 overflow-hidden">
        <WorkspaceSidebar
          open={sidebarOpen}
          searchQuery={globalSearchQuery}
          notes={notes}
          messageCount={Math.max(0, activeMessages.filter((m) => m.role === "user").length)}
          connectionLabel={connectionLabel}
          onSearchChange={setGlobalSearchQuery}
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
          onRunPrompt={sendPrompt}
        />

        {/* Center Command Canvas */}
        <main className="flex min-w-0 flex-1 flex-col">
          {/* Compact Always-Alive Presence Strip */}
          {filteredMessages.length > 1 || globalSearchQuery ? (
            <div className="px px-card-hot mx-6 mt-3 flex items-center justify-between gap-3 px-4 py-2">
              <div className="flex min-w-0 items-center gap-3">
                <VortexCoreCanvas look={companionLook} state={coreState} form={coreForm} glyph={coreGlyph} audioLevel={audioLevel} size={40} />
                <div className="min-w-0">
                  <div className="truncate text-xs font-bold text-[#78ffe2]">
                    {livePresenceHeadline}
                  </div>
                  <div className="text-[11px] text-[#8ab8b0]">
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

          <div className="space-y-2 px-6 pt-3">
            <AnimatePresence>
              {proactiveToast ? (
                <motion.div
                  key={proactiveToast.id || proactiveToast.message}
                  initial={{ opacity: 0, y: -8, scale: 0.97 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: -6, scale: 0.97 }}
                  transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
                  style={{ "--bc": "#78ffe2", "--fill": "rgba(7, 26, 28, 0.96)" }}
                  className="px flex items-center justify-between gap-3 px-4 py-2 text-xs text-[#e8fffa]"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="px-led on shrink-0" />
                    <span className="font-bold text-[#78ffe2]">{proactiveToast.title || "VORTEX"}:</span>
                    <span className="truncate text-[#b4d8d1]">{proactiveToast.message}</span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {proactiveToast.meta?.can_snooze && proactiveToast.meta?.reminder_id ? (
                      <>
                        <button
                          type="button"
                          onClick={async () => {
                            await snoozeReminder(proactiveToast.meta.reminder_id, 10).catch(() => {});
                            setProactiveToast(null);
                          }}
                          className="px px-sm px-btn px-2 py-0.5 text-[10px] text-[#78ffe2]"
                        >
                          Snooze 10m
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            await snoozeReminder(proactiveToast.meta.reminder_id, 60).catch(() => {});
                            setProactiveToast(null);
                          }}
                          className="px px-sm px-btn px-2 py-0.5 text-[10px] text-[#78ffe2]"
                        >
                          +1h
                        </button>
                      </>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => setProactiveToast(null)}
                      className="px px-btn shrink-0 px-2.5 py-0.5 text-[10px]"
                    >
                      Dismiss
                    </button>
                  </div>
                </motion.div>
              ) : null}
            </AnimatePresence>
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
                <section className="px px-panel relative overflow-hidden p-5 shadow-[0_18px_48px_rgba(0,0,0,0.45)]">
                  <span className="pointer-events-none absolute left-6 top-[1.5px] h-[1px] w-36 bg-white/45" />
                  <div className="flex flex-col items-center gap-5 text-center sm:flex-row sm:items-center sm:text-left">
                    <div className="relative flex shrink-0 flex-col items-center justify-center px-2">
                      <VortexCoreCanvas look={companionLook} state={coreState} form={coreForm} glyph={coreGlyph} audioLevel={audioLevel} size={126} />
                      <div className="mt-1 h-4 w-24 rounded-[50%] border-2 border-dashed border-[#78ffe2]/30 bg-[radial-gradient(closest-side,rgba(120,255,226,0.12),transparent)]" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div
                        style={{ "--bc": "#2f7c74", "--fill": "#0a2426" }}
                        className="px inline-flex items-center gap-2 px-3 py-1 text-[10.5px] uppercase tracking-[0.14em] text-[#78ffe2]"
                      >
                        <span className="px-led on" />
                        <span>V.O.R.T.E.X Neural Companion</span>
                        <LiveWaveformBars
                          level={audioLevel}
                          active={alwaysOnMic}
                          speaking={isSpeaking}
                          thinking={showThinking}
                          bars={7}
                        />
                      </div>
                      <h1 className="font-display mt-2.5 text-[26px] font-black leading-[1.1] tracking-[0.02em] text-[#e8fffa] drop-shadow-[0_0_14px_rgba(120,255,226,0.3)]">
                        {getTimeGreeting()}, Varchasva
                      </h1>
                      <p className="mt-1.5 text-xs font-medium text-[#78ffe2]">
                        {livePresenceHeadline}
                      </p>
                      <p className="mt-1.5 text-xs leading-5 text-[#8ab8b0]">
                        Speak commands naturally anytime (e.g.{" "}
                        <span className="text-[#e8fffa]">&ldquo;Open Chrome&rdquo;</span>,{" "}
                        <span className="text-[#e8fffa]">&ldquo;Check RAM&rdquo;</span>) or say{" "}
                        <span className="text-[#78ffe2]">&ldquo;Hey Vortex&rdquo;</span>. Casual chatter stays ignored.
                      </p>
                    </div>
                  </div>

                  <div className="mt-4 grid gap-2.5 border-t border-dashed border-[#1d4a48] pt-4 sm:grid-cols-2">
                    {CAPABILITY_CARDS.map((card, cardIdx) => {
                      const Icon = card.icon;
                      return (
                        <button
                          key={card.title}
                          type="button"
                          style={{ "--i": cardIdx }}
                          onClick={() => sendPrompt(card.prompt)}
                          className="px px-card px-card-interactive vortex-stagger group p-3.5 text-left"
                        >
                          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.06em] text-[#78ffe2] transition-colors duration-200 group-hover:text-[#a8ffed]">
                            <Icon className="h-3.5 w-3.5" />
                            <span>{card.title}</span>
                          </div>
                          <p className="mt-1 text-[11px] leading-5 text-[#8ab8b0]">{card.desc}</p>
                        </button>
                      );
                    })}
                  </div>
                </section>
              ) : null}

              {isHydrating || isLoadingMessages ? (
                <div className="px px-card px-4 py-3 text-xs text-[#8ab8b0]">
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
                    onSelectTeachOption={(choice) => sendPrompt(choice)}
                    onStartScreenTeach={(pending) =>
                      window.vortexDesktop?.startTeachPick?.({
                        goal: pending?.goal || "",
                        candidates: pending?.candidates || [],
                      })
                    }
                    onRetry={() => retryMessage(message.id)}
                  />
                ))
              )}

              <AnimatePresence mode="popLayout">
                {liveActivity ? (
                  <CommandActivityBox key="live-act" activity={liveActivity} onDismiss={dismissActivity} />
                ) : showThinking ? (
                  <CommandActivityBox
                    key="thinking-act"
                    activity={{
                      phase: "thinking",
                      form: "sphere",
                      label: "Thinking...",
                      detail: "Analyzing your request",
                    }}
                  />
                ) : null}
              </AnimatePresence>
            </div>
          </div>

          {/* Bottom Roamies Ask-Bar Style Command Dock */}
          <div className="shrink-0 border-t border-dashed border-[#1d4a48] bg-[#051214]/95 px-6 py-3.5">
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
                      className="px px-btn px-2.5 py-1 text-[10.5px] text-[#b4d8d1]"
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
                {alwaysOnMic ? (
                  <span
                    style={{
                      "--bc":
                        sentinelStatus.state === "followup" || sentinelStatus.state === "accepted"
                          ? "#78ffe2"
                          : sentinelStatus.state === "muted" || sentinelStatus.state === "filtered"
                            ? "#ffd480"
                            : "#2f7c74",
                      "--fill": "#071a1c",
                    }}
                    className="px inline-flex items-center gap-2 px-3 py-1 text-[10.5px] text-[#b4d8d1]"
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

              <div
                style={{ "--bc": "#4fbfa9", "--fill": "rgba(5, 18, 20, 0.98)" }}
                className="px relative flex items-center gap-2.5 p-2 shadow-[0_8px_28px_rgba(0,0,0,0.5)]"
              >
                <span className="ml-2 h-[7px] w-[7px] shrink-0 bg-[#78ffe2] shadow-[0_0_8px_#78ffe2]" />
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
                  placeholder="Ask or command VORTEX — open Chrome, what's on screen, start focus mode..."
                  lang={resolveSpeechLanguage(speechLanguage)}
                  className="max-h-36 min-h-[38px] flex-1 resize-none bg-transparent px-1 py-2 text-[13px] leading-6 text-[#e8fffa] caret-[#78ffe2] outline-none placeholder:text-[#8ab8b0]"
                />

                <button
                  type="button"
                  onClick={submit}
                  disabled={!commandInput.trim() || isSending}
                  aria-label="Send command"
                  className="px px-btn px-btn-primary flex h-10 w-10 shrink-0 items-center justify-center"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
        </main>

        <LiveTelemetryRail
          security={security}
          telemetry={telemetry}
          coreState={coreState}
          coreForm={coreForm}
          coreGlyph={coreGlyph}
          companionLook={companionLook}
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
