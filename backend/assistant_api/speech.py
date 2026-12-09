from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

from django.conf import settings


@dataclass
class SpeechTranscriptionResult:
    text: str
    language: str
    duration: float | None = None


class SpeechTranscriptionService:
    def __init__(self) -> None:
        self._model = None

    def transcribe(self, uploaded_file, language_hint: str = "hinglish") -> SpeechTranscriptionResult:
        model = self._get_model()
        suffix = os.path.splitext(getattr(uploaded_file, "name", "") or "")[1] or ".webm"

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
          for chunk in uploaded_file.chunks():
            temp_file.write(chunk)
          temp_path = temp_file.name

        try:
            language = self._resolve_language_hint(language_hint)
            segments, info = model.transcribe(
                temp_path,
                task="transcribe",
                language=language,
                beam_size=5,
                vad_filter=True,
                condition_on_previous_text=False,
                initial_prompt=self._build_initial_prompt(language_hint),
            )

            text = " ".join(segment.text.strip() for segment in segments).strip()
            return SpeechTranscriptionResult(
                text=text,
                language=getattr(info, "language", language or ""),
                duration=getattr(info, "duration", None),
            )
        finally:
            try:
                os.remove(temp_path)
            except OSError:
                pass

    def _get_model(self):
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:  # pragma: no cover - dependency/runtime issue
                raise RuntimeError(
                    "faster-whisper is not installed. Install backend requirements again to enable speech transcription."
                ) from exc

            self._model = WhisperModel(
                settings.VORTEX_STT_MODEL,
                device=settings.VORTEX_STT_DEVICE,
                compute_type=settings.VORTEX_STT_COMPUTE_TYPE,
            )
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
                "This audio may contain Hinglish, Hindi, English, and Roman Hindi words. "
                "Prefer faithful transcription over translation. "
                "Common mixed phrases include: kya, kaise, samajh, file, kholna, dikkat, "
                "mera, tumhara, code, project, please, aur, nahi, haan, theek, samjhao."
            )
        if lowered in {"hi", "hi-in", "hindi"}:
            return "This audio is primarily in Hindi. Transcribe faithfully in Hindi without translating."
        if lowered in {"en", "en-in", "en-us", "english"}:
            return "This audio is primarily in English. Transcribe faithfully without adding commentary."
        return "Transcribe the audio faithfully without translating or inventing missing words."
