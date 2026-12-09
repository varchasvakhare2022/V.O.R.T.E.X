// Subtle Web Audio tactile cues for V.O.R.T.E.X presence transitions.
// Uses pure synthesized oscillators so zero external audio files are needed.

let sharedAudioCtx = null;

function getCtx() {
  if (typeof window === "undefined") return null;
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return null;
  if (!sharedAudioCtx || sharedAudioCtx.state === "closed") {
    sharedAudioCtx = new AudioCtx();
  }
  if (sharedAudioCtx.state === "suspended") {
    sharedAudioCtx.resume().catch(() => {});
  }
  return sharedAudioCtx;
}

function playToneSequence(notes) {
  try {
    const ctx = getCtx();
    if (!ctx) return;
    const baseTime = ctx.currentTime + 0.01;

    for (const { freq, offset = 0, duration = 0.14, gain = 0.045, type = "sine", slideTo } of notes) {
      const osc = ctx.createOscillator();
      const amp = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, baseTime + offset);
      if (slideTo) {
        osc.frequency.exponentialRampToValueAtTime(slideTo, baseTime + offset + duration);
      }

      amp.gain.setValueAtTime(0.0001, baseTime + offset);
      amp.gain.exponentialRampToValueAtTime(gain, baseTime + offset + 0.018);
      amp.gain.exponentialRampToValueAtTime(0.0001, baseTime + offset + duration);

      osc.connect(amp);
      amp.connect(ctx.destination);
      osc.start(baseTime + offset);
      osc.stop(baseTime + offset + duration + 0.02);
    }
  } catch {
    // Never interrupt primary UI flow if browser audio is blocked
  }
}

export const vortexCues = {
  wake() {
    playToneSequence([
      { freq: 523.25, offset: 0, duration: 0.11, gain: 0.05, type: "sine" },
      { freq: 783.99, offset: 0.075, duration: 0.18, gain: 0.055, type: "triangle" },
    ]);
  },
  unlock() {
    playToneSequence([
      { freq: 440, offset: 0, duration: 0.12, gain: 0.04, type: "sine" },
      { freq: 554.37, offset: 0.07, duration: 0.13, gain: 0.045, type: "sine" },
      { freq: 659.25, offset: 0.14, duration: 0.22, gain: 0.055, type: "triangle" },
    ]);
  },
  action() {
    playToneSequence([
      { freq: 640, slideTo: 860, offset: 0, duration: 0.09, gain: 0.032, type: "sine" },
    ]);
  },
  complete() {
    playToneSequence([
      { freq: 587.33, offset: 0, duration: 0.09, gain: 0.03, type: "sine" },
      { freq: 880, offset: 0.06, duration: 0.14, gain: 0.035, type: "sine" },
    ]);
  },
  standby() {
    playToneSequence([
      { freq: 620, slideTo: 420, offset: 0, duration: 0.15, gain: 0.035, type: "sine" },
    ]);
  },
  alert() {
    playToneSequence([
      { freq: 392, offset: 0, duration: 0.14, gain: 0.05, type: "triangle" },
      { freq: 349.23, offset: 0.16, duration: 0.18, gain: 0.05, type: "triangle" },
    ]);
  },
};
