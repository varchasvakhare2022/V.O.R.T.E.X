from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

from django.conf import settings

from .speech_guard import build_stt_bias, decode_audio_to_16k_mono, is_cuda_runtime_error, normalize_quiet_speech


@dataclass
class SpeechTranscriptionResult:
    text: str
    language: str
    duration: float | None = None


class SpeechTranscriptionService:
    def __init__(self) -> None:
        self._model = None

    def transcribe(self, uploaded_file, language_hint: str = "hinglish") -> SpeechTranscriptionResult:
        raw_bytes = b"".join(uploaded_file.chunks())
        audio_16k, decoded_duration = decode_audio_to_16k_mono(raw_bytes)
        language = self._resolve_language_hint(language_hint)
        initial_prompt, hotwords = build_stt_bias(language_hint)
        transcribe_kwargs = {
            "task": "transcribe",
            "language": language,
            "beam_size": 5,
            "vad_filter": True,
            "vad_parameters": {"min_silence_duration_ms": 350, "speech_pad_ms": 220},
            "condition_on_previous_text": False,
            "initial_prompt": initial_prompt,
            "hotwords": hotwords,
        }

        if audio_16k.size > 0:
            norm_audio = normalize_quiet_speech(audio_16k)
            text, detected_lang, info_duration = self._run_transcribe(norm_audio, transcribe_kwargs)
            return SpeechTranscriptionResult(
                text=text,
                language=detected_lang or language or "",
                duration=info_duration or decoded_duration,
            )

        suffix = os.path.splitext(getattr(uploaded_file, "name", "") or "")[1] or ".webm"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(raw_bytes)
            temp_path = temp_file.name

        try:
            text, detected_lang, info_duration = self._run_transcribe(temp_path, transcribe_kwargs)
            return SpeechTranscriptionResult(
                text=text,
                language=detected_lang or language or "",
                duration=info_duration,
            )
        finally:
            try:
                os.remove(temp_path)
            except OSError:
                pass

    def _run_transcribe(self, audio_input, transcribe_kwargs: dict) -> tuple[str, str, float | None]:
        model = self._get_model()
        try:
            segments, info = model.transcribe(audio_input, **transcribe_kwargs)
            segments_list = list(segments)
        except Exception as exc:
            if is_cuda_runtime_error(exc):
                model = self._get_model(force_cpu=True)
                segments, info = model.transcribe(audio_input, **transcribe_kwargs)
                segments_list = list(segments)
            else:
                raise
        kept: list[str] = []
        for segment in segments_list:
            if getattr(segment, "no_speech_prob", 0.0) > 0.75:
                continue
            if getattr(segment, "avg_logprob", 0.0) < -1.4:
                continue
            chunk = segment.text.strip()
            if chunk:
                kept.append(chunk)
        text = " ".join(kept).strip()
        return text, getattr(info, "language", "") or "", getattr(info, "duration", None)

    def _get_model(self, *, force_cpu: bool = False):
        if force_cpu or self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:  # pragma: no cover - dependency/runtime issue
                raise RuntimeError(
                    "faster-whisper is not installed. Install backend requirements again to enable speech transcription."
                ) from exc

            device = "cpu" if force_cpu else settings.VORTEX_STT_DEVICE
            compute_type = "int8" if force_cpu else settings.VORTEX_STT_COMPUTE_TYPE
            model_kwargs = {"device": device, "compute_type": compute_type}
            if device == "cpu":
                model_kwargs["cpu_threads"] = min(8, max(2, os.cpu_count() or 4))
            try:
                self._model = WhisperModel(
                    settings.VORTEX_STT_MODEL,
                    **model_kwargs,
                )
            except Exception as exc:
                if not force_cpu and device != "cpu" and is_cuda_runtime_error(exc):
                    self._model = WhisperModel(
                        settings.VORTEX_STT_MODEL,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=min(8, max(2, os.cpu_count() or 4)),
                    )
                else:
                    raise
        return self._model

    def _resolve_language_hint(self, hint: str) -> str | None:
        lowered = (hint or "").strip().lower()
        if lowered in {"hinglish", "mixed", "auto"}:
            return None
        if lowered in {"hi", "hi-in", "hindi"}:
            return "hi"
        if lowered in {"en", "en-in", "en-us", "english"}:
            return "en"
        return None

    def _build_initial_prompt(self, hint: str) -> str:
        lowered = (hint or "").strip().lower()
        if lowered in {"hinglish", "mixed", "auto"}:
            return (
                "Vortex, Hey Vortex, open Chrome, check battery, kya haal hai, kaise ho, "
                "file kholna, code, project, please, aur, nahi, haan, theek, samjhao."
            )
        if lowered in {"hi", "hi-in", "hindi"}:
            return "नमस्ते वोर्टेक्स, कृपया कमांड ध्यान से लिखें।"
        if lowered in {"en", "en-in", "en-us", "english"}:
            return "Vortex, open Chrome, check battery, remember this note."
        return "Vortex, open Chrome, check battery."
