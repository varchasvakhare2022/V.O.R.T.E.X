# vortex/core/identity.py

"""
IdentityManager for VORTEX.

- Handles face enrollment & verification using ONNXRuntime SCRFD + ArcFace (buffalo_l)
- Optionally handles voice enrollment & verification if resemblyzer is installed
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple
import threading

import cv2
import numpy as np
from numpy.linalg import norm

from .face_engine import FaceRecognitionEngine, cosine_similarity


try:
    from resemblyzer import VoiceEncoder  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    VoiceEncoder = None


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    return cosine_similarity(a, b)


class IdentityManager:
    """
    Manages biometric identity:
    - Face gallery & embeddings using ONNXRuntime SCRFD + ArcFace (buffalo_l)
    - Optional voiceprint using resemblyzer

    Files are stored in data_dir:
      - face_gallery.npz
      - faceprint.npy
      - voiceprint.npy
    """

    def __init__(self, audio_manager, logger, data_dir: Path | None = None):
        self.audio_manager = audio_manager
        self.logger = logger

        if data_dir is None:
            self.data_dir = Path(__file__).resolve().parents[2] / "data"
        else:
            self.data_dir = Path(data_dir)

        self.data_dir.mkdir(parents=True, exist_ok=True)

        self.voice_file = self.data_dir / "voiceprint.npy"
        self.face_file = self.data_dir / "faceprint.npy"

        self.voice_encoder = None
        self.voice_threshold = 0.75
        self.face_threshold = 0.45

        self.face_engine = FaceRecognitionEngine(
            data_dir=self.data_dir,
            repo_root=self.data_dir.parent,
            unlock_threshold=self.face_threshold,
            keepalive_threshold=0.37,
        )
        self._voice_lock = threading.Lock()

    # ---------- lazy model loading ----------

    def _ensure_voice_encoder(self):
        if VoiceEncoder is None:
            raise RuntimeError("resemblyzer is not installed in this environment.")
        with self._voice_lock:
            if self.voice_encoder is None:
                self.logger.info("Loading voice encoder (resemblyzer)...")
                self.voice_encoder = VoiceEncoder()
                self.logger.info("Voice encoder loaded.")

    # ---------- VOICE ENROLLMENT & VERIFY ----------

    def enroll_voice(self, samples: int = 5, duration_sec: float = 3.0):
        self._ensure_voice_encoder()
        enc = self.voice_encoder

        embeddings = []
        for i in range(samples):
            self.logger.info(f"Voice enrollment: recording sample {i + 1}/{samples}")
            audio, _sr = self.audio_manager.record_phrase(duration_sec=duration_sec)
            emb = enc.embed_utterance(audio)
            embeddings.append(emb)

        if not embeddings:
            raise RuntimeError("No voice embeddings collected.")

        mean_emb = np.mean(np.stack(embeddings, axis=0), axis=0)
        np.save(self.voice_file, mean_emb)
        self.logger.info(f"Voiceprint saved to {self.voice_file}")

    def has_voiceprint(self) -> bool:
        return self.voice_file.exists()

    def verify_voice(self, audio: np.ndarray, sample_rate: int) -> Tuple[bool, float]:
        if not self.voice_file.exists():
            self.logger.warning("No voiceprint enrolled yet.")
            return False, 0.0

        self._ensure_voice_encoder()
        enc = self.voice_encoder

        stored = np.load(self.voice_file)
        probe = enc.embed_utterance(audio)

        sim = cosine_sim(stored, probe)
        self.logger.info(f"Voice similarity: {sim:.3f}")
        return sim >= self.voice_threshold, sim

    # ---------- FACE ENROLLMENT & VERIFY ----------

    def enroll_face(self, frames: int = 10, camera_index: int = 0):
        ok, err = self.face_engine.ensure_models()
        if not ok:
            raise RuntimeError(err)

        cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(camera_index)
        if not cap.isOpened():
            raise RuntimeError("Could not open webcam for face enrollment.")

        embeddings = []
        labels = []
        try:
            collected = 0
            attempts = 0
            while collected < frames and attempts < frames * 12:
                attempts += 1
                ret, frame = cap.read()
                if not ret or frame is None:
                    continue
                face, _ = self.face_engine.detect_and_embed(frame)
                if face is None or face.embedding is None:
                    continue
                if face.sharpness < 25.0 or face.frontal_score < 0.45:
                    continue
                embeddings.append(face.embedding)
                labels.append(f"cli-sample-{collected + 1}")
                collected += 1
                if self.logger:
                    self.logger.info(f"Face enrollment: collected {collected}/{frames}")
        finally:
            cap.release()

        if not embeddings:
            raise RuntimeError("No usable face embeddings collected.")

        self.face_engine.add_gallery_embeddings(embeddings, labels, replace=True)
        if self.logger:
            self.logger.info(f"Faceprint gallery saved to {self.face_engine.gallery_file}")

    def has_faceprint(self) -> bool:
        return self.face_engine.has_enrolled_face()

    def verify_face_live(self, camera_index: int = 0, max_attempts: int = 10) -> Tuple[bool, float]:
        if not self.has_faceprint():
            if self.logger:
                self.logger.warning("No faceprint enrolled yet.")
            return False, 0.0

        cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(camera_index)
        if not cap.isOpened():
            if self.logger:
                self.logger.error("Could not open webcam for face verification.")
            return False, 0.0

        best_sim = -1.0
        ok = False
        try:
            for _ in range(max_attempts):
                ret, frame = cap.read()
                if not ret or frame is None:
                    continue
                res = self.face_engine.match_frame(frame, threshold=self.face_threshold)
                if not res.face_detected:
                    continue
                best_sim = max(best_sim, res.score)
                if self.logger:
                    self.logger.info(f"Face similarity attempt: {res.score:.3f}")
                if res.matched:
                    ok = True
                    break
        finally:
            cap.release()

        return ok, best_sim
