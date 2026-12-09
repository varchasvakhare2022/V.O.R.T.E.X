import { useEffect, useRef } from "react";
import { sendPassiveListenAudio } from "@/services/chatService";

function downsampleTo16k(buffer, inputSampleRate) {
  if (inputSampleRate === 16000) return buffer;
  const ratio = inputSampleRate / 16000;
  const newLength = Math.max(1, Math.round(buffer.length / ratio));
  const result = new Float32Array(newLength);
  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < result.length) {
    const nextOffsetBuffer = Math.min(buffer.length, Math.round((offsetResult + 1) * ratio));
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer; i += 1) {
      accum += buffer[i];
      count += 1;
    }
    result[offsetResult] = count > 0 ? accum / count : 0;
    offsetResult += 1;
    offsetBuffer = nextOffsetBuffer;
  }
  return result;
}

function encodeWav16k(samples) {
  const numSamples = samples.length;
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeString = (offset, str) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeString(0, "RIFF");
  view.setUint32(4, 36 + numSamples * 2, true);
  writeString(8, "WAVE");
  writeString(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true);
  view.setUint32(28, 16000 * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, "data");
  view.setUint32(40, numSamples * 2, true);

  let offset = 44;
  for (let i = 0; i < numSamples; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }
  return new Blob([view], { type: "audio/wav" });
}

function concatFloat32(chunks) {
  let total = 0;
  for (const c of chunks) total += c.length;
  const out = new Float32Array(total);
  let pos = 0;
  for (const c of chunks) {
    out.set(c, pos);
    pos += c.length;
  }
  return out;
}

export function useAlwaysOnMic({
  enabled,
  deviceId,
  language = "hinglish",
  requireWakeWord = true,
  ttsCooldownUntilRef,
  onCommand,
  onWakeOnly,
  onSleep,
  onStatus,
}) {
  const callbacksRef = useRef({ onCommand, onWakeOnly, onSleep, onStatus });
  callbacksRef.current = { onCommand, onWakeOnly, onSleep, onStatus };

  const languageRef = useRef(language);
  languageRef.current = language;
  const requireWakeRef = useRef(requireWakeWord);
  requireWakeRef.current = requireWakeWord;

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

    const preRollChunks = [];
    let preRollSamples = 0;
    const MAX_PREROLL_SAMPLES = 16000 * 0.55;

    let isRecordingSpeech = false;
    let speechChunks = [];
    let speechSamples = 0;
    let voiceStreak = 0;
    let lastVoiceAt = 0;
    let noiseFloor = 0.008;

    const resetSegment = () => {
      isRecordingSpeech = false;
      speechChunks = [];
      speechSamples = 0;
      voiceStreak = 0;
    };

    const flushSegment = async (chunksToSend) => {
      if (processingInFlight || cancelled) return;
      const merged = concatFloat32(chunksToSend);
      if (merged.length < 16000 * 0.4) return;

      processingInFlight = true;
      callbacksRef.current.onStatus?.({ state: "analyzing", label: "Checking speech..." });
      try {
        const wavBlob = encodeWav16k(merged);
        const result = await sendPassiveListenAudio(wavBlob, {
          language: languageRef.current,
          requireWakeWord: requireWakeRef.current,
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
          if (reason === "speaker_mismatch") {
            callbacksRef.current.onStatus?.({
              state: "filtered",
              label: `Ignored non-owner voice (${Math.round((result.speaker_score || 0) * 100)}%)`,
              followupActive: result.followup_active,
            });
          } else if (reason === "casual_mention") {
            callbacksRef.current.onStatus?.({
              state: "filtered",
              label: "Ignored casual mention of Vortex",
              followupActive: result.followup_active,
            });
          } else if (reason === "no_wake_word" && result.transcript) {
            callbacksRef.current.onStatus?.({
              state: "filtered",
              label: "Background speech ignored (no 'Vortex' wake)",
              followupActive: result.followup_active,
            });
          } else {
            callbacksRef.current.onStatus?.({
              state: result.followup_active ? "followup" : "standby",
              label: result.followup_active
                ? `Listening window (${Math.ceil(result.followup_seconds_remaining || 10)}s)`
                : "Sentinel listening ('Vortex')",
              followupActive: result.followup_active,
            });
          }
        }
      } catch {
        // Ignore transient network errors while passive listening
      } finally {
        processingInFlight = false;
      }
    };

    const start = async () => {
      try {
        const constraints = deviceId
          ? {
              audio: {
                deviceId: { exact: deviceId },
                channelCount: 1,
                noiseSuppression: true,
                echoCancellation: true,
                autoGainControl: true,
              },
            }
          : {
              audio: {
                channelCount: 1,
                noiseSuppression: true,
                echoCancellation: true,
                autoGainControl: true,
              },
            };

        stream = await navigator.mediaDevices.getUserMedia(constraints);
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }

        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        audioCtx = new AudioCtx();
        sourceNode = audioCtx.createMediaStreamSource(stream);
        processorNode = audioCtx.createScriptProcessor(4096, 1, 1);
        const silentGain = audioCtx.createGain();
        silentGain.gain.value = 0;

        callbacksRef.current.onStatus?.({ state: "standby", label: "Sentinel listening ('Vortex')" });

        processorNode.onaudioprocess = (event) => {
          if (cancelled) return;
          const now = Date.now();
          const isTtsActive =
            Boolean(window.speechSynthesis?.speaking) ||
            now < (ttsCooldownUntilRef?.current || 0);

          if (isTtsActive) {
            resetSegment();
            preRollChunks.length = 0;
            preRollSamples = 0;
            return;
          }

          const raw = event.inputBuffer.getChannelData(0);
          const pcm16k = downsampleTo16k(raw, audioCtx.sampleRate);

          let sumSq = 0;
          for (let i = 0; i < pcm16k.length; i += 1) {
            sumSq += pcm16k[i] * pcm16k[i];
          }
          const rms = Math.sqrt(sumSq / Math.max(1, pcm16k.length));
          const speechThresh = Math.max(0.015, noiseFloor * 2.6);

          if (!isRecordingSpeech) {
            preRollChunks.push(pcm16k);
            preRollSamples += pcm16k.length;
            while (preRollSamples > MAX_PREROLL_SAMPLES && preRollChunks.length > 1) {
              const removed = preRollChunks.shift();
              preRollSamples -= removed.length;
            }

            if (rms > speechThresh) {
              voiceStreak += 1;
              if (voiceStreak >= 2 && !processingInFlight) {
                isRecordingSpeech = true;
                speechChunks = [...preRollChunks];
                speechSamples = preRollSamples;
                lastVoiceAt = now;
                callbacksRef.current.onStatus?.({ state: "hearing", label: "Hearing speech..." });
              }
            } else {
              voiceStreak = 0;
              noiseFloor = Math.min(0.03, Math.max(0.004, noiseFloor * 0.96 + rms * 0.04));
            }
            return;
          }

          speechChunks.push(pcm16k);
          speechSamples += pcm16k.length;
          if (rms > speechThresh * 0.85) {
            lastVoiceAt = now;
          }

          const silenceElapsed = now - lastVoiceAt;
          if (silenceElapsed >= 780 || speechSamples >= 16000 * 7.5) {
            const payload = speechChunks;
            resetSegment();
            flushSegment(payload);
          }
        };

        sourceNode.connect(processorNode);
        processorNode.connect(silentGain);
        silentGain.connect(audioCtx.destination);
      } catch {
        callbacksRef.current.onStatus?.({ state: "error", label: "Always-on mic unavailable" });
      }
    };

    start();

    return () => {
      cancelled = true;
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
