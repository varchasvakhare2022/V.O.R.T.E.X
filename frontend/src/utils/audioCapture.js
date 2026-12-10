export function downsampleTo16k(buffer, inputSampleRate) {
  if (!inputSampleRate || inputSampleRate === 16000) return buffer;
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

export function concatFloat32(chunks) {
  let total = 0;
  for (const chunk of chunks) total += chunk.length;
  const out = new Float32Array(total);
  let pos = 0;
  for (const chunk of chunks) {
    out.set(chunk, pos);
    pos += chunk.length;
  }
  return out;
}

export function computeRms(samples) {
  if (!samples || !samples.length) return 0;
  let sumSq = 0;
  for (let i = 0; i < samples.length; i += 1) {
    sumSq += samples[i] * samples[i];
  }
  return Math.sqrt(sumSq / samples.length);
}

export function encodeWav16k(samples) {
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

export async function getMicStreamWithFallback(deviceId, extraAudio = {}) {
  const baseAudio = {
    channelCount: 1,
    noiseSuppression: true,
    autoGainControl: true,
    ...extraAudio,
  };

  if (deviceId) {
    try {
      return await navigator.mediaDevices.getUserMedia({
        audio: {
          ...baseAudio,
          deviceId: { exact: deviceId },
        },
      });
    } catch (err) {
      const name = err?.name || "";
      if (name !== "OverconstrainedError" && name !== "NotFoundError" && name !== "ConstraintNotSatisfiedError") {
        throw err;
      }
    }
  }

  return navigator.mediaDevices.getUserMedia({ audio: baseAudio });
}

export async function startWavStreamRecorder({
  deviceId = "",
  echoCancellation = true,
  onLevel,
  onTrackMuteChange,
} = {}) {
  const stream = await getMicStreamWithFallback(deviceId, { echoCancellation });
  const track = stream.getAudioTracks()[0] || null;
  if (track) {
    onTrackMuteChange?.(Boolean(track.muted));
    track.onmute = () => onTrackMuteChange?.(true);
    track.onunmute = () => onTrackMuteChange?.(false);
  }
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const audioCtx = new AudioCtx();
  if (audioCtx.state === "suspended") {
    try {
      await audioCtx.resume();
    } catch {
      // Ignore resume errors
    }
  }

  const sourceNode = audioCtx.createMediaStreamSource(stream);
  const processorNode = audioCtx.createScriptProcessor(4096, 1, 1);
  const silentGain = audioCtx.createGain();
  silentGain.gain.value = 0;

  const chunks = [];
  let peakRms = 0;
  let closed = false;

  processorNode.onaudioprocess = (event) => {
    if (closed) return;
    const raw = event.inputBuffer.getChannelData(0);
    const pcm16k = downsampleTo16k(raw, audioCtx.sampleRate);
    const copy = new Float32Array(pcm16k.length);
    copy.set(pcm16k);
    chunks.push(copy);

    const rms = computeRms(copy);
    if (rms > peakRms) peakRms = rms;
    onLevel?.(rms);
  };

  sourceNode.connect(processorNode);
  processorNode.connect(silentGain);
  silentGain.connect(audioCtx.destination);

  const cleanup = () => {
    if (closed) return;
    closed = true;
    try {
      if (track) {
        track.onmute = null;
        track.onunmute = null;
      }
      processorNode.onaudioprocess = null;
      processorNode.disconnect();
      sourceNode.disconnect();
      silentGain.disconnect();
      audioCtx.close();
    } catch {
      // Ignore WebAudio teardown issues
    }
    stream.getTracks().forEach((t) => t.stop());
  };

  return {
    isTrackMuted() {
      return Boolean(track?.muted);
    },
    stop() {
      cleanup();
      const merged = concatFloat32(chunks);
      return {
        blob: encodeWav16k(merged),
        durationSec: merged.length / 16000,
        peakRms,
      };
    },
    cancel() {
      cleanup();
    },
  };
}
