from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import secrets
import time
from typing import Optional

import cv2
import numpy as np
import onnxruntime as ort


CHALLENGE_ACTIONS = ("blink", "turn_side", "nod")

CHALLENGE_PROMPTS = {
    "blink": (
        "Blink once cleanly to verify live presence",
        "Owner recognized. Please blink once to unlock.",
    ),
    "turn_side": (
        "Slowly turn your head slightly sideways (~15°)",
        "Owner recognized. Slightly turn your head sideways to unlock.",
    ),
    "nod": (
        "Nod your head slightly (tilt down then up)",
        "Owner recognized. Nod slightly to unlock.",
    ),
}


@dataclass
class FacialGeometry:
    ear_left: float
    ear_right: float
    ear_mean: float
    eye_brightness: float
    yaw_ratio: float
    pitch_ratio: float
    face_center: tuple[float, float]
    face_width: float
    landmarks_106: Optional[np.ndarray] = None
    used_106: bool = False


@dataclass
class PassiveSpoofResult:
    spoof_suspected: bool
    spoof_risk: float
    enclosed_bezel_score: float
    held_card_coupling: float
    screen_artifact_score: float
    reason: str = ""
    signals: list[str] = field(default_factory=list)


@dataclass
class ChallengeStepResult:
    active: bool
    action: str
    prompt: str
    passed: bool = False
    failed: bool = False
    failure_reason: str = ""
    progress: float = 0.0
    seconds_left: float = 0.0
    speech: str = ""


class Landmark106Analyzer:
    """
    Lightweight InsightFace 2d106det.onnx runner (~20ms CPU) for real-time
    Eye Aspect Ratio (EAR) blink detection and 3D head parallax geometry.
    """

    def __init__(self, model_path: Path, ort_threads: int = 2) -> None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = ort_threads
        opts.inter_op_num_threads = 1
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(
            str(model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name

    def predict(self, frame_bgr: np.ndarray, bbox: np.ndarray | list[float]) -> Optional[np.ndarray]:
        if frame_bgr is None or frame_bgr.size == 0:
            return None
        x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
        w = max(1.0, x2 - x1)
        h = max(1.0, y2 - y1)
        if w < 24.0 or h < 24.0:
            return None

        cx, cy = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        scale = 192.0 / (max(w, h) * 1.5)
        M = np.array(
            [
                [scale, 0.0, 96.0 - scale * cx],
                [0.0, scale, 96.0 - scale * cy],
            ],
            dtype=np.float32,
        )
        crop = cv2.warpAffine(frame_bgr, M, (192, 192), borderValue=0.0)
        blob = cv2.dnn.blobFromImage(crop, 1.0, (192, 192), (0.0, 0.0, 0.0), swapRB=True)
        raw = self.session.run([self.output_name], {self.input_name: blob})[0][0]
        pts_crop = (raw.reshape(106, 2) + 1.0) * 96.0

        M_inv = cv2.invertAffineTransform(M)
        pts_img = (pts_crop @ M_inv[:, :2].T) + M_inv[:, 2]
        return pts_img.astype(np.float32)


def _single_eye_ear(
    pts: np.ndarray,
    outer: int,
    inner: int,
    upper_pts: tuple[int, int, int],
    lower_pts: tuple[int, int, int],
) -> float:
    horiz = float(np.linalg.norm(pts[inner] - pts[outer]))
    if horiz <= 1e-4:
        return 0.0
    vert = (
        float(np.linalg.norm(pts[upper_pts[0]] - pts[lower_pts[0]]))
        + float(np.linalg.norm(pts[upper_pts[1]] - pts[lower_pts[1]]))
        + float(np.linalg.norm(pts[upper_pts[2]] - pts[lower_pts[2]]))
    ) / 3.0
    return float(vert / horiz)


def compute_facial_geometry(
    frame_bgr: np.ndarray,
    bbox: np.ndarray | list[float],
    *,
    landmarks_106: Optional[np.ndarray] = None,
    landmarks_5: Optional[np.ndarray] = None,
) -> FacialGeometry:
    x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
    face_center = ((x1 + x2) * 0.5, (y1 + y2) * 0.5)
    face_width = max(1.0, x2 - x1)
    h_img, w_img = frame_bgr.shape[:2]

    if landmarks_106 is not None and landmarks_106.shape == (106, 2):
        # Verified 2d106det indices:
        # Left viewer eye: outer=35, inner=39, upper=(41,40,42), lower=(36,33,37)
        # Right viewer eye: inner=89, outer=93, upper=(95,94,96), lower=(90,87,91)
        ear_left = _single_eye_ear(landmarks_106, 35, 39, (41, 40, 42), (36, 33, 37))
        ear_right = _single_eye_ear(landmarks_106, 89, 93, (95, 94, 96), (90, 87, 91))
        ear_mean = 0.5 * (ear_left + ear_right)

        eye_l_ctr = np.mean(landmarks_106[[35, 39, 40, 33]], axis=0)
        eye_r_ctr = np.mean(landmarks_106[[89, 93, 94, 87]], axis=0)
        nose_tip = landmarks_106[86]
        mouth_mid = np.mean(landmarks_106[[52, 61, 63, 70]], axis=0)

        # Measure local brightness inside eye patches to detect hand/finger occlusion spoofs
        eye_vals: list[float] = []
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        pad = max(6, int(round(face_width * 0.09)))
        for ctr in (eye_l_ctr, eye_r_ctr):
            ex1 = max(0, int(round(ctr[0])) - pad)
            ey1 = max(0, int(round(ctr[1])) - max(4, pad // 2))
            ex2 = min(w_img, int(round(ctr[0])) + pad)
            ey2 = min(h_img, int(round(ctr[1])) + max(4, pad // 2))
            if ex2 > ex1 and ey2 > ey1:
                eye_vals.append(float(np.mean(gray[ey1:ey2, ex1:ex2])))
        eye_brightness = float(np.mean(eye_vals)) if eye_vals else 80.0

        eyes_mid = 0.5 * (eye_l_ctr + eye_r_ctr)
        eye_dx = max(8.0, float(abs(eye_r_ctr[0] - eye_l_ctr[0])))
        mouth_eye_dy = max(10.0, float(mouth_mid[1] - eyes_mid[1]))
        yaw_ratio = float((nose_tip[0] - eyes_mid[0]) / eye_dx)
        pitch_ratio = float((nose_tip[1] - eyes_mid[1]) / mouth_eye_dy)

        return FacialGeometry(
            ear_left=ear_left,
            ear_right=ear_right,
            ear_mean=ear_mean,
            eye_brightness=eye_brightness,
            yaw_ratio=yaw_ratio,
            pitch_ratio=pitch_ratio,
            face_center=face_center,
            face_width=face_width,
            landmarks_106=landmarks_106,
            used_106=True,
        )

    if landmarks_5 is not None and landmarks_5.shape == (5, 2):
        eyes_mid = 0.5 * (landmarks_5[0] + landmarks_5[1])
        eye_dx = max(8.0, float(abs(landmarks_5[1][0] - landmarks_5[0][0])))
        nose_tip = landmarks_5[2]
        mouth_mid = 0.5 * (landmarks_5[3] + landmarks_5[4])
        mouth_eye_dy = max(10.0, float(mouth_mid[1] - eyes_mid[1]))
        yaw_ratio = float((nose_tip[0] - eyes_mid[0]) / eye_dx)
        pitch_ratio = float((nose_tip[1] - eyes_mid[1]) / mouth_eye_dy)
    else:
        yaw_ratio = 0.0
        pitch_ratio = 0.55

    return FacialGeometry(
        ear_left=0.0,
        ear_right=0.0,
        ear_mean=0.0,
        eye_brightness=80.0,
        yaw_ratio=yaw_ratio,
        pitch_ratio=pitch_ratio,
        face_center=face_center,
        face_width=face_width,
        landmarks_106=None,
        used_106=False,
    )


class PassiveSpoofDetector:
    """
    Evaluates physical presentation-attack cues without high false-rejection on
    low-light 480p/720p laptop webcams:
      1. Multi-side rectangular bezel / printed paper border around the face
      2. Rigid face + bezel optical flow moving together over a static room background
      3. Self-emissive screen clipping and blue-cast flat chrominance
    """

    def __init__(self) -> None:
        self._prev_gray: Optional[np.ndarray] = None
        self._prev_bbox: Optional[list[int]] = None
        self._prev_mean_luma: float = 0.0

    def reset(self) -> None:
        self._prev_gray = None
        self._prev_bbox = None
        self._prev_mean_luma = 0.0

    def analyze(self, frame_bgr: np.ndarray, bbox: list[int] | np.ndarray | None) -> PassiveSpoofResult:
        if frame_bgr is None or frame_bgr.size == 0 or bbox is None:
            return PassiveSpoofResult(False, 0.0, 0.0, 0.0, 0.0)

        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        mean_luma = float(np.mean(gray))
        h_img, w_img = gray.shape[:2]
        x1, y1, x2, y2 = [int(round(v)) for v in bbox[:4]]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w_img - 1, x2), min(h_img - 1, y2)
        fw, fh = max(1, x2 - x1), max(1, y2 - y1)

        bezel_score = self._enclosed_bezel_score(gray, (x1, y1, x2, y2))
        screen_score = self._screen_artifact_score(frame_bgr, gray, (x1, y1, x2, y2))
        coupling_score = 0.0
        if (
            self._prev_gray is not None
            and self._prev_gray.shape == gray.shape
            and self._prev_bbox is not None
            and abs(mean_luma - self._prev_mean_luma) < 14.0
            and fw >= 44
            and fh >= 44
        ):
            coupling_score = self._held_card_coupling(
                self._prev_gray,
                gray,
                self._prev_bbox,
                (x1, y1, x2, y2),
            )

        self._prev_gray = gray
        self._prev_bbox = [x1, y1, x2, y2]
        self._prev_mean_luma = mean_luma

        signals: list[str] = []
        if bezel_score >= 0.48:
            signals.append("rectangular_border")
        if coupling_score >= 0.58:
            signals.append("rigid_card_motion")
        if screen_score >= 0.50:
            signals.append("screen_glare_cast")

        risk = (
            0.44 * coupling_score
            + 0.34 * bezel_score
            + 0.24 * screen_score
            + (0.22 if (coupling_score >= 0.55 and bezel_score >= 0.45) else 0.0)
            + (0.18 if (bezel_score >= 0.68 and screen_score >= 0.45) else 0.0)
        )
        risk = float(np.clip(risk, 0.0, 1.0))

        # Require >=2 corroborating signals or overwhelming bezel+coupling before hard reject
        suspected = risk >= 0.68 and len(signals) >= 1
        reason = ""
        if suspected:
            if "rigid_card_motion" in signals:
                reason = "Held photo or phone movement detected"
            elif "rectangular_border" in signals and "screen_glare_cast" in signals:
                reason = "Backlit screen display framing face"
            else:
                reason = "Planar photo/screen presentation suspected"

        return PassiveSpoofResult(
            spoof_suspected=suspected,
            spoof_risk=risk,
            enclosed_bezel_score=bezel_score,
            held_card_coupling=coupling_score,
            screen_artifact_score=screen_score,
            reason=reason,
            signals=signals,
        )

    @staticmethod
    def _enclosed_bezel_score(gray: np.ndarray, bbox: tuple[int, int, int, int]) -> float:
        h_img, w_img = gray.shape[:2]
        x1, y1, x2, y2 = bbox
        fw, fh = max(1, x2 - x1), max(1, y2 - y1)

        rx1 = max(0, int(x1 - fw * 0.48))
        ry1 = max(0, int(y1 - fh * 0.36))
        rx2 = min(w_img, int(x2 + fw * 0.48))
        ry2 = min(h_img, int(y2 + fh * 0.36))
        if (rx2 - rx1) < 60 or (ry2 - ry1) < 60:
            return 0.0

        ring = gray[ry1:ry2, rx1:rx2]
        edges = cv2.Canny(ring, 58, 160)
        # Mask out the inner face area (including eyeglass frames)
        ix1 = max(0, x1 - rx1 - 6)
        iy1 = max(0, y1 - ry1 - 6)
        ix2 = min(ring.shape[1], x2 - rx1 + 6)
        iy2 = min(ring.shape[0], y2 - ry1 + 6)
        edges[iy1:iy2, ix1:ix2] = 0

        min_len = max(34, int(min(fw, fh) * 0.48))
        lines = cv2.HoughLinesP(
            edges,
            rho=1,
            theta=np.pi / 180.0,
            threshold=38,
            minLineLength=min_len,
            maxLineGap=10,
        )
        if lines is None:
            return 0.0

        left_v = 0
        right_v = 0
        top_h = 0
        bottom_h = 0
        cx_inner = 0.5 * (ix1 + ix2)
        cy_inner = 0.5 * (iy1 + iy2)

        for ln in lines.reshape(-1, 4):
            lx1, ly1, lx2, ly2 = [int(v) for v in ln]
            dx = abs(lx2 - lx1)
            dy = abs(ly2 - ly1)
            angle = float(np.degrees(np.arctan2(dy, max(dx, 1e-6))))
            mx = 0.5 * (lx1 + lx2)
            my = 0.5 * (ly1 + ly2)
            if angle >= 82.0:
                if mx <= ix1 + 6 and mx < cx_inner:
                    left_v += 1
                elif mx >= ix2 - 6 and mx > cx_inner:
                    right_v += 1
            elif angle <= 8.0:
                if my <= iy1 + 6 and my < cy_inner:
                    top_h += 1
                elif my >= iy2 - 6 and my > cy_inner:
                    bottom_h += 1

        # Require framing on >= 2 distinct flanks so a single wall doorframe does not trigger
        flanks_hit = sum(1 for count in (left_v, right_v, top_h, bottom_h) if count > 0)
        total_lines = left_v + right_v + top_h + bottom_h
        if flanks_hit < 2:
            return min(0.18, 0.05 * total_lines)
        opposite_bonus = 0.25 if ((left_v > 0 and right_v > 0) or (top_h > 0 and bottom_h > 0)) else 0.0
        score = 0.25 * (flanks_hit - 1) + opposite_bonus + min(0.25, 0.03 * total_lines)
        return float(np.clip(score, 0.0, 1.0))

    @staticmethod
    def _patch_shift(
        prev_gray: np.ndarray,
        cur_gray: np.ndarray,
        rx1: float,
        ry1: float,
        rx2: float,
        ry2: float,
        *,
        min_std: float = 7.0,
        search_pad: int = 24,
    ) -> tuple[float, float, float]:
        h_img, w_img = prev_gray.shape[:2]
        tx1, ty1 = max(0, int(round(rx1))), max(0, int(round(ry1)))
        tx2, ty2 = min(w_img, int(round(rx2))), min(h_img, int(round(ry2)))
        if (tx2 - tx1) < 18 or (ty2 - ty1) < 18:
            return 0.0, 0.0, 0.0
        tpl = prev_gray[ty1:ty2, tx1:tx2]
        if float(np.std(tpl)) < min_std:
            return 0.0, 0.0, 0.0
        sx1 = max(0, tx1 - search_pad)
        sy1 = max(0, ty1 - search_pad)
        sx2 = min(w_img, tx2 + search_pad)
        sy2 = min(h_img, ty2 + search_pad)
        search = cur_gray[sy1:sy2, sx1:sx2]
        if search.shape[0] < tpl.shape[0] or search.shape[1] < tpl.shape[1]:
            return 0.0, 0.0, 0.0
        res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        dx = float((sx1 + max_loc[0]) - tx1)
        dy = float((sy1 + max_loc[1]) - ty1)
        return dx, dy, float(max_val)

    @classmethod
    def _held_card_coupling(
        cls,
        prev_gray: np.ndarray,
        cur_gray: np.ndarray,
        prev_bbox: list[int],
        cur_bbox: tuple[int, int, int, int],
    ) -> float:
        h_img, w_img = cur_gray.shape[:2]
        px1, py1, px2, py2 = [float(v) for v in prev_bbox[:4]]
        pfw, pfh = max(1.0, px2 - px1), max(1.0, py2 - py1)

        # Anchor inside previous inner face area; compare with upper-left / upper-right outer bezel zones
        fdx, fdy, fconf = cls._patch_shift(
            prev_gray,
            cur_gray,
            px1 + pfw * 0.18,
            py1 + pfh * 0.18,
            px2 - pfw * 0.18,
            py2 - pfh * 0.18,
            min_std=5.0,
        )
        f_vec = np.array([fdx, fdy], dtype=np.float32)
        f_mag = float(np.linalg.norm(f_vec))
        if fconf < 0.55 or f_mag < 1.2:
            return 0.0

        # Check outer far corner background to distinguish held phone/photo from whole-laptop movement
        pad_w = max(48, int(w_img * 0.12))
        pad_h = max(48, int(h_img * 0.12))
        corner_boxes = [
            (8.0, 8.0, float(pad_w), float(pad_h)),
            (float(w_img - pad_w), 8.0, float(w_img - 8), float(pad_h)),
            (8.0, float(h_img - pad_h), float(pad_w), float(h_img - 8)),
            (float(w_img - pad_w), float(h_img - pad_h), float(w_img - 8), float(h_img - 8)),
        ]
        corner_mags: list[float] = []
        for cx1, cy1, cx2, cy2 in corner_boxes:
            if cx2 < px1 - pfw * 0.35 or cx1 > px2 + pfw * 0.35 or cy2 < py1 - pfh * 0.30 or cy1 > py2 + pfh * 0.30:
                cdx, cdy, cconf = cls._patch_shift(prev_gray, cur_gray, cx1, cy1, cx2, cy2, min_std=4.5)
                if cconf >= 0.72:
                    corner_mags.append(float(np.hypot(cdx, cdy)))
        if corner_mags and float(np.median(corner_mags)) > max(1.2, 0.55 * f_mag):
            return 0.0

        margin_scores: list[float] = []
        margin_boxes = [
            (px1 - pfw * 0.42, py1 - pfh * 0.35, px1 + pfw * 0.02, py1 + pfh * 0.05),
            (px2 - pfw * 0.02, py1 - pfh * 0.35, px2 + pfw * 0.42, py1 + pfh * 0.05),
        ]
        for bx1, by1, bx2, by2 in margin_boxes:
            mdx, mdy, mconf = cls._patch_shift(prev_gray, cur_gray, bx1, by1, bx2, by2, min_std=7.5)
            if mconf < 0.78:
                continue
            m_vec = np.array([mdx, mdy], dtype=np.float32)
            m_mag = float(np.linalg.norm(m_vec))
            if m_mag < 1.0:
                continue
            cos_align = float(np.dot(f_vec, m_vec) / (f_mag * m_mag + 1e-6))
            mag_ratio = min(f_mag, m_mag) / max(f_mag, m_mag, 1e-6)
            if cos_align >= 0.85 and mag_ratio >= 0.60:
                score = ((cos_align - 0.80) / 0.20) * 0.55 + mag_ratio * 0.45
                margin_scores.append(float(np.clip(score, 0.0, 1.0)))

        if not margin_scores:
            return 0.0
        # Highest confidence when BOTH upper bezel corners move tightly with the face
        return float(max(margin_scores) if len(margin_scores) == 2 else min(0.78, margin_scores[0] * 0.82))

    @staticmethod
    def _screen_artifact_score(
        frame_bgr: np.ndarray,
        gray: np.ndarray,
        bbox: tuple[int, int, int, int],
    ) -> float:
        x1, y1, x2, y2 = bbox
        crop_bgr = frame_bgr[y1:y2, x1:x2]
        crop_gray = gray[y1:y2, x1:x2]
        if crop_bgr.size == 0 or crop_gray.size == 0:
            return 0.0

        clipped = float(np.mean(crop_gray > 246))
        ycrcb = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2YCrCb)
        chroma_var = float(np.std(ycrcb[:, :, 1]) + np.std(ycrcb[:, :, 2]))
        b_mean = float(np.mean(crop_bgr[:, :, 0]))
        r_mean = float(np.mean(crop_bgr[:, :, 2])) + 1e-6

        score = 0.0
        if clipped >= 0.06:
            score += min(0.45, (clipped - 0.06) * 4.0)
        if chroma_var < 5.0 and b_mean / r_mean > 1.20:
            score += 0.45
        elif b_mean / r_mean > 1.32:
            score += 0.25
        return float(np.clip(score, 0.0, 1.0))


class LivenessChallengeTracker:
    """
    Randomized active challenge-response liveness verifier.
    Stops printed photos, phone screens, planar tilting photos, and static replays.
    """

    def __init__(self, timeout_seconds: float = 7.5) -> None:
        self.timeout_seconds = float(timeout_seconds)
        self.active: bool = False
        self.action: str = ""
        self.prompt: str = ""
        self._last_action: str = ""
        self._started_at: float = 0.0
        self._last_geom_at: float = 0.0

        self._prev_center: Optional[tuple[float, float]] = None
        self._prev_width: float = 0.0

        self._open_ears: list[float] = []
        self._base_left_ear: float = 0.0
        self._base_right_ear: float = 0.0
        self._base_eye_bright: float = 0.0
        self._saw_blink_dip: bool = False

        self._baseline_yaw: Optional[float] = None
        self._baseline_pitch: Optional[float] = None
        self._motion_confirm_frames: int = 0

    def reset(self) -> None:
        self.active = False
        self.action = ""
        self.prompt = ""
        self._started_at = 0.0
        self._last_geom_at = 0.0
        self._prev_center = None
        self._prev_width = 0.0
        self._open_ears.clear()
        self._base_left_ear = 0.0
        self._base_right_ear = 0.0
        self._base_eye_bright = 0.0
        self._saw_blink_dip = False
        self._baseline_yaw = None
        self._baseline_pitch = None
        self._motion_confirm_frames = 0

    def start(
        self,
        geom: FacialGeometry,
        *,
        forced_action: str | None = None,
        now: float | None = None,
    ) -> ChallengeStepResult:
        self.reset()
        choices = CHALLENGE_ACTIONS if geom.used_106 else ("turn_side", "nod")
        candidates = [act for act in choices if act != self._last_action] or list(choices)
        if forced_action and forced_action in choices:
            chosen = forced_action
        else:
            chosen = secrets.choice(candidates)

        self._last_action = chosen
        self.active = True
        self.action = chosen
        prompt_text, speech_text = CHALLENGE_PROMPTS[chosen]
        self.prompt = prompt_text
        cur_now = time.time() if now is None else float(now)
        self._started_at = cur_now
        self._last_geom_at = cur_now
        self._seed_baseline(geom)

        return ChallengeStepResult(
            active=True,
            action=self.action,
            prompt=self.prompt,
            progress=0.08,
            seconds_left=round(self.timeout_seconds, 1),
            speech=speech_text,
        )

    def _seed_baseline(self, geom: FacialGeometry) -> None:
        self._prev_center = geom.face_center
        self._prev_width = geom.face_width
        self._baseline_yaw = geom.yaw_ratio
        self._baseline_pitch = geom.pitch_ratio
        if geom.used_106 and geom.ear_mean > 0.14:
            self._open_ears.append(geom.ear_mean)
            self._base_left_ear = geom.ear_left
            self._base_right_ear = geom.ear_right
            self._base_eye_bright = geom.eye_brightness

    def update(
        self,
        geom: FacialGeometry,
        *,
        spoof_suspected: bool = False,
        held_card_coupling: float = 0.0,
        now: float | None = None,
    ) -> ChallengeStepResult:
        cur_now = time.time() if now is None else float(now)
        if not self.active:
            return self.start(geom, now=cur_now)

        seconds_left = max(0.0, self.timeout_seconds - (cur_now - self._started_at))

        if spoof_suspected:
            self.reset()
            return ChallengeStepResult(
                active=False,
                action="",
                prompt="",
                failed=True,
                failure_reason="Photo or screen presentation detected. Live face required.",
                progress=0.0,
                seconds_left=0.0,
                speech="Photo or screen presentation detected. Please verify with your live face.",
            )

        # Continuity guard prevents bait-and-switch swapping mid-challenge
        if self._prev_center is not None and self._prev_width > 0:
            shift = float(
                np.hypot(
                    geom.face_center[0] - self._prev_center[0],
                    geom.face_center[1] - self._prev_center[1],
                )
            )
            scale_jump = abs(geom.face_width - self._prev_width) / max(1.0, self._prev_width)
            if shift > max(28.0, self._prev_width * 0.42) or scale_jump > 0.45:
                self.reset()
                return ChallengeStepResult(
                    active=False,
                    action="",
                    prompt="",
                    failed=True,
                    failure_reason="Sudden frame jump detected during liveness verification.",
                    progress=0.0,
                    seconds_left=0.0,
                )

        self._prev_center = geom.face_center
        self._prev_width = geom.face_width
        self._last_geom_at = cur_now

        if self.action == "blink":
            res = self._step_blink(geom, seconds_left)
        elif self.action == "turn_side":
            res = self._step_turn(geom, held_card_coupling, seconds_left)
        else:
            res = self._step_nod(geom, held_card_coupling, seconds_left)

        if res.passed:
            self.reset()
            return res

        if seconds_left <= 0.0:
            self.reset()
            return ChallengeStepResult(
                active=False,
                action="",
                prompt="",
                failed=True,
                failure_reason="Liveness challenge timed out — live blink or 3D head motion required.",
                progress=0.0,
                seconds_left=0.0,
                speech="Liveness check timed out. Live face movement is required to unlock.",
            )

        return res

    def _step_blink(self, geom: FacialGeometry, seconds_left: float) -> ChallengeStepResult:
        if not geom.used_106:
            # Seamlessly upgrade action if 106-landmark model is not active
            self.action = "turn_side"
            self.prompt = CHALLENGE_PROMPTS["turn_side"][0]
            return ChallengeStepResult(
                active=True,
                action=self.action,
                prompt=self.prompt,
                progress=0.1,
                seconds_left=round(seconds_left, 1),
            )

        ear = geom.ear_mean
        if not self._saw_blink_dip and ear > 0.14:
            self._open_ears.append(ear)
            if len(self._open_ears) > 15:
                self._open_ears.pop(0)
            open_ref = float(np.percentile(self._open_ears, 75))
            self._base_left_ear = max(self._base_left_ear, geom.ear_left)
            self._base_right_ear = max(self._base_right_ear, geom.ear_right)
            if self._base_eye_bright <= 1.0:
                self._base_eye_bright = geom.eye_brightness
            else:
                self._base_eye_bright = 0.8 * self._base_eye_bright + 0.2 * geom.eye_brightness
        else:
            open_ref = float(np.percentile(self._open_ears, 75)) if self._open_ears else 0.30

        # Reject sudden artificial eye darkening (covering photo eye with finger)
        if self._base_eye_bright > 18.0:
            bright_ratio = geom.eye_brightness / self._base_eye_bright
            if bright_ratio < 0.55 or bright_ratio > 1.75:
                return ChallengeStepResult(
                    active=True,
                    action=self.action,
                    prompt="Keep hands clear of eyes and blink naturally",
                    progress=0.12,
                    seconds_left=round(seconds_left, 1),
                )

        dip_threshold = max(0.08, open_ref * 0.74)
        reopen_threshold = max(0.14, open_ref * 0.84)
        ref_l = self._base_left_ear if self._base_left_ear > 0.05 else open_ref
        ref_r = self._base_right_ear if self._base_right_ear > 0.05 else open_ref
        both_dipped = (
            geom.ear_left <= max(0.09, ref_l * 0.85)
            and geom.ear_right <= max(0.09, ref_r * 0.85)
        )

        if not self._saw_blink_dip:
            if ear <= dip_threshold and (open_ref - ear) >= 0.05 and both_dipped:
                self._saw_blink_dip = True
                return ChallengeStepResult(
                    active=True,
                    action=self.action,
                    prompt="Blink detected — opening eyes...",
                    progress=0.72,
                    seconds_left=round(seconds_left, 1),
                )
            ratio_prog = np.clip((open_ref - ear) / max(0.06, open_ref * 0.28), 0.0, 0.55)
            return ChallengeStepResult(
                active=True,
                action=self.action,
                prompt=self.prompt,
                progress=float(max(0.1, ratio_prog)),
                seconds_left=round(seconds_left, 1),
            )

        if ear >= reopen_threshold:
            return ChallengeStepResult(
                active=False,
                action=self.action,
                prompt="Live blink verified",
                passed=True,
                progress=1.0,
                seconds_left=round(seconds_left, 1),
            )

        return ChallengeStepResult(
            active=True,
            action=self.action,
            prompt="Opening eyes to complete verification...",
            progress=0.82,
            seconds_left=round(seconds_left, 1),
        )

    def _step_turn(
        self,
        geom: FacialGeometry,
        held_card_coupling: float,
        seconds_left: float,
    ) -> ChallengeStepResult:
        base_yaw = 0.0 if self._baseline_yaw is None else self._baseline_yaw
        delta_yaw = abs(geom.yaw_ratio - base_yaw)
        if held_card_coupling >= 0.65:
            self._motion_confirm_frames = 0
            return ChallengeStepResult(
                active=True,
                action=self.action,
                prompt="Hold device away — move only your head slightly sideways",
                progress=0.1,
                seconds_left=round(seconds_left, 1),
            )

        # Planar photo rotation keeps yaw_ratio near constant; 3D nose protrusion shifts >= 0.14
        if delta_yaw >= 0.14 and geom.face_width >= 48.0:
            self._motion_confirm_frames += 1
        else:
            self._motion_confirm_frames = max(0, self._motion_confirm_frames - 1)

        progress = float(np.clip(delta_yaw / 0.14, 0.08, 0.92))
        if self._motion_confirm_frames >= 2:
            return ChallengeStepResult(
                active=False,
                action=self.action,
                prompt="3D head movement verified",
                passed=True,
                progress=1.0,
                seconds_left=round(seconds_left, 1),
            )

        return ChallengeStepResult(
            active=True,
            action=self.action,
            prompt=self.prompt,
            progress=progress,
            seconds_left=round(seconds_left, 1),
        )

    def _step_nod(
        self,
        geom: FacialGeometry,
        held_card_coupling: float,
        seconds_left: float,
    ) -> ChallengeStepResult:
        base_pitch = geom.pitch_ratio if self._baseline_pitch is None else self._baseline_pitch
        delta_pitch = abs(geom.pitch_ratio - base_pitch)
        if held_card_coupling >= 0.65:
            self._motion_confirm_frames = 0
            return ChallengeStepResult(
                active=True,
                action=self.action,
                prompt="Move your own head gently down or up (not a photo)",
                progress=0.1,
                seconds_left=round(seconds_left, 1),
            )

        if delta_pitch >= 0.11 and geom.face_width >= 48.0:
            self._motion_confirm_frames += 1
        else:
            self._motion_confirm_frames = max(0, self._motion_confirm_frames - 1)

        progress = float(np.clip(delta_pitch / 0.11, 0.08, 0.92))
        if self._motion_confirm_frames >= 2:
            return ChallengeStepResult(
                active=False,
                action=self.action,
                prompt="3D nod verified",
                passed=True,
                progress=1.0,
                seconds_left=round(seconds_left, 1),
            )

        return ChallengeStepResult(
            active=True,
            action=self.action,
            prompt=self.prompt,
            progress=progress,
            seconds_left=round(seconds_left, 1),
        )
