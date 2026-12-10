from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time
from typing import Optional

import cv2
import numpy as np
from django.conf import settings

from vortex.core.face_engine import (
    FaceMatchResult,
    FaceRecognitionEngine,
    analyze_frame_quality,
    l2_normalize,
)
from vortex.core.liveness import (
    ChallengeStepResult,
    FacialGeometry,
    LivenessChallengeTracker,
    PassiveSpoofDetector,
    PassiveSpoofResult,
)


DEFAULT_CONFIG_PATH = Path(settings.REPO_ROOT) / "data" / "security_config.json"


@dataclass
class SecurityConfig:
    pin_hash: str = ""
    pin_salt: str = ""
    unlock_threshold: float = float(getattr(settings, "VORTEX_FACE_UNLOCK_THRESHOLD", 0.48))
    keepalive_threshold: float = float(getattr(settings, "VORTEX_FACE_KEEPALIVE_THRESHOLD", 0.39))
    absence_lock_seconds: float = float(getattr(settings, "VORTEX_FACE_ABSENCE_LOCK_SECONDS", 8.0))
    unlock_frames_required: int = int(getattr(settings, "VORTEX_FACE_UNLOCK_FRAMES", 2))
    intruder_frames_required: int = int(getattr(settings, "VORTEX_FACE_INTRUDER_FRAMES", 3))
    camera_index: int = int(getattr(settings, "VORTEX_CAMERA_INDEX", 0))
    lock_on_startup: bool = bool(getattr(settings, "VORTEX_LOCK_ON_STARTUP", True))
    continuous_guard_enabled: bool = True
    strict_liveness: bool = True
    liveness_mode: str = str(getattr(settings, "VORTEX_LIVENESS_MODE", "challenge"))


def _hash_pin(pin: str, salt_hex: str) -> str:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        pin.encode("utf-8"),
        bytes.fromhex(salt_hex),
        200_000,
    )
    return dk.hex()


def open_webcam(camera_index: int = 0) -> Optional[cv2.VideoCapture]:
    backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY] if sys.platform == "win32" else [cv2.CAP_ANY]
    for backend in backends:
        cap = cv2.VideoCapture(camera_index, backend)
        if cap is not None and cap.isOpened():
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            # Read immediately without forcing FOURCC renegotiation (avoids 5s DirectShow stall)
            ok_read = False
            for _ in range(3):
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    ok_read = True
                    break
                time.sleep(0.03)
            if ok_read:
                return cap
            cap.release()
        elif cap is not None:
            cap.release()
    return None


class SecurityGuardianService:
    """
    24/7 continuous webcam face verification and desktop lock state controller.
    """

    def __init__(self, *, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else Path(settings.REPO_ROOT) / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "security_config.json"

        self._config_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._frame_lock = threading.Lock()
        self._enroll_lock = threading.Lock()

        self.config = self._load_config()
        self.engine = FaceRecognitionEngine(
            data_dir=self.data_dir,
            models_dir=getattr(settings, "VORTEX_FACE_MODELS_DIR", "") or None,
            repo_root=Path(settings.REPO_ROOT),
            unlock_threshold=self.config.unlock_threshold,
            keepalive_threshold=self.config.keepalive_threshold,
        )

        # Runtime state
        has_face = self.engine.has_enrolled_face()
        has_pin = bool(self.config.pin_hash)
        should_lock = bool(
            getattr(settings, "VORTEX_SECURITY_ENABLED", True)
            and self.config.lock_on_startup
            and (has_face or has_pin)
        )

        self.state: str = "LOCKED" if should_lock else "UNLOCKED"
        self.lock_reason: str = "startup_lock" if should_lock else ""
        self.last_message: str = (
            "Face verification required to unlock laptop."
            if should_lock
            else "Security guard ready. Enroll your face and backup PIN."
        )
        self.camera_available: bool = False
        self.camera_obstructed: bool = False
        self.models_ready: bool = False
        self.models_error: str = ""

        self.last_score: float = 0.0
        self.last_best_template_score: float = 0.0
        self.last_det_score: float = 0.0
        self.last_sharpness: float = 0.0
        self.last_frontal_score: float = 0.0
        self.last_brightness: float = 0.0
        self.last_contrast: float = 0.0
        self.last_enhancement: str = "none"
        self.last_quality_warning: str = ""
        self.last_bbox: Optional[list[int]] = None
        self.face_detected: bool = False
        self.presence_status: str = "initializing"  # owner | unknown | absent | obstructed | unavailable

        self.last_owner_seen_at: float = time.time()
        self.last_scan_at: float = 0.0
        self.unlocked_at: float = 0.0 if should_lock else time.time()
        self.locked_at: float = time.time() if should_lock else 0.0

        self._owner_unlock_streak: int = 0
        self._intruder_streak: int = 0
        self._dark_streak: int = 0
        self._frozen_streak: int = 0
        self._prev_gray_small: Optional[np.ndarray] = None
        self._motion_energy: float = 0.0

        self._pin_failures: int = 0
        self._pin_cooldown_until: float = 0.0

        self._enrolling_until: float = 0.0
        self._staging_embeddings: list[tuple[np.ndarray, str]] = []

        self._event_seq: int = 1 if should_lock else 0
        self._last_event_kind: str = "startup_lock" if should_lock else ""
        self._last_event_speech: str = (
            "VORTEX security active. Scanning your face to unlock." if should_lock else ""
        )
        self._absence_warned: bool = False
        self._intruder_warned: bool = False

        self._latest_raw_frame: Optional[np.ndarray] = None
        self._latest_jpeg: Optional[bytes] = None
        self._latest_overlay_jpeg: Optional[bytes] = None
        self._frame_seq: int = 0
        self._cached_match: Optional[FaceMatchResult] = None

        self.spoof_detector = PassiveSpoofDetector()
        self.liveness_challenge = LivenessChallengeTracker(timeout_seconds=7.5)
        self.last_passive_spoof: PassiveSpoofResult = PassiveSpoofResult(False, 0.0, 0.0, 0.0, 0.0)
        self.last_geometry: Optional[FacialGeometry] = None
        self.last_challenge_status: dict = {
            "active": False,
            "action": "",
            "prompt": "",
            "progress": 0.0,
            "seconds_left": 0.0,
        }
        self._spoof_streak: int = 0
        self._liveness_cooldown_until: float = 0.0
        self._last_spoof_speech_at: float = 0.0
        self._last_challenge_speech_at: float = 0.0
        self._challenge_absent_since: float = 0.0
        self._unlocked_static_since: float = 0.0
        self._unlocked_ear_history: list[float] = []
        self._unlocked_pose_history: list[tuple[float, float]] = []

        self._running: bool = False
        self._grab_thread: Optional[threading.Thread] = None
        self._thread: Optional[threading.Thread] = None

    # ---------- Config persistence ----------

    def _load_config(self) -> SecurityConfig:
        cfg = SecurityConfig()
        if not self.config_path.is_file():
            return cfg
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            for key in asdict(cfg).keys():
                if key in raw:
                    setattr(cfg, key, raw[key])
        except Exception:
            pass
        return cfg

    def _save_config(self) -> None:
        with self._config_lock:
            self.config_path.write_text(
                json.dumps(asdict(self.config), indent=2),
                encoding="utf-8",
            )

    # ---------- Lifecycle ----------

    def start(self) -> None:
        if not getattr(settings, "VORTEX_SECURITY_ENABLED", True):
            return
        with self._state_lock:
            if self._running:
                return
            self._running = True
            self._grab_thread = threading.Thread(target=self._camera_grab_loop, name="vortex-cam-grabber", daemon=True)
            self._thread = threading.Thread(target=self._run_loop, name="vortex-camera-guard", daemon=True)
            self._grab_thread.start()
            self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._grab_thread is not None and self._grab_thread.is_alive():
            self._grab_thread.join(timeout=2.0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._grab_thread = None
        self._thread = None

    # ---------- Public status & controls ----------

    def has_pin(self) -> bool:
        return bool(self.config.pin_hash and self.config.pin_salt)

    def can_setup_bypass(self) -> bool:
        return not self.has_pin()

    def get_status(self) -> dict:
        self.start()
        now = time.time()
        with self._state_lock:
            seconds_since_owner = max(0.0, now - self.last_owner_seen_at)
            seconds_until_lock = None
            if (
                self.state == "UNLOCKED"
                and self.config.continuous_guard_enabled
                and self.engine.has_enrolled_face()
                and now >= self._enrolling_until
            ):
                if self.presence_status == "owner" and seconds_since_owner < 1.8:
                    seconds_until_lock = float(self.config.absence_lock_seconds)
                else:
                    seconds_until_lock = max(0.0, self.config.absence_lock_seconds - seconds_since_owner)

            return {
                "security_enabled": getattr(settings, "VORTEX_SECURITY_ENABLED", True),
                "state": self.state,
                "locked": self.state == "LOCKED",
                "lock_reason": self.lock_reason,
                "message": self.last_message,
                "presence_status": self.presence_status,
                "face_detected": self.face_detected,
                "score": round(self.last_score, 4),
                "best_template_score": round(self.last_best_template_score, 4),
                "det_score": round(self.last_det_score, 4),
                "sharpness": round(self.last_sharpness, 2),
                "frontal_score": round(self.last_frontal_score, 3),
                "brightness": round(self.last_brightness, 1),
                "contrast": round(self.last_contrast, 1),
                "enhancement_used": self.last_enhancement,
                "quality_warning": self.last_quality_warning,
                "bbox": self.last_bbox,
                "motion_energy": round(self._motion_energy, 3),
                "camera_available": self.camera_available,
                "camera_obstructed": self.camera_obstructed,
                "models_ready": self.models_ready,
                "models_error": self.models_error,
                "has_enrolled_face": self.engine.has_enrolled_face(),
                "profile_source": self.engine.load_gallery().source,
                "template_count": self.engine.get_template_count(),
                "template_labels": self.engine.load_gallery().labels[:12],
                "staging_sample_count": len(self._staging_embeddings),
                "has_pin": self.has_pin(),
                "can_setup_bypass": self.can_setup_bypass(),
                "pin_cooldown_seconds": max(0.0, round(self._pin_cooldown_until - now, 1)),
                "seconds_until_lock": round(seconds_until_lock, 1) if seconds_until_lock is not None else None,
                "enrolling": now < self._enrolling_until,
                "liveness": {
                    "mode": self.config.liveness_mode,
                    "landmarks_106_ready": self.engine.has_106_landmarks(),
                    "challenge_active": bool(self.last_challenge_status.get("active", False)),
                    "challenge_action": self.last_challenge_status.get("action", ""),
                    "challenge_prompt": self.last_challenge_status.get("prompt", ""),
                    "challenge_progress": round(float(self.last_challenge_status.get("progress", 0.0)), 2),
                    "challenge_seconds_left": round(float(self.last_challenge_status.get("seconds_left", 0.0)), 1),
                    "spoof_suspected": bool(self.last_passive_spoof.spoof_suspected),
                    "spoof_risk": round(float(self.last_passive_spoof.spoof_risk), 3),
                    "spoof_reason": self.last_passive_spoof.reason,
                    "spoof_signals": list(self.last_passive_spoof.signals),
                    "cooldown_seconds": max(0.0, round(self._liveness_cooldown_until - now, 1)),
                    "ear": round(float(self.last_geometry.ear_mean), 3)
                    if (self.last_geometry is not None and self.last_geometry.used_106)
                    else None,
                },
                "event": {
                    "id": self._event_seq,
                    "kind": self._last_event_kind,
                    "speech": self._last_event_speech,
                },
                "config": {
                    "unlock_threshold": self.config.unlock_threshold,
                    "keepalive_threshold": self.config.keepalive_threshold,
                    "absence_lock_seconds": self.config.absence_lock_seconds,
                    "unlock_frames_required": self.config.unlock_frames_required,
                    "intruder_frames_required": self.config.intruder_frames_required,
                    "camera_index": self.config.camera_index,
                    "lock_on_startup": self.config.lock_on_startup,
                    "continuous_guard_enabled": self.config.continuous_guard_enabled,
                    "strict_liveness": self.config.strict_liveness,
                    "liveness_mode": self.config.liveness_mode,
                },
            }

    def get_latest_jpeg(self, *, overlay: bool = True) -> Optional[bytes]:
        self.start()
        with self._frame_lock:
            if overlay and self._latest_overlay_jpeg is not None:
                return self._latest_overlay_jpeg
            return self._latest_jpeg

    def get_latest_jpeg_with_seq(self, *, overlay: bool = True) -> tuple[Optional[bytes], int]:
        self.start()
        with self._frame_lock:
            if overlay and self._latest_overlay_jpeg is not None:
                return self._latest_overlay_jpeg, self._frame_seq
            return self._latest_jpeg, self._frame_seq

    def _emit_event(self, kind: str, speech: str) -> None:
        self._event_seq += 1
        self._last_event_kind = kind
        self._last_event_speech = speech

    def _reset_liveness_tracking(self) -> None:
        self.liveness_challenge.reset()
        self.spoof_detector.reset()
        self.last_passive_spoof = PassiveSpoofResult(False, 0.0, 0.0, 0.0, 0.0)
        self.last_challenge_status = {
            "active": False,
            "action": "",
            "prompt": "",
            "progress": 0.0,
            "seconds_left": 0.0,
        }
        self._spoof_streak = 0
        self._liveness_cooldown_until = 0.0
        self._challenge_absent_since = 0.0
        self._unlocked_static_since = 0.0
        self._unlocked_ear_history.clear()
        self._unlocked_pose_history.clear()

    def lock_now(self, reason: str = "manual_lock", message: str = "Laptop locked by VORTEX.") -> dict:
        with self._state_lock:
            self.state = "LOCKED"
            self.lock_reason = reason
            self.last_message = message
            self.locked_at = time.time()
            self._owner_unlock_streak = 0
            self._intruder_streak = 0
            self._absence_warned = False
            self._intruder_warned = False
            self._enrolling_until = 0.0
            self._reset_liveness_tracking()
            self._emit_event("locked_manual", "Locking laptop now.")
        return self.get_status()

    def set_pin(self, *, new_pin: str, current_pin: str = "") -> tuple[bool, str]:
        cleaned = (new_pin or "").strip()
        if len(cleaned) < 4 or len(cleaned) > 32:
            return False, "Backup PIN/passphrase must be between 4 and 32 characters."

        if self.has_pin():
            if self.state == "LOCKED":
                if not current_pin or not self._verify_pin_hash(current_pin):
                    return False, "Current PIN is required while locked."
            elif current_pin and not self._verify_pin_hash(current_pin):
                return False, "Current PIN did not match."

        salt = secrets.token_hex(16)
        self.config.pin_salt = salt
        self.config.pin_hash = _hash_pin(cleaned, salt)
        self._save_config()
        return True, "Backup PIN saved securely."

    def verify_and_unlock_pin(self, pin: str) -> tuple[bool, str, dict]:
        now = time.time()
        if now < self._pin_cooldown_until:
            wait_s = int(round(self._pin_cooldown_until - now))
            return False, f"Too many failed PIN attempts. Wait {wait_s}s.", self.get_status()

        if not self.has_pin():
            return False, "No backup PIN configured yet.", self.get_status()

        if self._verify_pin_hash(pin or ""):
            with self._state_lock:
                self._pin_failures = 0
                self._pin_cooldown_until = 0.0
                self.state = "UNLOCKED"
                self.lock_reason = ""
                self.last_message = "Unlocked via backup PIN."
                self.unlocked_at = now
                self.last_owner_seen_at = now
                self._intruder_streak = 0
                self._owner_unlock_streak = 0
                self._absence_warned = False
                self._intruder_warned = False
                self._reset_liveness_tracking()
                self._emit_event("unlocked_pin", "Backup PIN verified. Laptop unlocked.")
            return True, "Unlocked via backup PIN.", self.get_status()

        self._pin_failures += 1
        if self._pin_failures >= 5:
            self._pin_cooldown_until = now + 30.0
            self._pin_failures = 0
            return False, "Incorrect PIN. Locked out from PIN entry for 30s.", self.get_status()
        remaining = 5 - self._pin_failures
        return False, f"Incorrect PIN ({remaining} attempts remaining before cooldown).", self.get_status()

    def initial_setup_unlock(self) -> tuple[bool, str, dict]:
        if self.has_pin():
            return False, "Initial setup bypass is disabled once a backup PIN is configured.", self.get_status()
        now = time.time()
        with self._state_lock:
            self.state = "UNLOCKED"
            self.lock_reason = ""
            self.last_message = "First-time setup unlocked. Please enroll your face and set a backup PIN."
            self.unlocked_at = now
            self.last_owner_seen_at = now
            self._enrolling_until = now + 180.0
        return True, self.last_message, self.get_status()

    def update_settings(self, payload: dict) -> tuple[bool, str, dict]:
        if self.state == "LOCKED" and not self.can_setup_bypass():
            return False, "Unlock the laptop before modifying security settings.", self.get_status()

        if "unlock_threshold" in payload:
            self.config.unlock_threshold = float(np.clip(float(payload["unlock_threshold"]), 0.30, 0.72))
            self.engine.unlock_threshold = self.config.unlock_threshold
        if "keepalive_threshold" in payload:
            self.config.keepalive_threshold = float(np.clip(float(payload["keepalive_threshold"]), 0.25, self.config.unlock_threshold))
            self.engine.keepalive_threshold = self.config.keepalive_threshold
        if "absence_lock_seconds" in payload:
            self.config.absence_lock_seconds = float(np.clip(float(payload["absence_lock_seconds"]), 3.0, 120.0))
        if "unlock_frames_required" in payload:
            self.config.unlock_frames_required = int(np.clip(int(payload["unlock_frames_required"]), 1, 6))
        if "intruder_frames_required" in payload:
            self.config.intruder_frames_required = int(np.clip(int(payload["intruder_frames_required"]), 2, 10))
        if "camera_index" in payload:
            self.config.camera_index = int(max(0, int(payload["camera_index"])))
        if "lock_on_startup" in payload:
            self.config.lock_on_startup = bool(payload["lock_on_startup"])
        if "continuous_guard_enabled" in payload:
            self.config.continuous_guard_enabled = bool(payload["continuous_guard_enabled"])
        if "liveness_mode" in payload:
            mode = str(payload["liveness_mode"]).strip().lower()
            if mode in {"challenge", "passive", "off"}:
                self.config.liveness_mode = mode
                self.config.strict_liveness = mode != "off"
        elif "strict_liveness" in payload:
            strict = bool(payload["strict_liveness"])
            self.config.strict_liveness = strict
            if not strict:
                self.config.liveness_mode = "off"
            elif self.config.liveness_mode == "off":
                self.config.liveness_mode = "challenge"

        if self.config.liveness_mode not in {"challenge", "passive", "off"}:
            self.config.liveness_mode = "challenge" if self.config.strict_liveness else "off"

        self._save_config()
        return True, "Security settings updated.", self.get_status()

    # ---------- Guided multi-condition face enrollment ----------

    def begin_enrollment(self, *, reset_staging: bool = True) -> tuple[bool, str, dict]:
        if self.state == "LOCKED" and not self.can_setup_bypass():
            return False, "Unlock VORTEX before starting face enrollment.", self.get_status()
        self.start()
        with self._enroll_lock:
            if reset_staging:
                self._staging_embeddings.clear()
            self._enrolling_until = time.time() + 180.0
        return True, "Enrollment session active. Follow pose & lighting prompts.", self.get_status()

    def capture_enrollment_sample(self, label: str = "front") -> tuple[bool, str, dict]:
        if self.state == "LOCKED" and not self.can_setup_bypass():
            return False, "Unlock VORTEX before enrolling face samples.", self.get_status()

        self.start()
        with self._enroll_lock:
            self._enrolling_until = time.time() + 180.0

        with self._frame_lock:
            frame = None if self._latest_raw_frame is None else self._latest_raw_frame.copy()

        if frame is None:
            return False, "Camera feed is not ready yet. Check webcam permissions or connection.", self.get_status()

        metrics = analyze_frame_quality(frame)
        if metrics.is_obstructed:
            return False, "Camera appears covered or too dark. Uncover camera or add screen/room light.", self.get_status()

        face, enh_mode = self.engine.detect_and_embed(frame, allow_recovery_pass=True, use_tta=True)
        if face is None or face.embedding is None:
            return False, "No clear face detected. Center your face in the frame.", self.get_status()

        bbox_w = float(face.bbox[2] - face.bbox[0])
        bbox_h = float(face.bbox[3] - face.bbox[1])
        if bbox_w < 70 or bbox_h < 70:
            return False, "Move slightly closer to the laptop camera so your face fills more of the frame.", self.get_status()

        if face.det_score < 0.50:
            return False, "Detection confidence too low. Hold still and face the camera.", self.get_status()

        if face.sharpness < 24.0:
            return False, "Frame was motion-blurred. Hold still for half a second and retry.", self.get_status()

        if "front" in label.lower() and face.frontal_score < 0.55:
            return False, "For front capture, look straight into the webcam.", self.get_status()

        with self._enroll_lock:
            # Skip near-identical consecutive duplicate so gallery keeps genuine diversity
            if self._staging_embeddings:
                sims = [float(np.dot(face.embedding, emb)) for emb, _ in self._staging_embeddings]
                if max(sims) > 0.992 and len(self._staging_embeddings) >= 2:
                    return (
                        False,
                        "Move your head slightly (tilt left/right/up/down or adjust lighting) for a distinct sample.",
                        self.get_status(),
                    )
            self._staging_embeddings.append((face.embedding, f"{label}-{enh_mode}"))
            count = len(self._staging_embeddings)

        return (
            True,
            f"Captured sample #{count} ({label}, sharpness {face.sharpness:.0f}, brightness {metrics.brightness:.0f}).",
            self.get_status(),
        )

    def complete_enrollment(self, *, mode: str = "replace") -> tuple[bool, str, dict]:
        if self.state == "LOCKED" and not self.can_setup_bypass():
            return False, "Unlock VORTEX before saving face profile.", self.get_status()

        with self._enroll_lock:
            samples = list(self._staging_embeddings)
            if not samples:
                return False, "Capture at least 1 face sample before saving.", self.get_status()

            embeddings = [emb for emb, _lbl in samples]
            labels = [lbl for _emb, lbl in samples]
            gallery = self.engine.add_gallery_embeddings(
                embeddings,
                labels,
                replace=(mode == "replace"),
            )
            self._staging_embeddings.clear()
            self._enrolling_until = 0.0

        now = time.time()
        with self._state_lock:
            self.last_owner_seen_at = now
            self.last_message = f"Saved face profile ({gallery.count} multi-condition templates)."

        return True, f"Face profile saved with {gallery.count} templates.", self.get_status()

    def reset_face_profile(self) -> tuple[bool, str, dict]:
        if self.state == "LOCKED" and not self.can_setup_bypass():
            return False, "Unlock VORTEX before resetting face profile.", self.get_status()
        self.engine.save_gallery(np.empty((0, 512), dtype=np.float32), [])
        with self._enroll_lock:
            self._staging_embeddings.clear()
        return True, "Cleared stored face templates.", self.get_status()

    # ---------- Internal loop & verification ----------

    def _verify_pin_hash(self, pin: str) -> bool:
        if not self.has_pin():
            return False
        candidate = _hash_pin(pin, self.config.pin_salt)
        return hmac.compare_digest(candidate, self.config.pin_hash)

    def _compute_motion_energy(self, frame_bgr: np.ndarray) -> float:
        small = cv2.resize(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY), (96, 72), interpolation=cv2.INTER_AREA)
        if self._prev_gray_small is None:
            self._prev_gray_small = small
            return 2.0
        diff = float(np.mean(cv2.absdiff(small, self._prev_gray_small)))
        self._prev_gray_small = small
        return diff

    def _render_overlay_jpeg(
        self,
        frame_bgr: np.ndarray,
        match: Optional[FaceMatchResult],
        presence: str,
        state: str,
        *,
        liveness_hud: Optional[dict] = None,
        mirror: bool = True,
    ) -> bytes:
        vis = cv2.flip(frame_bgr, 1) if mirror else frame_bgr.copy()
        frame_w = vis.shape[1]
        spoof_suspected = bool(liveness_hud and liveness_hud.get("spoof_suspected"))
        if match is not None and match.bbox is not None:
            x1, y1, x2, y2 = match.bbox
            if mirror:
                x1, x2 = max(0, frame_w - 1 - x2), min(frame_w - 1, frame_w - 1 - x1)
            if spoof_suspected or presence == "spoof":
                color = (60, 60, 255)  # sharp red in BGR
                tag = f"SPOOF BLOCKED {match.score:.2f}"
            elif presence == "owner":
                color = (238, 211, 34)  # cyan-teal in BGR
                tag = f"OWNER {match.score:.2f}"
            elif presence == "unknown":
                color = (90, 90, 245)  # red-rose in BGR
                tag = f"UNVERIFIED {match.score:.2f}"
            else:
                color = (180, 180, 180)
                tag = f"FACE {match.score:.2f}"
            cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
            cv2.putText(
                vis,
                tag,
                (x1, max(20, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                color,
                2,
                cv2.LINE_AA,
            )

        if liveness_hud and liveness_hud.get("landmarks_106") is not None and liveness_hud.get("challenge_active"):
            pts = liveness_hud["landmarks_106"]
            for idx in (35, 39, 40, 33, 89, 93, 94, 87, 86):
                raw_px = int(round(pts[idx, 0]))
                px = (frame_w - 1 - raw_px) if mirror else raw_px
                py = int(round(pts[idx, 1]))
                cv2.circle(vis, (px, py), 2, (160, 255, 110), -1, cv2.LINE_AA)

        badge = f"{state} | {presence.upper()}"
        cv2.putText(
            vis,
            badge,
            (12, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (238, 211, 34) if state == "UNLOCKED" else (113, 113, 248),
            2,
            cv2.LINE_AA,
        )

        if spoof_suspected:
            cv2.putText(
                vis,
                "ANTI-PHOTO GUARD: LIVE FACE REQUIRED",
                (12, 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                (80, 80, 255),
                2,
                cv2.LINE_AA,
            )
        elif liveness_hud and liveness_hud.get("challenge_active"):
            prog = float(liveness_hud.get("challenge_progress", 0.0))
            prompt = str(liveness_hud.get("challenge_prompt", "Liveness check active"))[:48]
            cv2.putText(
                vis,
                prompt,
                (12, 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                (120, 245, 200),
                2,
                cv2.LINE_AA,
            )
            bar_w = int(round(160 * max(0.0, min(1.0, prog))))
            cv2.rectangle(vis, (12, 60), (172, 68), (50, 60, 90), -1)
            if bar_w > 0:
                cv2.rectangle(vis, (12, 60), (12 + bar_w, 68), (110, 240, 180), -1)

        ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        return buf.tobytes() if ok else b""

    def _camera_grab_loop(self) -> None:
        """Dedicated ~22 FPS webcam reader + HUD renderer so live preview never stalls behind ONNX inference."""
        cap: Optional[cv2.VideoCapture] = None
        active_camera_index: Optional[int] = None
        consecutive_read_failures = 0

        while self._running:
            loop_start = time.time()

            if cap is not None and active_camera_index != self.config.camera_index:
                cap.release()
                cap = None

            if cap is None or not cap.isOpened():
                active_camera_index = self.config.camera_index
                cap = open_webcam(active_camera_index)
                if cap is None:
                    with self._state_lock:
                        self.camera_available = False
                        self.presence_status = "unavailable"
                        self.face_detected = False
                        if (
                            self.config.continuous_guard_enabled
                            and self.engine.has_enrolled_face()
                            and loop_start >= self._enrolling_until
                            and self.state == "UNLOCKED"
                            and (loop_start - self.last_owner_seen_at) >= self.config.absence_lock_seconds
                        ):
                            self.state = "LOCKED"
                            self.lock_reason = "camera_unavailable"
                            self.last_message = "Webcam unavailable. Laptop locked for security."
                            self.locked_at = loop_start
                            self._emit_event("locked_camera_lost", "Webcam unavailable. Laptop locked.")
                    time.sleep(0.8)
                    continue
                consecutive_read_failures = 0

            ret, frame = cap.read()
            if not ret or frame is None or frame.size == 0:
                consecutive_read_failures += 1
                if consecutive_read_failures >= 6:
                    cap.release()
                    cap = None
                    with self._state_lock:
                        self.camera_available = False
                        self.presence_status = "unavailable"
                        if (
                            self.config.continuous_guard_enabled
                            and self.engine.has_enrolled_face()
                            and loop_start >= self._enrolling_until
                            and self.state == "UNLOCKED"
                        ):
                            self.state = "LOCKED"
                            self.lock_reason = "camera_unavailable"
                            self.last_message = "Camera feed lost. Laptop locked."
                            self.locked_at = loop_start
                            self._emit_event("locked_camera_lost", "Camera feed lost. Laptop locked.")
                time.sleep(0.06)
                continue

            consecutive_read_failures = 0
            now = time.time()
            motion = self._compute_motion_energy(frame)
            metrics = analyze_frame_quality(frame)

            mirrored_display = cv2.flip(frame, 1)
            ok_raw, raw_buf = cv2.imencode(".jpg", mirrored_display, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
            raw_jpeg = raw_buf.tobytes() if ok_raw else None

            if metrics.is_obstructed:
                self._dark_streak += 1
                with self._state_lock:
                    self.camera_available = True
                    self.last_brightness = metrics.brightness
                    self.last_contrast = metrics.contrast
                    self.face_detected = False
                    self.last_bbox = None
                    self._motion_energy = motion
                    if self._dark_streak >= 8:
                        self.camera_obstructed = True
                        self.presence_status = "obstructed"
                        self._owner_unlock_streak = 0
                        if (
                            self.config.continuous_guard_enabled
                            and self.engine.has_enrolled_face()
                            and now >= self._enrolling_until
                            and self.state == "UNLOCKED"
                        ):
                            self.state = "LOCKED"
                            self.lock_reason = "camera_obstructed"
                            self.last_message = "Camera obstructed or covered. Laptop locked."
                            self.locked_at = now
                            self._emit_event("locked_obstructed", "Camera obstructed. Laptop locked.")
                    current_state = self.state
                    current_presence = self.presence_status
                overlay_jpeg = self._render_overlay_jpeg(frame, None, current_presence, current_state)
            else:
                self._dark_streak = 0
                # Real hardware webcams produce subtle sensor noise (>0.06); only treat near-zero bit-identical feeds as frozen
                if motion < 0.06:
                    self._frozen_streak += 1
                else:
                    self._frozen_streak = 0
                with self._state_lock:
                    self.camera_available = True
                    self.camera_obstructed = False
                    self.last_brightness = metrics.brightness
                    self.last_contrast = metrics.contrast
                    self._motion_energy = motion
                    cached_match = self._cached_match
                    current_state = self.state
                    current_presence = self.presence_status
                    liveness_hud = {
                        "challenge_active": bool(self.last_challenge_status.get("active")),
                        "challenge_prompt": self.last_challenge_status.get("prompt", ""),
                        "challenge_progress": self.last_challenge_status.get("progress", 0.0),
                        "spoof_suspected": self.last_passive_spoof.spoof_suspected,
                        "landmarks_106": self.last_geometry.landmarks_106 if self.last_geometry else None,
                    }
                overlay_jpeg = self._render_overlay_jpeg(
                    frame,
                    cached_match,
                    current_presence,
                    current_state,
                    liveness_hud=liveness_hud,
                )

            with self._frame_lock:
                self._latest_raw_frame = frame
                self._frame_seq += 1
                if raw_jpeg:
                    self._latest_jpeg = raw_jpeg
                if overlay_jpeg:
                    self._latest_overlay_jpeg = overlay_jpeg

            elapsed = time.time() - loop_start
            if elapsed < 0.045:
                time.sleep(0.045 - elapsed)

        if cap is not None:
            cap.release()

    def _unlock_verified_owner(self, score: float, now: float, *, via_liveness: bool) -> None:
        away_seconds = max(0.0, now - (self.last_owner_seen_at or self.locked_at or now))
        self.state = "UNLOCKED"
        self.lock_reason = ""
        self.last_message = (
            f"Liveness + Face verified ({score:.2f}). Laptop unlocked."
            if via_liveness
            else f"Face verified ({score:.2f}). Laptop unlocked."
        )
        self.unlocked_at = now
        self.last_owner_seen_at = now
        self._owner_unlock_streak = 0
        self._intruder_streak = 0
        self._spoof_streak = 0
        self._absence_warned = False
        self._intruder_warned = False
        self._unlocked_static_since = now
        self.liveness_challenge.reset()
        self.last_challenge_status = {
            "active": False,
            "action": "",
            "prompt": "",
            "progress": 1.0 if via_liveness else 0.0,
            "seconds_left": 0.0,
        }
        owner_name = getattr(settings, "VORTEX_OWNER_NAME", "Owner")
        speech = (
            f"Liveness verified. Welcome back, {owner_name}."
            if via_liveness
            else f"Face verified. Welcome back, {owner_name}."
        )
        self._emit_event("unlocked_face", speech)
        try:
            from .proactive import get_proactive_engine

            get_proactive_engine().trigger_unlock_briefing(away_seconds=away_seconds, owner_name=owner_name)
        except Exception:
            pass

    def _set_challenge_snapshot(self, step: ChallengeStepResult) -> None:
        self.last_challenge_status = {
            "active": step.active,
            "action": step.action,
            "prompt": step.prompt,
            "progress": step.progress,
            "seconds_left": step.seconds_left,
        }

    def _process_active_challenge_tick(self, frame: np.ndarray, now: float) -> float:
        fast_face = self.engine.detect_fast_face(frame)
        if fast_face is None:
            with self._state_lock:
                self.face_detected = False
                if self._challenge_absent_since <= 0.0:
                    self._challenge_absent_since = now
                elif (now - self._challenge_absent_since) >= 1.6:
                    self.liveness_challenge.reset()
                    self.last_challenge_status = {
                        "active": False,
                        "action": "",
                        "prompt": "",
                        "progress": 0.0,
                        "seconds_left": 0.0,
                    }
                    self.last_message = "Face left frame — liveness check reset."
                    self._challenge_absent_since = 0.0
            return 0.045

        passive = self.spoof_detector.analyze(frame, fast_face.bbox)
        geom = self.engine.extract_facial_geometry(
            frame,
            fast_face.bbox,
            landmarks_5=fast_face.landmarks,
        )

        passed_action = ""
        with self._state_lock:
            self._challenge_absent_since = 0.0
            self.last_scan_at = now
            self.face_detected = True
            self.last_bbox = [int(round(v)) for v in fast_face.bbox.tolist()]
            self.last_det_score = fast_face.det_score
            self.last_sharpness = fast_face.sharpness
            self.last_frontal_score = fast_face.frontal_score
            self.last_passive_spoof = passive
            self.last_geometry = geom

            step = self.liveness_challenge.update(
                geom,
                spoof_suspected=passive.spoof_suspected,
                held_card_coupling=passive.held_card_coupling,
                now=now,
            )
            self._set_challenge_snapshot(step)

            if passive.spoof_suspected:
                self.presence_status = "spoof"
                self._spoof_streak += 1
            else:
                self.presence_status = "owner"

            if step.failed:
                self._liveness_cooldown_until = now + 2.0
                self._owner_unlock_streak = 0
                self.last_quality_warning = step.failure_reason
                self.last_message = step.failure_reason
                if step.speech and (now - self._last_spoof_speech_at) > 4.5:
                    self._last_spoof_speech_at = now
                    self._emit_event("liveness_failed", step.speech)
                return 0.14

            if step.passed:
                passed_action = step.action
            else:
                self.last_message = step.prompt

        if passed_action:
            final_thresh = (
                self.config.unlock_threshold
                if passed_action == "blink"
                else max(self.config.keepalive_threshold, self.config.unlock_threshold - 0.04)
            )
            final_match = self.engine.match_frame(
                frame,
                threshold=final_thresh,
                allow_recovery_pass=True,
            )
            with self._state_lock:
                self._cached_match = final_match
                self.last_score = final_match.score
                self.last_best_template_score = final_match.best_template_score
                if final_match.face_detected and final_match.matched and not passive.spoof_suspected:
                    if self.state == "LOCKED" and now >= self._enrolling_until:
                        self._unlock_verified_owner(final_match.score, now, via_liveness=True)
                else:
                    self._liveness_cooldown_until = now + 1.2
                    self.last_quality_warning = (
                        "Identity changed or score dropped during live check. Hold still and retry."
                    )
            return 0.14

        return 0.042

    def _update_unlocked_dynamics(self, geom: Optional[FacialGeometry], now: float) -> bool:
        if self.config.liveness_mode == "off" or geom is None:
            return True
        if self._unlocked_static_since <= 0.0:
            self._unlocked_static_since = now

        if geom.used_106 and geom.ear_mean > 0.05:
            self._unlocked_ear_history.append(geom.ear_mean)
            if len(self._unlocked_ear_history) > 35:
                self._unlocked_ear_history.pop(0)

        self._unlocked_pose_history.append((geom.yaw_ratio, geom.pitch_ratio))
        if len(self._unlocked_pose_history) > 35:
            self._unlocked_pose_history.pop(0)

        ear_ptp = float(np.ptp(self._unlocked_ear_history)) if len(self._unlocked_ear_history) >= 3 else 0.0
        if len(self._unlocked_pose_history) >= 3:
            pose_arr = np.asarray(self._unlocked_pose_history, dtype=np.float32)
            pose_ptp = float(max(np.ptp(pose_arr[:, 0]), np.ptp(pose_arr[:, 1])))
        else:
            pose_ptp = 0.0

        # Any blink, micro-posture shift, or natural camera motion refreshes continuous liveness window
        if ear_ptp >= 0.025 or pose_ptp >= 0.014 or self._motion_energy >= 0.12:
            self._unlocked_static_since = now
            return True

        return (now - self._unlocked_static_since) < 120.0

    def evaluate_frame(self, frame: np.ndarray, *, now: float | None = None) -> float:
        """Process a single BGR frame through face recognition, anti-spoofing, and challenge guards."""
        cur_now = time.time() if now is None else float(now)

        with self._state_lock:
            locked_challenge = (
                self.state == "LOCKED"
                and self.config.liveness_mode == "challenge"
                and self.liveness_challenge.active
                and cur_now >= self._enrolling_until
            )
            state_snapshot = self.state
            last_seen = self.last_owner_seen_at
            has_enrolled = self.engine.has_enrolled_face()
            liveness_mode = self.config.liveness_mode

        if locked_challenge and has_enrolled:
            return self._process_active_challenge_tick(frame, cur_now)

        use_recovery = state_snapshot == "LOCKED" or (cur_now - last_seen) > 0.7
        threshold = self.config.unlock_threshold if state_snapshot == "LOCKED" else self.config.keepalive_threshold
        match = self.engine.match_frame(
            frame,
            threshold=threshold,
            allow_recovery_pass=use_recovery,
        )

        passive = PassiveSpoofResult(False, 0.0, 0.0, 0.0, 0.0)
        geom: Optional[FacialGeometry] = None
        if has_enrolled and match.face_detected and match.bbox is not None:
            if liveness_mode != "off" and (match.matched or state_snapshot == "UNLOCKED"):
                passive = self.spoof_detector.analyze(frame, match.bbox)
                geom = self.engine.extract_facial_geometry(
                    frame,
                    match.bbox,
                    landmarks_5=match.landmarks_5,
                )

        with self._state_lock:
            self.last_scan_at = cur_now
            self._cached_match = match
            self.face_detected = match.face_detected
            self.last_score = match.score
            self.last_best_template_score = match.best_template_score
            self.last_det_score = match.det_score
            self.last_sharpness = match.sharpness
            self.last_frontal_score = match.frontal_score
            self.last_bbox = match.bbox
            self.last_enhancement = match.enhancement_used
            self.last_quality_warning = match.quality_warning
            self.last_passive_spoof = passive
            if geom is not None:
                self.last_geometry = geom

            is_enrolling = cur_now < self._enrolling_until
            has_enrolled_now = self.engine.has_enrolled_face()

            if not has_enrolled_now:
                self.presence_status = "face_detected" if match.face_detected else "no_profile"
            elif match.face_detected and match.matched:
                self._intruder_streak = 0
                if liveness_mode != "off" and passive.spoof_suspected:
                    self.presence_status = "spoof"
                    self._owner_unlock_streak = 0
                    self._spoof_streak += 1
                    self.last_quality_warning = passive.reason or "Photo or screen presentation detected."
                    if self.state == "LOCKED":
                        self.last_message = "Photo or screen presentation blocked. Live face required."
                        if (cur_now - self._last_spoof_speech_at) > 5.5:
                            self._last_spoof_speech_at = cur_now
                            self._emit_event(
                                "spoof_detected",
                                "Photo or screen presentation detected. Live physical face required.",
                            )
                    elif (
                        self.state == "UNLOCKED"
                        and self.config.continuous_guard_enabled
                        and not is_enrolling
                        and self._spoof_streak >= 2
                    ):
                        self.state = "LOCKED"
                        self.lock_reason = "spoof_detected"
                        self.last_message = "Photo or screen spoof detected. Laptop locked."
                        self.locked_at = cur_now
                        self._reset_liveness_tracking()
                        self._emit_event("locked_spoof", "Photo or screen spoof detected. Locking laptop now.")
                else:
                    self._spoof_streak = 0
                    freeze_ok = (not self.config.strict_liveness) or (self._frozen_streak < 180)
                    self.presence_status = "owner"
                    if self.state == "LOCKED" and not is_enrolling:
                        if liveness_mode == "challenge":
                            if cur_now >= self._liveness_cooldown_until and geom is not None:
                                step = self.liveness_challenge.start(geom, now=cur_now)
                                self._set_challenge_snapshot(step)
                                self.last_message = step.prompt
                                if step.speech and (cur_now - self._last_challenge_speech_at) > 3.0:
                                    self._last_challenge_speech_at = cur_now
                                    self._emit_event("liveness_challenge", step.speech)
                            else:
                                wait_s = max(0.5, self._liveness_cooldown_until - cur_now)
                                self.last_quality_warning = f"Liveness retry ready in {wait_s:.1f}s."
                        else:
                            card_ok = liveness_mode == "off" or passive.held_card_coupling < 0.62
                            if freeze_ok and card_ok:
                                self._owner_unlock_streak += 1
                                if self._owner_unlock_streak >= self.config.unlock_frames_required:
                                    self._unlock_verified_owner(match.score, cur_now, via_liveness=False)
                            else:
                                self.last_quality_warning = "Static or flat card motion detected; natural movement required."
                    elif self.state == "UNLOCKED":
                        dynamics_ok = self._update_unlocked_dynamics(geom, cur_now)
                        if freeze_ok and dynamics_ok:
                            self.last_owner_seen_at = cur_now
                            if self._absence_warned or self._intruder_warned:
                                self._absence_warned = False
                                self._intruder_warned = False
                                self._emit_event("absence_cancelled", "Owner detected. Lock cancelled.")
                        elif not freeze_ok:
                            self.last_quality_warning = "Static/frozen camera input detected; natural movement required."
                        else:
                            # Keep owner presence fresh while verified face is clearly looking at screen without spoof signals
                            self.last_owner_seen_at = cur_now
                            self.last_quality_warning = ""
            elif match.face_detected and not match.matched:
                self._owner_unlock_streak = 0
                self._spoof_streak = 0
                if match.det_score >= 0.55 and match.sharpness >= 15.0 and match.frontal_score >= 0.38:
                    self.presence_status = "unknown"
                    if self.state == "UNLOCKED" and self.config.continuous_guard_enabled and not is_enrolling:
                        self._intruder_streak += 1
                        if self._intruder_streak == 1 and not self._intruder_warned:
                            self._intruder_warned = True
                            self._emit_event("intruder_warning", "Unrecognized person detected. Preparing to lock laptop.")
                        if self._intruder_streak >= self.config.intruder_frames_required:
                            self.state = "LOCKED"
                            self.lock_reason = "unauthorized_face"
                            self.last_message = "Unrecognized face detected. Laptop locked."
                            self.locked_at = cur_now
                            self._intruder_streak = 0
                            self._intruder_warned = False
                            self._absence_warned = False
                            self._reset_liveness_tracking()
                            self._emit_event("locked_intruder", "Unauthorized person detected. Laptop locked.")
                else:
                    if (
                        self.state == "UNLOCKED"
                        and self.presence_status == "owner"
                        and (cur_now - self.last_owner_seen_at) < 1.6
                    ):
                        self.presence_status = "owner"
                    else:
                        self.presence_status = "unclear_face"
            else:
                self._owner_unlock_streak = 0
                self._intruder_streak = 0
                self._spoof_streak = 0
                if (
                    self.state == "UNLOCKED"
                    and self.presence_status == "owner"
                    and (cur_now - self.last_owner_seen_at) < 1.6
                ):
                    self.presence_status = "owner"
                else:
                    self.presence_status = "absent"
                if (
                    self.state == "UNLOCKED"
                    and self.config.continuous_guard_enabled
                    and not is_enrolling
                ):
                    remaining = self.config.absence_lock_seconds - (cur_now - self.last_owner_seen_at)
                    warn_at = min(4.0, max(2.0, self.config.absence_lock_seconds * 0.55))
                    if 0 < remaining <= warn_at and not self._absence_warned:
                        self._absence_warned = True
                        secs = max(1, int(round(remaining)))
                        self._emit_event(
                            "absence_warning",
                            f"Owner moved away. Locking the laptop in {secs} seconds.",
                        )
                    if remaining <= 0:
                        self.state = "LOCKED"
                        self.lock_reason = "owner_absent"
                        self.last_message = "Owner stepped away. Laptop locked."
                        self.locked_at = cur_now
                        self._absence_warned = False
                        self._intruder_warned = False
                        self._reset_liveness_tracking()
                        self._emit_event("locked_absent", "Owner absent. Laptop is now locked.")

            current_state = self.state
            current_presence = self.presence_status
            challenge_active = bool(self.last_challenge_status.get("active"))

        if challenge_active:
            return 0.042
        if current_state == "LOCKED" or current_presence in {"absent", "unknown", "unclear_face", "spoof"}:
            return 0.14
        return 0.35

    def _run_loop(self) -> None:
        """Async face recognition & 24/7 security guard worker reading newest frames without blocking camera FPS."""
        last_seq = -1

        while self._running:
            loop_start = time.time()

            if not self.models_ready:
                ok_models, err_models = self.engine.ensure_models()
                with self._state_lock:
                    self.models_ready = ok_models
                    self.models_error = err_models
                if not ok_models:
                    time.sleep(1.0)
                    continue

            with self._frame_lock:
                seq = self._frame_seq
                frame = None if (seq == last_seq or self._latest_raw_frame is None) else self._latest_raw_frame.copy()

            if frame is None:
                time.sleep(0.03)
                continue

            if self.camera_obstructed:
                last_seq = seq
                time.sleep(0.15)
                continue

            last_seq = seq
            target_interval = self.evaluate_frame(frame, now=time.time())
            elapsed = time.time() - loop_start
            if elapsed < target_interval:
                time.sleep(target_interval - elapsed)


_guardian_instance: Optional[SecurityGuardianService] = None
_guardian_lock = threading.Lock()


def get_security_guardian() -> SecurityGuardianService:
    global _guardian_instance
    if _guardian_instance is None:
        with _guardian_lock:
            if _guardian_instance is None:
                _guardian_instance = SecurityGuardianService()
    return _guardian_instance
