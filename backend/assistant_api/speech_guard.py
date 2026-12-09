from __future__ import annotations

from dataclasses import dataclass
import io
import json
from pathlib import Path
import re
import threading
import time
from typing import Optional

import av
import numpy as np
from django.conf import settings


WAKE_ALIASES = (
    "vortex",
    "vortax",
    "vertex",
    "fortex",
    "wartex",
    "vortix",
    "vortech",
    "vortek",
)
PREFIX_GREETINGS = r"(?:hey|ok|okay|hi|hello|listen|yo|sun|suno|oye|acha|achha|bhai)"
WAKE_GROUP = "(?:" + "|".join(WAKE_ALIASES) + ")"

PREFIX_WAKE_RE = re.compile(
    rf"^\s*(?:{PREFIX_GREETINGS}[\s,.:;!?-]+)?{WAKE_GROUP}\b[\s,.:;!?-]*(?P<cmd>.*)$",
    re.IGNORECASE,
)
SUFFIX_WAKE_RE = re.compile(
    rf"^(?P<cmd>.+?)[\s,.:;!?-]+(?:{PREFIX_GREETINGS}[\s,.:;!?-]+)?{WAKE_GROUP}[\s.!?]*$",
    re.IGNORECASE,
)
ANY_WAKE_RE = re.compile(rf"\b{WAKE_GROUP}\b", re.IGNORECASE)

SLEEP_PHRASES = (
    "stop listening",
    "go to sleep",
    "never mind",
    "nevermind",
    "that's all",
    "thats all",
    "band karo",
    "bas karo",
)

WHISPER_HALLUCINATIONS = {
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "bye",
    "bye.",
    "you",
    "you.",
    "...",
    "subtitles by",
    "amara.org",
}


def _l2_norm(vec: np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    denom = float(np.linalg.norm(arr))
    if denom <= 1e-9:
        return arr
    return (arr / denom).astype(np.float32)


def decode_audio_to_16k_mono(audio_bytes: bytes) -> tuple[np.ndarray, float]:
    """Decode compressed browser audio (webm/opus/wav/mp4) to 16kHz float32 mono."""
    if not audio_bytes:
        return np.empty(0, dtype=np.float32), 0.0

    container = av.open(io.BytesIO(audio_bytes))
    resampler = av.audio.resampler.AudioResampler(format="flt", layout="mono", rate=16000)
    chunks: list[np.ndarray] = []

    try:
        for frame in container.decode(audio=0):
            resampled = resampler.resample(frame)
            if resampled is None:
                continue
            frames_out = resampled if isinstance(resampled, list) else [resampled]
            for out_frame in frames_out:
                arr = out_frame.to_ndarray()
                if arr.ndim > 1:
                    arr = arr.reshape(-1)
                chunks.append(arr.astype(np.float32, copy=False))
    finally:
        container.close()

    if not chunks:
        return np.empty(0, dtype=np.float32), 0.0

    audio = np.concatenate(chunks, axis=0)
    duration = float(audio.size) / 16000.0
    return audio, duration


@dataclass
class DirectedParseResult:
    accepted: bool
    action: str  # command | wake_only | sleep | ignored
    command: str
    reason: str
    wake_detected: bool


def parse_directed_utterance(transcript: str, *, in_followup_window: bool = False) -> DirectedParseResult:
    """
    Distinguish commands directed at VORTEX from normal conversation, phone calls,
    or casual mentions of the word 'vortex' in the middle of background speech.
    """
    cleaned = " ".join((transcript or "").strip().split())
    lowered = cleaned.lower().strip(".,!?;:\"' ")
    if not lowered or lowered in WHISPER_HALLUCINATIONS or len(lowered) < 2:
        return DirectedParseResult(
            accepted=False,
            action="ignored",
            command="",
            reason="empty_or_filler",
            wake_detected=False,
        )

    if in_followup_window and any(phrase in lowered for phrase in SLEEP_PHRASES):
        return DirectedParseResult(
            accepted=True,
            action="sleep",
            command="",
            reason="sleep_command",
            wake_detected=False,
        )

    prefix_match = PREFIX_WAKE_RE.match(cleaned)
    if prefix_match:
        cmd = prefix_match.group("cmd").strip(" ,.:;!?-")
        if not cmd:
            return DirectedParseResult(
                accepted=True,
                action="wake_only",
                command="",
                reason="wake_phrase",
                wake_detected=True,
            )
        return DirectedParseResult(
            accepted=True,
            action="command",
            command=cmd,
            reason="prefix_wake",
            wake_detected=True,
        )

    suffix_match = SUFFIX_WAKE_RE.match(cleaned)
    if suffix_match:
        cmd = suffix_match.group("cmd").strip(" ,.:;!?-")
        if len(cmd.split()) >= 1 and cmd.lower() not in {"hey", "hi", "ok", "okay", "hello"}:
            return DirectedParseResult(
                accepted=True,
                action="command",
                command=cmd,
                reason="suffix_wake",
                wake_detected=True,
            )

    if ANY_WAKE_RE.search(cleaned):
        return DirectedParseResult(
            accepted=False,
            action="ignored",
            command="",
            reason="casual_mention",
            wake_detected=True,
        )

    if in_followup_window:
        # Avoid firing on 1-word conversational filler while follow-up window is active
        if lowered in {"hmm", "uh", "um", "yeah", "yes", "no", "ok", "okay", "haan", "achha", "acha", "thanks", "thank you"}:
            return DirectedParseResult(
                accepted=False,
                action="ignored",
                command="",
                reason="followup_filler",
                wake_detected=False,
            )
        return DirectedParseResult(
            accepted=True,
            action="command",
            command=cleaned,
            reason="followup_window",
            wake_detected=False,
        )

    return DirectedParseResult(
        accepted=False,
        action="ignored",
        command="",
        reason="no_wake_word",
        wake_detected=False,
    )


class VoiceIdentityService:
    """
    Speaker verification using Resemblyzer GE2E embeddings, compatible with data/voiceprint.npy
    and multi-sample data/voice_gallery.npz.
    """

    def __init__(self, *, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.voice_file = self.data_dir / "voiceprint.npy"
        self.gallery_file = self.data_dir / "voice_gallery.npz"
        self.config_file = self.data_dir / "voice_config.json"

        self._lock = threading.Lock()
        self._encoder = None
        self._gallery: Optional[np.ndarray] = None
        self._source: str = "none"
        self._staging: list[np.ndarray] = []

        cfg = self._load_config()
        self.guard_enabled: bool = bool(cfg.get("guard_enabled", True))
        self.threshold: float = float(cfg.get("threshold", getattr(settings, "VORTEX_VOICE_GUARD_THRESHOLD", 0.62)))

    def _load_config(self) -> dict:
        if not self.config_file.is_file():
            return {}
        try:
            return json.loads(self.config_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_config(self) -> None:
        self.config_file.write_text(
            json.dumps(
                {
                    "guard_enabled": self.guard_enabled,
                    "threshold": self.threshold,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def _ensure_encoder(self):
        if self._encoder is not None:
            return self._encoder
        with self._lock:
            if self._encoder is None:
                from resemblyzer import VoiceEncoder

                self._encoder = VoiceEncoder("cpu")
        return self._encoder

    def load_gallery(self) -> tuple[np.ndarray, str]:
        with self._lock:
            if self._gallery is not None:
                return self._gallery, self._source

            if self.gallery_file.is_file():
                try:
                    data = np.load(self.gallery_file, allow_pickle=False)
                    embs = np.asarray(data["embeddings"], dtype=np.float32)
                    if embs.ndim == 1:
                        embs = embs.reshape(1, -1)
                    if embs.size > 0:
                        self._gallery = np.stack([_l2_norm(row) for row in embs], axis=0)
                        self._source = "voice_gallery"
                        return self._gallery, self._source
                except Exception:
                    pass

            if self.voice_file.is_file():
                try:
                    vec = np.load(self.voice_file).astype(np.float32)
                    if vec.ndim == 1 and vec.size == 256:
                        self._gallery = _l2_norm(vec).reshape(1, 256)
                        self._source = "legacy_voiceprint"
                        return self._gallery, self._source
                except Exception:
                    pass

            self._gallery = np.empty((0, 256), dtype=np.float32)
            self._source = "none"
            return self._gallery, self._source

    def has_voiceprint(self) -> bool:
        gallery, _ = self.load_gallery()
        return gallery.shape[0] > 0

    def get_status(self) -> dict:
        gallery, source = self.load_gallery()
        return {
            "has_voiceprint": gallery.shape[0] > 0,
            "template_count": int(gallery.shape[0]),
            "profile_source": source,
            "staging_count": len(self._staging),
            "guard_enabled": self.guard_enabled,
            "threshold": round(self.threshold, 3),
        }

    def update_settings(self, *, guard_enabled: bool | None = None, threshold: float | None = None) -> dict:
        if guard_enabled is not None:
            self.guard_enabled = bool(guard_enabled)
        if threshold is not None:
            self.threshold = float(np.clip(float(threshold), 0.45, 0.85))
        self._save_config()
        return self.get_status()

    def embed_audio(self, audio_16k: np.ndarray) -> np.ndarray:
        from resemblyzer import preprocess_wav

        encoder = self._ensure_encoder()
        wav = preprocess_wav(audio_16k.astype(np.float32), source_sr=16000)
        if wav.size < 1600:
            wav = audio_16k.astype(np.float32)
        emb = encoder.embed_utterance(wav)
        return _l2_norm(emb)

    def verify_speaker(self, audio_16k: np.ndarray, duration_sec: float) -> tuple[bool, float]:
        gallery, _ = self.load_gallery()
        if gallery.shape[0] == 0 or not self.guard_enabled:
            return True, 1.0

        probe = self.embed_audio(audio_16k)
        sims = gallery @ probe
        best = float(np.max(sims))
        mean_emb = _l2_norm(np.mean(gallery, axis=0))
        centroid_sim = float(np.dot(mean_emb, probe))
        score = 0.7 * best + 0.3 * centroid_sim if gallery.shape[0] > 1 else best

        # Short utterances (<0.85s) have slightly higher GE2E variance; allow small margin
        eff_thresh = max(0.50, self.threshold - 0.06) if duration_sec < 0.85 else self.threshold
        return score >= eff_thresh, score

    def enroll_sample(self, audio_16k: np.ndarray, *, reset: bool = False) -> tuple[bool, str, dict]:
        rms = float(np.sqrt(np.mean(audio_16k ** 2))) if audio_16k.size else 0.0
        if audio_16k.size < 16000 * 0.9 or rms < 0.006:
            return False, "Speak clearly for at least 1.5 seconds closer to the mic.", self.get_status()

        emb = self.embed_audio(audio_16k)
        with self._lock:
            if reset:
                self._staging.clear()
            self._staging.append(emb)
            count = len(self._staging)
        return True, f"Voice sample #{count} captured.", self.get_status()

    def complete_enrollment(self, *, mode: str = "replace") -> tuple[bool, str, dict]:
        with self._lock:
            if not self._staging:
                return False, "Record at least 1 voice sample before saving.", self.get_status()
            new_arr = np.stack(self._staging, axis=0).astype(np.float32)
            self._staging.clear()

        existing, _ = self.load_gallery()
        if mode == "append" and existing.shape[0] > 0:
            merged = np.vstack([existing, new_arr])[-12:]
        else:
            merged = new_arr

        np.savez(self.gallery_file, embeddings=merged)
        np.save(self.voice_file, _l2_norm(np.mean(merged, axis=0)))
        with self._lock:
            self._gallery = merged
            self._source = "voice_gallery"
        return True, f"Saved voice profile ({merged.shape[0]} samples).", self.get_status()

    def reset_profile(self) -> dict:
        with self._lock:
            self._staging.clear()
            self._gallery = np.empty((0, 256), dtype=np.float32)
            self._source = "none"
            if self.gallery_file.exists():
                self.gallery_file.unlink()
            if self.voice_file.exists():
                self.voice_file.unlink()
        return self.get_status()


class AlwaysOnSpeechService:
    """
    Combines fast Whisper transcription, hallucination rejection, wake-phrase/direct-address
    filtering, active follow-up window, and owner speaker verification.
    """

    def __init__(self) -> None:
        self._model = None
        self._model_lock = threading.Lock()
        self._followup_until: float = 0.0
        self.voice_id = VoiceIdentityService(data_dir=Path(settings.REPO_ROOT) / "data")

    def _get_wake_model(self):
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    from faster_whisper import WhisperModel

                    model_name = getattr(settings, "VORTEX_WAKE_STT_MODEL", "tiny")
                    self._model = WhisperModel(
                        model_name,
                        device=settings.VORTEX_STT_DEVICE,
                        compute_type=settings.VORTEX_STT_COMPUTE_TYPE,
                    )
        return self._model

    def is_followup_active(self) -> bool:
        return time.time() < self._followup_until

    def extend_followup(self, seconds: float | None = None) -> float:
        dur = float(seconds or getattr(settings, "VORTEX_WAKE_FOLLOWUP_SECONDS", 12.0))
        self._followup_until = time.time() + dur
        return dur

    def clear_followup(self) -> None:
        self._followup_until = 0.0

    def process_passive_audio(
        self,
        *,
        audio_bytes: bytes,
        language_hint: str = "hinglish",
        require_wake_word: bool = True,
        camera_presence: str = "owner",
    ) -> dict:
        audio_16k, duration = decode_audio_to_16k_mono(audio_bytes)
        rms = float(np.sqrt(np.mean(audio_16k ** 2))) if audio_16k.size else 0.0

        if duration < 0.35 or rms < 0.004:
            return {
                "accepted": False,
                "action": "ignored",
                "reason": "too_quiet_or_short",
                "transcript": "",
                "command": "",
                "speaker_ok": True,
                "speaker_score": 1.0,
                "followup_active": self.is_followup_active(),
            }

        # Reject passive mic triggers when a stranger is visibly sitting at the webcam
        if camera_presence == "unknown":
            return {
                "accepted": False,
                "action": "ignored",
                "reason": "unknown_face_present",
                "transcript": "",
                "command": "",
                "speaker_ok": False,
                "speaker_score": 0.0,
                "followup_active": False,
            }

        model = self._get_wake_model()
        lang = None if language_hint in {"hinglish", "mixed", "auto"} else ("hi" if "hi" in language_hint.lower() else "en")
        segments, _info = model.transcribe(
            audio_16k,
            task="transcribe",
            language=lang,
            beam_size=2,
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt=(
                "Vortex, Hey Vortex, Ok Vortex, open Chrome, lock laptop, increase volume, "
                "check battery, search the web, kya time hua hai, remember that."
            ),
        )

        kept_texts: list[str] = []
        for seg in segments:
            if getattr(seg, "no_speech_prob", 0.0) > 0.72:
                continue
            if getattr(seg, "avg_logprob", 0.0) < -1.35:
                continue
            txt = seg.text.strip()
            if txt:
                kept_texts.append(txt)

        transcript = " ".join(kept_texts).strip()
        if not transcript:
            return {
                "accepted": False,
                "action": "ignored",
                "reason": "low_speech_confidence",
                "transcript": "",
                "command": "",
                "speaker_ok": True,
                "speaker_score": 1.0,
                "followup_active": self.is_followup_active(),
            }

        in_window = (not require_wake_word) or self.is_followup_active()
        parsed = parse_directed_utterance(transcript, in_followup_window=in_window)

        if not parsed.accepted:
            return {
                "accepted": False,
                "action": parsed.action,
                "reason": parsed.reason,
                "transcript": transcript,
                "command": "",
                "speaker_ok": True,
                "speaker_score": 1.0,
                "followup_active": self.is_followup_active(),
            }

        # Verify speaker voiceprint if enrolled and enabled
        speaker_ok, speaker_score = self.voice_id.verify_speaker(audio_16k, duration)
        if not speaker_ok:
            return {
                "accepted": False,
                "action": "ignored",
                "reason": "speaker_mismatch",
                "transcript": transcript,
                "command": "",
                "speaker_ok": False,
                "speaker_score": round(speaker_score, 3),
                "followup_active": self.is_followup_active(),
            }

        if parsed.action == "sleep":
            self.clear_followup()
        elif parsed.action in {"wake_only", "command"}:
            self.extend_followup()

        return {
            "accepted": True,
            "action": parsed.action,
            "reason": parsed.reason,
            "transcript": transcript,
            "command": parsed.command,
            "speaker_ok": True,
            "speaker_score": round(speaker_score, 3),
            "followup_active": self.is_followup_active(),
            "followup_seconds_remaining": max(0.0, round(self._followup_until - time.time(), 1)),
        }


_always_on_speech: Optional[AlwaysOnSpeechService] = None
_speech_guard_lock = threading.Lock()


def get_always_on_speech_service() -> AlwaysOnSpeechService:
    global _always_on_speech
    if _always_on_speech is None:
        with _speech_guard_lock:
            if _always_on_speech is None:
                _always_on_speech = AlwaysOnSpeechService()
    return _always_on_speech
