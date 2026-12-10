from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import threading
import time
from typing import Optional

import cv2
import numpy as np
import onnxruntime as ort

from vortex.core.liveness import (
    FacialGeometry,
    Landmark106Analyzer,
    compute_facial_geometry,
)


ARCFACE_DST = np.array(
    [
        [38.2946, 51.6963],
        [73.5318, 51.5014],
        [56.0252, 71.7366],
        [41.5493, 92.3655],
        [70.7299, 92.2041],
    ],
    dtype=np.float32,
)


def l2_normalize(vec: np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    denom = float(np.linalg.norm(arr))
    if denom <= 1e-9:
        return arr
    return (arr / denom).astype(np.float32)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    a_norm = l2_normalize(a)
    b_norm = l2_normalize(b)
    if a_norm.size == 0 or b_norm.size == 0 or a_norm.size != b_norm.size:
        return 0.0
    return float(np.dot(a_norm, b_norm))


@dataclass
class DetectedFace:
    bbox: np.ndarray  # [x1, y1, x2, y2]
    det_score: float
    landmarks: np.ndarray  # (5, 2)
    area: float
    sharpness: float
    brightness: float
    frontal_score: float
    embedding: Optional[np.ndarray] = None


@dataclass
class FrameQualityMetrics:
    brightness: float
    contrast: float
    is_obstructed: bool
    is_low_light: bool
    is_backlit_or_flat: bool


@dataclass
class FaceMatchResult:
    matched: bool
    score: float
    best_template_score: float
    top_k_score: float
    centroid_score: float
    face_detected: bool
    det_score: float = 0.0
    sharpness: float = 0.0
    frontal_score: float = 0.0
    bbox: Optional[list[int]] = None
    landmarks_5: Optional[np.ndarray] = None
    quality_warning: str = ""
    enhancement_used: str = "none"


@dataclass
class FaceGallery:
    embeddings: np.ndarray  # (N, 512) float32 L2-normalized
    labels: list[str] = field(default_factory=list)
    updated_at: float = 0.0
    source: str = "none"  # none | legacy_faceprint | multi_pose_gallery

    @property
    def count(self) -> int:
        if self.embeddings is None or self.embeddings.size == 0:
            return 0
        return int(self.embeddings.shape[0])

    @property
    def centroid(self) -> Optional[np.ndarray]:
        if self.count == 0:
            return None
        return l2_normalize(np.mean(self.embeddings, axis=0))


def resolve_buffalo_model_dir(explicit_dir: str | Path | None = None, repo_root: Path | None = None) -> Optional[Path]:
    candidates: list[Path] = []
    if explicit_dir:
        candidates.append(Path(explicit_dir))
    if repo_root is not None:
        candidates.append(repo_root / "data" / "models" / "buffalo_l")
    candidates.append(Path.home() / ".insightface" / "models" / "buffalo_l")

    for candidate in candidates:
        det_path = candidate / "det_10g.onnx"
        rec_path = candidate / "w600k_r50.onnx"
        if det_path.is_file() and rec_path.is_file():
            return candidate
    return None


def analyze_frame_quality(frame_bgr: np.ndarray) -> FrameQualityMetrics:
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    brightness = float(np.mean(gray))
    contrast = float(np.std(gray))
    is_obstructed = brightness < 16.0 or (brightness < 24.0 and contrast < 6.0)
    is_low_light = brightness < 92.0
    is_backlit_or_flat = contrast < 36.0 or brightness > 190.0
    return FrameQualityMetrics(
        brightness=brightness,
        contrast=contrast,
        is_obstructed=is_obstructed,
        is_low_light=is_low_light,
        is_backlit_or_flat=is_backlit_or_flat,
    )


def enhance_webcam_frame(
    frame_bgr: np.ndarray,
    *,
    strength: str = "auto",
) -> tuple[np.ndarray, str]:
    """
    Improve degraded/low-light/backlit laptop webcam frames before detection/alignment.
    """
    metrics = analyze_frame_quality(frame_bgr)
    mode = strength
    if mode == "auto":
        if metrics.is_low_light:
            mode = "low_light"
        elif metrics.is_backlit_or_flat:
            mode = "clahe"
        else:
            mode = "none"

    if mode == "none":
        return frame_bgr, "none"

    out = frame_bgr.copy()

    if mode in {"low_light", "recovery"}:
        # Adaptive gamma lift targeting natural mid-tone luminance (~115/255)
        mean_norm = max(metrics.brightness / 255.0, 0.04)
        target_norm = 0.48 if mode == "low_light" else 0.56
        gamma = float(np.clip(np.log(target_norm) / np.log(mean_norm), 0.34, 0.88))
        if abs(gamma - 1.0) > 0.04:
            inv = np.array([((i / 255.0) ** gamma) * 255.0 for i in range(256)], dtype=np.uint8)
            out = cv2.LUT(out, inv)

        if mode == "recovery":
            # Mild edge-preserving noise suppression for high-ISO webcam grain
            out = cv2.bilateralFilter(out, d=5, sigmaColor=32, sigmaSpace=32)

    # Apply CLAHE only on luminance channel so skin chromaticity stays faithful
    lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clip = 2.4 if mode in {"low_light", "recovery"} else 1.8
    clahe = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_ch)
    merged = cv2.merge((l_eq, a_ch, b_ch))
    out = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)

    if mode == "recovery":
        blurred = cv2.GaussianBlur(out, (0, 0), sigmaX=1.1)
        out = cv2.addWeighted(out, 1.25, blurred, -0.25, 0)

    return out, mode


def _nms_boxes(dets: np.ndarray, thresh: float) -> list[int]:
    if dets.shape[0] == 0:
        return []
    x1 = dets[:, 0]
    y1 = dets[:, 1]
    x2 = dets[:, 2]
    y2 = dets[:, 3]
    scores = dets[:, 4]

    areas = np.maximum(0.0, x2 - x1 + 1.0) * np.maximum(0.0, y2 - y1 + 1.0)
    order = scores.argsort()[::-1]

    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])

        w = np.maximum(0.0, xx2 - xx1 + 1.0)
        h = np.maximum(0.0, yy2 - yy1 + 1.0)
        inter = w * h
        ovr = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        inds = np.where(ovr <= thresh)[0]
        order = order[inds + 1]
    return keep


class SCRFDDetector:
    """Pure ONNXRuntime SCRFD detector matching InsightFace det_10g.onnx."""

    def __init__(self, model_path: Path, ort_threads: int = 2) -> None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = ort_threads
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name
        self.output_names = [o.name for o in self.session.get_outputs()]
        self._feat_stride_fpn = [8, 16, 32]
        self._fmc = 3
        self._num_anchors = 2
        self._anchor_cache: dict[tuple[int, int, int], np.ndarray] = {}

    def _get_anchor_centers(self, height: int, width: int, stride: int) -> np.ndarray:
        key = (height, width, stride)
        cached = self._anchor_cache.get(key)
        if cached is not None:
            return cached
        centers = np.stack(np.mgrid[:height, :width][::-1], axis=-1).astype(np.float32)
        centers = (centers * stride).reshape((-1, 2))
        centers = np.stack([centers] * self._num_anchors, axis=1).reshape((-1, 2))
        if len(self._anchor_cache) < 32:
            self._anchor_cache[key] = centers
        return centers

    def detect(
        self,
        frame_bgr: np.ndarray,
        *,
        input_size: tuple[int, int] = (640, 640),
        score_thresh: float = 0.45,
        nms_thresh: float = 0.4,
    ) -> list[DetectedFace]:
        if frame_bgr is None or frame_bgr.size == 0:
            return []

        orig_h, orig_w = frame_bgr.shape[:2]
        in_w, in_h = input_size
        im_ratio = float(orig_h) / float(orig_w)
        model_ratio = float(in_h) / float(in_w)
        if im_ratio > model_ratio:
            new_h = in_h
            new_w = max(1, int(new_h / im_ratio))
        else:
            new_w = in_w
            new_h = max(1, int(new_w * im_ratio))

        det_scale = float(new_h) / float(orig_h)
        resized = cv2.resize(frame_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        det_img = np.zeros((in_h, in_w, 3), dtype=np.uint8)
        det_img[:new_h, :new_w, :] = resized

        blob = cv2.dnn.blobFromImage(
            det_img,
            1.0 / 128.0,
            (in_w, in_h),
            (127.5, 127.5, 127.5),
            swapRB=True,
        )
        net_outs = self.session.run(self.output_names, {self.input_name: blob})

        scores_list = []
        bboxes_list = []
        kps_list = []

        for idx, stride in enumerate(self._feat_stride_fpn):
            scores = net_outs[idx].reshape(-1)
            bbox_preds = net_outs[idx + self._fmc].reshape(-1, 4) * stride
            kps_preds = net_outs[idx + self._fmc * 2].reshape(-1, 10) * stride

            height = in_h // stride
            width = in_w // stride
            centers = self._get_anchor_centers(height, width, stride)

            pos_inds = np.where(scores >= score_thresh)[0]
            if pos_inds.size == 0:
                continue

            pos_centers = centers[pos_inds]
            pos_bboxes = bbox_preds[pos_inds]
            x1 = pos_centers[:, 0] - pos_bboxes[:, 0]
            y1 = pos_centers[:, 1] - pos_bboxes[:, 1]
            x2 = pos_centers[:, 0] + pos_bboxes[:, 2]
            y2 = pos_centers[:, 1] + pos_bboxes[:, 3]
            decoded_bboxes = np.stack([x1, y1, x2, y2], axis=-1) / det_scale

            pos_kps = kps_preds[pos_inds]
            decoded_kps = np.empty((pos_inds.size, 5, 2), dtype=np.float32)
            for k in range(5):
                decoded_kps[:, k, 0] = (pos_centers[:, 0] + pos_kps[:, 2 * k]) / det_scale
                decoded_kps[:, k, 1] = (pos_centers[:, 1] + pos_kps[:, 2 * k + 1]) / det_scale

            scores_list.append(scores[pos_inds])
            bboxes_list.append(decoded_bboxes)
            kps_list.append(decoded_kps)

        if not scores_list:
            return []

        all_scores = np.concatenate(scores_list, axis=0)
        all_bboxes = np.concatenate(bboxes_list, axis=0)
        all_kps = np.concatenate(kps_list, axis=0)

        pre_det = np.hstack((all_bboxes, all_scores[:, None])).astype(np.float32)
        order = pre_det[:, 4].argsort()[::-1]
        pre_det = pre_det[order]
        all_kps = all_kps[order]

        keep = _nms_boxes(pre_det, nms_thresh)
        faces: list[DetectedFace] = []
        for idx in keep:
            box = pre_det[idx, :4].copy()
            box[0] = float(np.clip(box[0], 0, orig_w - 1))
            box[1] = float(np.clip(box[1], 0, orig_h - 1))
            box[2] = float(np.clip(box[2], 0, orig_w - 1))
            box[3] = float(np.clip(box[3], 0, orig_h - 1))
            w = max(0.0, float(box[2] - box[0]))
            h = max(0.0, float(box[3] - box[1]))
            area = w * h
            if w < 28 or h < 28:
                continue

            kps = all_kps[idx]
            sharpness, brightness = _evaluate_face_crop_metrics(frame_bgr, box)
            frontal = _evaluate_frontal_pose(kps)
            faces.append(
                DetectedFace(
                    bbox=box,
                    det_score=float(pre_det[idx, 4]),
                    landmarks=kps,
                    area=area,
                    sharpness=sharpness,
                    brightness=brightness,
                    frontal_score=frontal,
                )
            )
        faces.sort(key=lambda f: f.area, reverse=True)
        return faces


def _evaluate_face_crop_metrics(frame_bgr: np.ndarray, bbox: np.ndarray) -> tuple[float, float]:
    x1, y1, x2, y2 = [int(round(v)) for v in bbox]
    crop = frame_bgr[max(0, y1) : max(1, y2), max(0, x1) : max(1, x2)]
    if crop.size == 0:
        return 0.0, 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    # Normalize crop size before Laplacian so distance doesn't skew blur metric
    norm_gray = cv2.resize(gray, (112, 112), interpolation=cv2.INTER_AREA)
    sharpness = float(cv2.Laplacian(norm_gray, cv2.CV_64F).var())
    brightness = float(np.mean(norm_gray))
    return sharpness, brightness


def _evaluate_frontal_pose(kps: np.ndarray) -> float:
    """
    Estimate how frontal the face is in [0.0, 1.0] from 5 landmarks:
    0=left_eye, 1=right_eye, 2=nose, 3=left_mouth, 4=right_mouth.
    """
    left_eye, right_eye, nose = kps[0], kps[1], kps[2]
    eye_dx = float(right_eye[0] - left_eye[0])
    if eye_dx <= 1e-3:
        return 0.0
    eye_dy = abs(float(right_eye[1] - left_eye[1]))
    roll_penalty = min(1.0, eye_dy / eye_dx)
    nose_ratio = (float(nose[0]) - float(left_eye[0])) / eye_dx
    yaw_offset = abs(nose_ratio - 0.5) * 2.0  # 0 at center, 1 at eye boundary
    score = max(0.0, 1.0 - 0.75 * yaw_offset - 0.35 * roll_penalty)
    return float(min(1.0, score))


def align_face_arcface(frame_bgr: np.ndarray, landmarks: np.ndarray) -> Optional[np.ndarray]:
    if landmarks is None or landmarks.shape != (5, 2):
        return None
    M, _ = cv2.estimateAffinePartial2D(
        landmarks.astype(np.float32),
        ARCFACE_DST,
        method=cv2.LMEDS,
    )
    if M is None:
        return None
    return cv2.warpAffine(frame_bgr, M, (112, 112), borderValue=0.0)


class ArcFaceEmbedder:
    """Pure ONNXRuntime ArcFace embedder matching InsightFace w600k_r50.onnx."""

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

    def _run_single(self, crop_bgr: np.ndarray) -> np.ndarray:
        blob = cv2.dnn.blobFromImage(
            crop_bgr,
            1.0 / 127.5,
            (112, 112),
            (127.5, 127.5, 127.5),
            swapRB=True,
        )
        output = self.session.run([self.output_name], {self.input_name: blob})[0][0]
        return l2_normalize(output)

    def embed(self, aligned_bgr: np.ndarray, *, use_tta: bool = True) -> np.ndarray:
        emb_orig = self._run_single(aligned_bgr)
        if not use_tta:
            return emb_orig
        flipped = cv2.flip(aligned_bgr, 1)
        emb_flip = self._run_single(flipped)
        return l2_normalize(emb_orig + emb_flip)


class FaceRecognitionEngine:
    """
    Production-grade face detection, low-light webcam adaptation,
    multi-template gallery persistence, and scoring.
    """

    def __init__(
        self,
        *,
        data_dir: Path,
        models_dir: str | Path | None = None,
        repo_root: Path | None = None,
        unlock_threshold: float = 0.45,
        keepalive_threshold: float = 0.37,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.legacy_face_file = self.data_dir / "faceprint.npy"
        self.gallery_file = self.data_dir / "face_gallery.npz"

        self.repo_root = repo_root or self.data_dir.parent
        self.explicit_models_dir = models_dir
        self.unlock_threshold = float(unlock_threshold)
        self.keepalive_threshold = float(keepalive_threshold)

        self._model_lock = threading.Lock()
        self._gallery_lock = threading.Lock()
        self._detector: Optional[SCRFDDetector] = None
        self._embedder: Optional[ArcFaceEmbedder] = None
        self._landmark_106: Optional[Landmark106Analyzer] = None
        self._models_error: str = ""
        self._gallery: Optional[FaceGallery] = None

    def ensure_models(self) -> tuple[bool, str]:
        if self._detector is not None and self._embedder is not None:
            return True, ""
        with self._model_lock:
            if self._detector is not None and self._embedder is not None:
                return True, ""
            model_dir = resolve_buffalo_model_dir(self.explicit_models_dir, self.repo_root)
            if model_dir is None:
                self._models_error = (
                    "InsightFace buffalo_l ONNX models (det_10g.onnx, w600k_r50.onnx) "
                    "were not found in data/models/buffalo_l or ~/.insightface/models/buffalo_l."
                )
                return False, self._models_error
            try:
                self._detector = SCRFDDetector(model_dir / "det_10g.onnx")
                self._embedder = ArcFaceEmbedder(model_dir / "w600k_r50.onnx")
                lm_106_path = model_dir / "2d106det.onnx"
                if lm_106_path.is_file():
                    self._landmark_106 = Landmark106Analyzer(lm_106_path)
                self._models_error = ""
                return True, ""
            except Exception as exc:
                self._models_error = f"Failed to initialize ONNX face models: {exc}"
                return False, self._models_error

    def load_gallery(self) -> FaceGallery:
        with self._gallery_lock:
            if self._gallery is not None:
                return self._gallery

            if self.gallery_file.is_file():
                try:
                    data = np.load(self.gallery_file, allow_pickle=False)
                    embs = np.asarray(data["embeddings"], dtype=np.float32)
                    if embs.ndim == 1:
                        embs = embs.reshape(1, -1)
                    embs = np.stack([l2_normalize(row) for row in embs], axis=0) if embs.size else np.empty((0, 512), dtype=np.float32)
                    labels = [str(x) for x in data["labels"].tolist()] if "labels" in data else [f"sample-{i+1}" for i in range(embs.shape[0])]
                    updated = float(data["updated_at"]) if "updated_at" in data else self.gallery_file.stat().st_mtime
                    self._gallery = FaceGallery(
                        embeddings=embs,
                        labels=labels,
                        updated_at=updated,
                        source="multi_pose_gallery" if embs.shape[0] > 0 else "none",
                    )
                    return self._gallery
                except Exception:
                    pass

            if self.legacy_face_file.is_file():
                try:
                    legacy = np.load(self.legacy_face_file).astype(np.float32)
                    if legacy.ndim == 1 and legacy.size == 512:
                        normed = l2_normalize(legacy).reshape(1, 512)
                        self._gallery = FaceGallery(
                            embeddings=normed,
                            labels=["legacy-faceprint"],
                            updated_at=self.legacy_face_file.stat().st_mtime,
                            source="legacy_faceprint",
                        )
                        return self._gallery
                except Exception:
                    pass

            self._gallery = FaceGallery(
                embeddings=np.empty((0, 512), dtype=np.float32),
                labels=[],
                updated_at=0.0,
                source="none",
            )
            return self._gallery

    def save_gallery(self, embeddings: np.ndarray, labels: list[str]) -> FaceGallery:
        with self._gallery_lock:
            if embeddings.size == 0:
                empty = np.empty((0, 512), dtype=np.float32)
                self._gallery = FaceGallery(embeddings=empty, labels=[], updated_at=time.time(), source="none")
                if self.gallery_file.exists():
                    self.gallery_file.unlink()
                if self.legacy_face_file.exists():
                    self.legacy_face_file.unlink()
                return self._gallery

            normed = np.stack([l2_normalize(row) for row in embeddings], axis=0).astype(np.float32)
            now = time.time()
            np.savez(
                self.gallery_file,
                embeddings=normed,
                labels=np.array(labels[: normed.shape[0]]),
                updated_at=np.array(now, dtype=np.float64),
            )
            centroid = l2_normalize(np.mean(normed, axis=0))
            np.save(self.legacy_face_file, centroid)
            self._gallery = FaceGallery(
                embeddings=normed,
                labels=list(labels[: normed.shape[0]]),
                updated_at=now,
                source="multi_pose_gallery",
            )
            return self._gallery

    def add_gallery_embeddings(
        self,
        new_embeddings: list[np.ndarray],
        labels: list[str],
        *,
        replace: bool = False,
        max_templates: int = 24,
    ) -> FaceGallery:
        if not new_embeddings:
            raise ValueError("No embeddings provided to save.")
        existing = self.load_gallery()
        new_arr = np.stack([l2_normalize(e) for e in new_embeddings], axis=0).astype(np.float32)

        if replace or existing.count == 0:
            merged = new_arr
            merged_labels = list(labels)
        else:
            merged = np.vstack([existing.embeddings, new_arr])
            merged_labels = [*existing.labels, *labels]

        # Keep most recent/diverse templates capped at max_templates
        if merged.shape[0] > max_templates:
            merged = merged[-max_templates:]
            merged_labels = merged_labels[-max_templates:]

        return self.save_gallery(merged, merged_labels)

    def has_enrolled_face(self) -> bool:
        return self.load_gallery().count > 0

    def has_106_landmarks(self) -> bool:
        return self._landmark_106 is not None

    def get_template_count(self) -> int:
        return self.load_gallery().count

    def detect_fast_face(self, frame_bgr: np.ndarray) -> Optional[DetectedFace]:
        """Fast SCRFD pass (320x320) without ArcFace embedding for 20 Hz liveness tracking."""
        ok, _ = self.ensure_models()
        if not ok or self._detector is None:
            return None
        enhanced, _ = enhance_webcam_frame(frame_bgr, strength="auto")
        faces = self._detector.detect(enhanced, input_size=(320, 320), score_thresh=0.40)
        if not faces:
            faces = self._detector.detect(enhanced, input_size=(640, 640), score_thresh=0.38)
        return faces[0] if faces else None

    def extract_facial_geometry(
        self,
        frame_bgr: np.ndarray,
        bbox: np.ndarray | list[int] | list[float],
        *,
        landmarks_5: Optional[np.ndarray] = None,
    ) -> FacialGeometry:
        pts_106 = None
        if self._landmark_106 is not None:
            try:
                pts_106 = self._landmark_106.predict(frame_bgr, bbox)
            except Exception:
                pts_106 = None
        return compute_facial_geometry(
            frame_bgr,
            bbox,
            landmarks_106=pts_106,
            landmarks_5=landmarks_5,
        )

    def detect_and_embed(
        self,
        frame_bgr: np.ndarray,
        *,
        allow_recovery_pass: bool = True,
        use_tta: bool = True,
    ) -> tuple[Optional[DetectedFace], str]:
        ok, err = self.ensure_models()
        if not ok or self._detector is None or self._embedder is None:
            return None, err or "models_unavailable"

        enhanced, enh_mode = enhance_webcam_frame(frame_bgr, strength="auto")
        faces = self._detector.detect(enhanced, score_thresh=0.36)

        if not faces and allow_recovery_pass:
            recovery, enh_mode = enhance_webcam_frame(frame_bgr, strength="recovery")
            faces = self._detector.detect(recovery, score_thresh=0.28)
            if faces:
                enhanced = recovery
            else:
                # Try upscaled center crop in case the user sits farther back on a 480p webcam
                h, w = recovery.shape[:2]
                y0, y1 = int(h * 0.1), int(h * 0.9)
                x0, x1 = int(w * 0.15), int(w * 0.85)
                center = recovery[y0:y1, x0:x1]
                if center.size > 0:
                    center_faces = self._detector.detect(center, score_thresh=0.28)
                    for cf in center_faces:
                        cf.bbox[0] += x0
                        cf.bbox[2] += x0
                        cf.bbox[1] += y0
                        cf.bbox[3] += y0
                        cf.landmarks[:, 0] += x0
                        cf.landmarks[:, 1] += y0
                    if center_faces:
                        faces = center_faces
                        enhanced = recovery
                        enh_mode = "recovery_zoom"

        if not faces:
            return None, enh_mode

        face = faces[0]
        aligned = align_face_arcface(enhanced, face.landmarks)
        if aligned is None:
            return face, enh_mode

        face.embedding = self._embedder.embed(aligned, use_tta=use_tta)
        return face, enh_mode

    def match_frame(
        self,
        frame_bgr: np.ndarray,
        *,
        threshold: float | None = None,
        allow_recovery_pass: bool = True,
    ) -> FaceMatchResult:
        gallery = self.load_gallery()
        if gallery.count == 0:
            return FaceMatchResult(
                matched=False,
                score=0.0,
                best_template_score=0.0,
                top_k_score=0.0,
                centroid_score=0.0,
                face_detected=False,
                quality_warning="No face profile enrolled yet.",
            )

        face, enh_mode = self.detect_and_embed(
            frame_bgr,
            allow_recovery_pass=allow_recovery_pass,
            use_tta=True,
        )
        if face is None or face.embedding is None:
            return FaceMatchResult(
                matched=False,
                score=0.0,
                best_template_score=0.0,
                top_k_score=0.0,
                centroid_score=0.0,
                face_detected=False,
                quality_warning="" if enh_mode not in {"models_unavailable"} else enh_mode,
                enhancement_used=enh_mode,
            )

        sims = gallery.embeddings @ face.embedding
        best_score = float(np.max(sims))
        k = min(3, sims.size)
        top_k_score = float(np.mean(np.sort(sims)[-k:]))
        centroid = gallery.centroid
        centroid_score = float(np.dot(centroid, face.embedding)) if centroid is not None else best_score

        if sims.size >= 3:
            combined = 0.65 * best_score + 0.25 * top_k_score + 0.10 * centroid_score
        else:
            combined = best_score

        # If enhanced frame score is borderline, also test raw frame alignment for robustness
        eff_threshold = self.unlock_threshold if threshold is None else float(threshold)
        if combined < eff_threshold and enh_mode != "none" and self._embedder is not None:
            raw_aligned = align_face_arcface(frame_bgr, face.landmarks)
            if raw_aligned is not None:
                raw_emb = self._embedder.embed(raw_aligned, use_tta=True)
                raw_sims = gallery.embeddings @ raw_emb
                raw_best = float(np.max(raw_sims))
                raw_top_k = float(np.mean(np.sort(raw_sims)[-k:]))
                raw_centroid = float(np.dot(centroid, raw_emb)) if centroid is not None else raw_best
                raw_combined = (
                    0.65 * raw_best + 0.25 * raw_top_k + 0.10 * raw_centroid
                    if raw_sims.size >= 3
                    else raw_best
                )
                if raw_combined > combined:
                    combined = raw_combined
                    best_score = raw_best
                    top_k_score = raw_top_k
                    centroid_score = raw_centroid

        quality_warning = ""
        if face.sharpness < 18.0:
            quality_warning = "Image is motion-blurred; hold still."
        elif face.frontal_score < 0.45:
            quality_warning = "Face angle is steep; face the camera more directly."
        elif face.brightness < 55.0:
            quality_warning = "Low light detected; recognition sensitivity boosted."

        return FaceMatchResult(
            matched=combined >= eff_threshold,
            score=float(combined),
            best_template_score=best_score,
            top_k_score=top_k_score,
            centroid_score=centroid_score,
            face_detected=True,
            det_score=face.det_score,
            sharpness=face.sharpness,
            frontal_score=face.frontal_score,
            bbox=[int(round(v)) for v in face.bbox.tolist()],
            landmarks_5=face.landmarks.copy() if face.landmarks is not None else None,
            quality_warning=quality_warning,
            enhancement_used=enh_mode,
        )
