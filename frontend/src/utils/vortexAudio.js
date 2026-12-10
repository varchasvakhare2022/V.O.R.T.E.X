// Soft 8-bit chiptune WebAudio cues inspired by Roamies' sfx.js:
// clean triangle + pulse voices routed through a 4.8kHz low-pass filter.

let sharedRig = null;

function getRig() {
  if (typeof window === "undefined") return null;
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return null;

  if (!sharedRig || sharedRig.ac.state === "closed") {
    const ac = new AudioCtx();
    const lp = ac.createBiquadFilter();
    lp.type = "lowpass";
    lp.frequency.value = 4800;
    lp.Q.value = 0.4;

    const out = ac.createGain();
    out.gain.value = 0.14;
    out.connect(lp);
    lp.connect(ac.destination);

    const pulseWave = (duty) => {
      const n = 24;
      const re = new Float32Array(n + 1);
      const im = new Float32Array(n + 1);
      for (let k = 1; k <= n; k += 1) {
        re[k] = (2 * Math.sin(Math.PI * k * duty)) / (Math.PI * k);
      }
      return ac.createPeriodicWave(re, im);
    };

    sharedRig = {
      ac,
      out,
      p25: pulseWave(0.25),
      p12: pulseWave(0.125),
    };
  }

  if (sharedRig.ac.state === "suspended") {
    sharedRig.ac.resume().catch(() => {});
  }
  return sharedRig;
}

function playNotes(notes) {
  try {
    const rig = getRig();
    if (!rig) return;
    const { ac, out, p25, p12 } = rig;
    const base = ac.currentTime + 0.01;

    for (const { f0, f1, offset = 0, dur = 0.11, vol = 0.35, wave = "triangle", steps = 0 } of notes) {
      const osc = ac.createOscillator();
      if (wave === "p25") osc.setPeriodicWave(p25);
      else if (wave === "p12") osc.setPeriodicWave(p12);
      else osc.type = wave;

      const t0 = base + offset;
      osc.frequency.setValueAtTime(f0, t0);
      if (f1) {
        if (steps) {
          for (let i = 1; i <= steps; i += 1) {
            osc.frequency.setValueAtTime(f0 + ((f1 - f0) * i) / steps, t0 + (dur * 0.8 * i) / steps);
          }
        } else {
          osc.frequency.exponentialRampToValueAtTime(f1, t0 + dur);
        }
      }

      const g = ac.createGain();
      g.gain.setValueAtTime(0.0001, t0);
      g.gain.linearRampToValueAtTime(vol, t0 + 0.006);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);

      osc.connect(g);
      g.connect(out);
      osc.start(t0);
      osc.stop(t0 + dur + 0.04);
    }
  } catch {
    // Never interrupt primary UI flow when audio autoplay isn't unlocked yet
  }
}

export const vortexCues = {
  wake() {
    playNotes([
      { wave: "p25", f0: 523.25, f1: 783.99, steps: 2, dur: 0.12, vol: 0.28 },
    ]);
  },
  unlock() {
    playNotes([
      { wave: "p25", f0: 523.25, offset: 0, dur: 0.09, vol: 0.28 },
      { wave: "p25", f0: 659.25, offset: 0.065, dur: 0.09, vol: 0.28 },
      { wave: "triangle", f0: 783.99, offset: 0.13, dur: 0.18, vol: 0.38 },
    ]);
  },
  action() {
    playNotes([
      { wave: "p12", f0: 680, f1: 980, steps: 2, dur: 0.075, vol: 0.22 },
    ]);
  },
  complete() {
    playNotes([
      { wave: "triangle", f0: 659.25, offset: 0, dur: 0.08, vol: 0.3 },
      { wave: "p25", f0: 1046.5, offset: 0.06, dur: 0.12, vol: 0.26 },
    ]);
  },
  standby() {
    playNotes([
      { wave: "triangle", f0: 580, f1: 390, steps: 2, dur: 0.12, vol: 0.24 },
    ]);
  },
  alert() {
    playNotes([
      { wave: "p25", f0: 392, offset: 0, dur: 0.11, vol: 0.32 },
      { wave: "p25", f0: 329.63, offset: 0.12, dur: 0.16, vol: 0.32 },
    ]);
  },
  tick() {
    playNotes([
      { wave: "p12", f0: 920, dur: 0.04, vol: 0.18 },
    ]);
  },
};
