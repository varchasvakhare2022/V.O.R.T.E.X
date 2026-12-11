import { useEffect, useRef } from "react";
import { sendPassiveListenAudio } from "@/services/chatService";
import {
  computeRms,
  concatFloat32,
  downsampleTo16k,
  encodeWav16k,
  getMicStreamWithFallback,
} from "@/utils/audioCapture";

function standbyLabelFor(mode) {
  if (mode === "strict") return "Listening for 'Vortex'";
  if (mode === "open") return "Open Mic always active";
  return "Always listening — say any command";
}

export function useAlwaysOnMic({
  enabled,
  paused = false,
  deviceId,
  language = "hinglish",
  requireWakeWord = true,
  listenMode = "smart",
  ttsCooldownUntilRef,
  onCommand,
  onWakeOnly,
  onSleep,
  onBargeIn,
  onStatus,
  onAudioLevel,
}) {
  const callbacksRef = useRef({ onCommand, onWakeOnly, onSleep, onBargeIn, onStatus, onAudioLevel });
  callbacksRef.current = { onCommand, onWakeOnly, onSleep, onBargeIn, onStatus, onAudioLevel };

  const languageRef = useRef(language);
  languageRef.current = language;
  const requireWakeRef = useRef(requireWakeWord);
  requireWakeRef.current = requireWakeWord;
  const listenModeRef = useRef(listenMode);
  listenModeRef.current = listenMode;
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  useEffect(() => {
    if (!enabled || typeof window === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      return undefined;
    }

    let cancelled = false;
    let stream = null;
    let audioCtx = null;
    let sourceNode = null;
    let processorNode = null;
    let processingInFlight = false;
    const queuedSegments = [];

    const preRollChunks = [];
    let preRollSamples = 0;
    const MAX_PREROLL_SAMPLES = 16000 * 0.75;

    let isRecordingSpeech = false;
    let speechChunks = [];
    let speechSamples = 0;
    let speechPeakRms = 0;
    let voicedChunks = 0;
    let voiceStreak = 0;
    let bargeStreak = 0;
    let wasSynthSpeaking = false;
    let ttsStartedAt = 0;
    let lastVoiceAt = 0;
    let noiseFloor = 0.0018;

    const resetSegment = () => {
      isRecordingSpeech = false;
      speechChunks = [];
      speechSamples = 0;
      speechPeakRms = 0;
      voicedChunks = 0;
      voiceStreak = 0;
    };

    const flushSegment = async (chunksToSend) => {
      if (cancelled) return;
      if (processingInFlight) {
        if (queuedSegments.length >= 2) {
          queuedSegments.shift();
        }
        queuedSegments.push(chunksToSend);
        return;
      }

      const merged = concatFloat32(chunksToSend);
      if (merged.length < 16000 * 0.28) return;

      processingInFlight = true;
      callbacksRef.current.onStatus?.({ state: "analyzing", label: "Identifying command..." });
      try {
        const wavBlob = encodeWav16k(merged);
        const curMode = listenModeRef.current || (requireWakeRef.current ? "smart" : "open");
        const result = await sendPassiveListenAudio(wavBlob, {
          language: languageRef.current,
          requireWakeWord: curMode !== "open",
          listenMode: curMode,
        });
        if (cancelled) return;

        if (result.accepted) {
          if (result.action === "wake_only") {
            callbacksRef.current.onWakeOnly?.(result);
          } else if (result.action === "sleep") {
            callbacksRef.current.onSleep?.(result);
          } else if (result.action === "command" && result.command) {
            callbacksRef.current.onCommand?.(result.command, result);
          }
        } else {
          const reason = result.reason || "ignored";
          const heardRaw = String(result.transcript || "").trim();
          const heardShort = heardRaw.length > 34 ? `${heardRaw.slice(0, 31)}...` : heardRaw;
          if (reason === "speaker_mismatch") {
            const legacyHint = result.profile_source === "legacy_voiceprint" ? " · Re-enroll in Voice Lab" : "";
            const heardNote = heardShort ? ` ["${heardShort}"]` : "";
            callbacksRef.current.onStatus?.({
              state: "filtered",
              label: `Voice ID rejected (${Math.round((result.speaker_score || 0) * 100)}%)${heardNote}${legacyHint}`,
              followupActive: result.followup_active,
            });
          } else if (reason === "casual_mention") {
            callbacksRef.current.onStatus?.({
              state: "filtered",
              label: heardShort ? `Casual chatter: "${heardShort}"` : "Ignored casual mention of Vortex",
              followupActive: result.followup_active,
            });
          } else if (reason === "no_wake_word" && heardShort) {
            callbacksRef.current.onStatus?.({
              state: "filtered",
              label:
                curMode === "strict"
                  ? `Ignored (no wake): "${heardShort}"`
                  : `Not a command: "${heardShort}"`,
              followupActive: result.followup_active,
            });
          } else if (reason === "unknown_face_present") {
            callbacksRef.current.onStatus?.({
              state: "filtered",
              label: "Unrecognized face on camera — voice paused",
              followupActive: false,
            });
          } else {
            callbacksRef.current.onStatus?.({
              state: result.followup_active ? "followup" : "standby",
              label: result.followup_active
                ? `Listening window (${Math.ceil(result.followup_seconds_remaining || 10)}s)`
                : standbyLabelFor(curMode),
              followupActive: result.followup_active,
            });
          }
        }
      } catch {
        // Ignore transient network errors while passive listening
      } finally {
        processingInFlight = false;
        const pending = queuedSegments.shift() || null;
        if (pending && !cancelled) {
          flushSegment(pending);
        }
      }
    };

    const start = async () => {
      try {
        stream = await getMicStreamWithFallback(deviceId, { echoCancellation: true });
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }

        const track = stream.getAudioTracks()[0] || null;
        if (track) {
          if (track.muted) {
            callbacksRef.current.onStatus?.({
              state: "muted",
              label: "Windows mic is muted",
            });
          }
          track.onmute = () => {
            callbacksRef.current.onStatus?.({
              state: "muted",
              label: "Windows mic is muted",
            });
          };
          track.onunmute = () => {
            callbacksRef.current.onStatus?.({
              state: "standby",
              label: standbyLabelFor(listenModeRef.current || "smart"),
            });
          };
        }

        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        audioCtx = new AudioCtx();
        if (audioCtx.state === "suspended") {
          try {
            await audioCtx.resume();
          } catch {
            // Ignore resume failures
          }
        }
        sourceNode = audioCtx.createMediaStreamSource(stream);
        processorNode = audioCtx.createScriptProcessor(4096, 1, 1);
        const silentGain = audioCtx.createGain();
        silentGain.gain.value = 0;

        callbacksRef.current.onStatus?.({
          state: "standby",
          label: standbyLabelFor(listenModeRef.current || "smart"),
        });

        let lastUiLevelAt = 0;
        const keepaliveTimer = setInterval(() => {
          if (!cancelled && audioCtx && audioCtx.state === "suspended") {
            audioCtx.resume().catch(() => {});
          }
        }, 2000);

        processorNode.onaudioprocess = (event) => {
          if (cancelled) return;
          const now = Date.now();
          if (pausedRef.current) {
            bargeStreak = 0;
            resetSegment();
            preRollChunks.length = 0;
            preRollSamples = 0;
            callbacksRef.current.onAudioLevel?.(0);
            return;
          }

          const raw = event.inputBuffer.getChannelData(0);
          const pcm16k = downsampleTo16k(raw, audioCtx.sampleRate);
          const copy = new Float32Array(pcm16k.length);
          copy.set(pcm16k);
          const rms = computeRms(copy);

          const synthSpeaking = Boolean(window.speechSynthesis?.speaking);
          if (synthSpeaking && !wasSynthSpeaking) {
            ttsStartedAt = now;
          }
          wasSynthSpeaking = synthSpeaking;
          const inCooldown = now < (ttsCooldownUntilRef?.current || 0);

          if (synthSpeaking || inCooldown) {
            // Allow browser WebRTC echo cancellation ~900ms to lock onto TTS output and require
            // clearly loud close-mic speech so VORTEX's own speakers never self-cancel mid-sentence.
            const pastAecWarmup = synthSpeaking && now - ttsStartedAt >= 900;
            if (pastAecWarmup && callbacksRef.current.onBargeIn) {
              const bargeThresh = Math.min(0.16, Math.max(0.08, noiseFloor * 14.0));
              if (rms > bargeThresh) {
                bargeStreak += 1;
                if (bargeStreak >= 5) {
                  bargeStreak = 0;
                  if (ttsCooldownUntilRef) ttsCooldownUntilRef.current = 0;
                  callbacksRef.current.onBargeIn();
                  isRecordingSpeech = true;
                  speechChunks = [copy];
                  speechSamples = copy.length;
                  speechPeakRms = rms;
                  lastVoiceAt = now;
                  callbacksRef.current.onStatus?.({ state: "hearing", label: "Interrupted · listening..." });
                  return;
                }
              } else {
                bargeStreak = 0;
              }
            } else {
              bargeStreak = 0;
            }
            resetSegment();
            preRollChunks.length = 0;
            preRollSamples = 0;
            callbacksRef.current.onAudioLevel?.(0);
            return;
          }

          bargeStreak = 0;
          const speechThresh = Math.max(0.0052, noiseFloor * 3.0);

          if (now - lastUiLevelAt >= 55) {
            lastUiLevelAt = now;
            const normLevel = Math.min(
              1,
              Math.max(0, (rms - noiseFloor * 0.8) / Math.max(0.006, noiseFloor * 6.5)),
            );
            callbacksRef.current.onAudioLevel?.(normLevel);
          }

          if (!isRecordingSpeech) {
            preRollChunks.push(copy);
            preRollSamples += copy.length;
            while (preRollSamples > MAX_PREROLL_SAMPLES && preRollChunks.length > 1) {
              const removed = preRollChunks.shift();
              preRollSamples -= removed.length;
            }

            if (rms > speechThresh) {
              // Require 3 sustained frames (~250ms) so single mouse/keyboard clicks never trigger Whisper
              voiceStreak += 1;
              if (voiceStreak >= 3) {
                isRecordingSpeech = true;
                speechChunks = [...preRollChunks];
                speechSamples = preRollSamples;
                speechPeakRms = rms;
                voicedChunks = 3;
                lastVoiceAt = now;
                callbacksRef.current.onStatus?.({ state: "hearing", label: "Hearing voice..." });
              }
            } else {
              voiceStreak = 0;
              noiseFloor = Math.min(0.012, Math.max(0.0003, noiseFloor * 0.95 + rms * 0.05));
            }
            return;
          }

          speechChunks.push(copy);
          speechSamples += copy.length;
          if (rms > speechPeakRms) speechPeakRms = rms;
          if (rms > speechThresh) voicedChunks += 1;
          if (rms > Math.max(0.0036, speechThresh * 0.85)) {
            lastVoiceAt = now;
          }

          const silenceElapsed = now - lastVoiceAt;
          if (silenceElapsed >= 560 || speechSamples >= 16000 * 7.5) {
            const payload = speechChunks;
            const peakWasSpeech =
              speechPeakRms >= Math.max(0.0072, noiseFloor * 3.2) && voicedChunks >= 2;
            resetSegment();
            if (peakWasSpeech) {
              flushSegment(payload);
            } else {
              callbacksRef.current.onStatus?.({
                state: "standby",
                label: standbyLabelFor(listenModeRef.current || "smart"),
              });
            }
          }
        };

        sourceNode.connect(processorNode);
        processorNode.connect(silentGain);
        silentGain.connect(audioCtx.destination);

        return () => {
          clearInterval(keepaliveTimer);
        };
      } catch (err) {
        callbacksRef.current.onStatus?.({
          state: "error",
          label: err?.message ? `Mic unavailable: ${err.message}` : "Always-on mic unavailable",
        });
      }
      return undefined;
    };

    let cleanupKeepalive = null;
    start().then((fn) => {
      cleanupKeepalive = fn;
    });

    return () => {
      cancelled = true;
      queuedSegments.length = 0;
      cleanupKeepalive?.();
      callbacksRef.current.onAudioLevel?.(0);
      try {
        processorNode?.disconnect();
        sourceNode?.disconnect();
        audioCtx?.close();
      } catch {
        // Ignore teardown failures
      }
      stream?.getTracks?.().forEach((t) => t.stop());
    };
  }, [enabled, deviceId, ttsCooldownUntilRef]);
}
