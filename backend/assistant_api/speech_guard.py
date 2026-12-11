from __future__ import annotations

from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import io
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from typing import Optional
import uuid
import wave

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
    "vorteks",
    "vortes",
    "bortex",
    "warteks",
    "forteks",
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
    "thank you very much",
    "thank you very much.",
    "thanks for watching",
    "thanks for watching.",
    "thanks for watching!",
    "bye",
    "bye.",
    "bye-bye",
    "you",
    "you.",
    "...",
    "subtitles by",
    "amara.org",
}

HALLUCINATION_SUBSTRINGS = (
    "thanks for watching",
    "thank you for watching",
    "see you in the next video",
    "see you next time",
    "like and subscribe",
    "subscribe to my channel",
    "subscribe to the channel",
    "hit the bell",
    "thanks for listening",
    "subtitles by",
    "amara.org",
    "translated by",
    "mbc ",
)

HOTWORD_ECHO_RE = re.compile(
    r"^(?:chrome|google\s+chrome|antigravity(?:\s+ide)?|vs\s*code|visual\s+studio\s+code|notepad|settings|youtube|spotify|brave|discord|whatsapp)"
    r"(?:\s*,\s*(?:chrome|google\s+chrome|antigravity(?:\s+ide)?|vs\s*code|visual\s+studio\s+code|notepad|settings|youtube|spotify|brave|discord|whatsapp))+$",
    re.IGNORECASE,
)

# Standalone bare app/brand names without any action verb or question (classic Whisper hotword phantom)
BARE_PHANTOM_APP_RE = re.compile(
    r"^(?:antigravity(?:\s+ide)?|anti[\s-]+gravity|chrome|google\s+chrome|shrome|crome|brave(?:\s+browser)?|"
    r"edge|microsoft\s+edge|firefox|vs\s*code|visual\s+studio\s+code|notepad|spotify|discord|whatsapp|"
    r"telegram|youtube|settings|windows|google|calculator|terminal|powershell|cmd)$",
    re.IGNORECASE,
)


def is_whisper_hallucination(text: str) -> bool:
    """Detect common Whisper silence/outro/hotword hallucinations before routing or follow-up acceptance."""
    lowered = " ".join((text or "").strip().lower().split()).strip(".,!?;:\"' ")
    if not lowered or len(lowered) < 2 or lowered in WHISPER_HALLUCINATIONS:
        return True
    if any(sub in lowered for sub in HALLUCINATION_SUBSTRINGS):
        return True
    if HOTWORD_ECHO_RE.match(lowered):
        return True
    if BARE_PHANTOM_APP_RE.match(lowered):
        return True
    words = lowered.split()
    if len(words) >= 6 and len(set(words)) <= 2:
        return True
    return False

CONVERSATION_FILLERS = {
    "hmm",
    "hm",
    "uh",
    "um",
    "yeah",
    "yes",
    "no",
    "nope",
    "yep",
    "ok",
    "okay",
    "alright",
    "right",
    "haan",
    "nahi",
    "achha",
    "acha",
    "thanks",
    "thank you",
    "welcome",
    "sorry",
    "hello",
    "hi",
    "hey",
    "bye",
    "good night",
    "good morning",
    "good evening",
    "what",
    "why",
    "who",
    "really",
    "seriously",
    "oh",
    "ah",
    "nice",
    "cool",
    "fine",
    "sure",
    "wait",
    "hold on",
}

HUMAN_ADDRESSED_RE = re.compile(
    r"^(?:(?:hey|hi|hello|yo)\s+(?:man|bro|dude|mate|bhai|yaar|dost|mom|mummy|maa|dad|papa|baba|sis|sister|brother|friend|friends|guys|everyone|baby|honey|babe|there)\b|"
    r"(?:bro|man|dude|bhai|yaar|dost|mom|mummy|maa|dad|papa|baba|listen|look)\b)",
    re.IGNORECASE,
)

THIRD_PARTY_HUMAN_RE = re.compile(
    r"\b(?:bro|man|dude|mate|bhai|yaar|dost|mom|mummy|maa|dad|papa|baba|sis|sister|brother|friend|friends|guys)\b",
    re.IGNORECASE,
)

SOCIAL_CONVO_RE = re.compile(
    r"\b(?:what are you doing(?:\s+tonight|\s+later)?|are you coming|are you free|"
    r"call you later|call me back|on the phone|did you eat|did you watch|talk to you|"
    r"miss you|love you|happy birthday|see you soon|see you later|wait a minute|wait a second|one second|"
    r"give me a minute|kaisa hai|kya kar raha|kya kar rahe|baad mein baat|ghar kab|khana khaya)\b",
    re.IGNORECASE,
)

FIRST_OR_THIRD_PERSON_NARRATIVE_RE = re.compile(
    r"^(?:i|i'm|im|i'll|i've|we|we're|he|he's|she|she's|they|they're|my friend|my mom|my dad|you know|actually|so basically|today i|yesterday|tomorrow)\b",
    re.IGNORECASE,
)

PHYSICAL_WORLD_NOUN_RE = re.compile(
    r"\b(?:door|fridge|bottle|cup|glass|plate|bag|jacket|shoes|tv|television|fan|air conditioner|heater|stove|kettle|curtain|lights?|lamp|bed|gate|car|bike)\b",
    re.IGNORECASE,
)

POLITE_CMD_PREFIX_RE = re.compile(
    r"^(?:ok|okay|alright|all right|sure|yeah|yes|well|so|please|pls|kindly|hey|hi|yo|"
    r"can you please|can you|could you please|could you|would you please|would you|will you|"
    r"i want you to|i need you to|i would like you to|i'd like you to|i want to|i need to|i'd like to|"
    r"help me(?:\s+to)?|go ahead and|just|now)(?:[,.:;!?-]*\s+|\s+)",
    re.IGNORECASE,
)

DIRECT_STANDALONE_COMMANDS = {
    "screenshot",
    "mute",
    "unmute",
    "pause",
    "resume",
    "minimize",
    "maximize",
    "restore",
    "refresh",
    "reload",
    "undo",
    "redo",
    "copy",
    "paste",
    "scroll up",
    "scroll down",
    "volume up",
    "volume down",
    "zoom in",
    "zoom out",
    "alt tab",
    "list windows",
    "show windows",
    "lock laptop",
    "lock screen",
    "lock computer",
    "sleep laptop",
    "what's on screen",
    "whats on screen",
    "what's on my screen",
    "read screen",
}

FOLLOWUP_SINGLE_WORD_ALLOW = DIRECT_STANDALONE_COMMANDS | {
    "confirm",
    "approve",
    "cancel",
    "abort",
    "retry",
    "stop",
}

DIRECT_ACTION_VERB_RE = re.compile(
    r"^(?:open|launch|start|run|close|quit|exit|kill|shut\s+down|shutdown|restart|reboot|lock|unlock|sleep|hibernate|"
    r"minimize|maximize|restore|focus|switch\s+to|snap|list|show|click|double\s+click|right\s+click|tap|press|hit|"
    r"type|write|scroll|swipe|drag|copy|paste|cut|undo|redo|select|save|search|google|find|look\s+up|check|"
    r"inspect|read|summarize|explain|calculate|define|translate|describe|tell|answer|reply|respond|speak|talk|say|"
    r"play|pause|resume|stop|next|previous|skip|mute|unmute|"
    r"increase|decrease|raise|lower|turn\s+up|turn\s+down|turn\s+on|turn\s+off|adjust|set|take|capture|screenshot|"
    r"remember|remind|note|join|connect|disconnect|refresh|reload|zoom|kholo|band\s+karo|batao)\b(?:\s+\S+|$)",
    re.IGNORECASE,
)

DIRECT_INFO_QUERY_RE = re.compile(
    r"^(?:"
    r"what(?:'s| is| are| can| could| do| does| did| would| will| should)\s+\S+.*|"
    r"who(?:'s| is| are| made| built| created| invented| wrote| founded)\s+\S+.*|"
    r"where(?:'s| is| are| can| do)\s+\S+.*|"
    r"when(?:'s| is| are| was| were| did| do| does| will)\s+\S+.*|"
    r"which\s+\S+\s+\S+.*|"
    r"why\s+(?:is|are|aren't|isn't|did|didn't|do|don't|does|doesn't|would|can't|won't)\s+\S+.*|"
    r"how\s+(?:are\s+you|is\s+it\s+going|do|does|did|can|could|should|would|to|many|much|long|far|fast|old|tall|big|smart|is|are)\b.*|"
    r"(?:can|could|would|will|do|did|are|have)\s+you\s+(?:help|talk|speak|hear|understand|listen|answer|reply|respond|work|explain|tell|show|do|know|think|remember|see|read|open|close|search|find|make|write|create|fix|check)\b.*|"
    r"are\s+you\s+(?:there|awake|listening|alive|ready|online|working|here|sure)\b.*|"
    r"(?:tell\s+me|speak\s+to\s+me|talk\s+to\s+me|answer\s+me|can\s+we\s+talk|let(?:'s|\s+us)\s+talk|introduce\s+yourself)\b.*|"
    r"what\s+time\s+is\s+it\b|"
    r"(?:battery|ram|memory|cpu|disk|system)\s+(?:status|health|telemetry|usage|level|percentage)\b|"
    r"(?:awaaz|volume)\s+(?:badhao|kam\s+karo|mute|band)\b|"
    r"(?:battery|ram|cpu|time|date|weather)\s+(?:check\s+karo|batao)\b|"
    r"(?:chrome|notepad|settings|youtube|laptop|calculator|terminal)\s+(?:kholo|band\s+karo|lock\s+karo)\b|"
    r"kya\s+(?:time|hua|hal|haai|chal|kar\s+sakte)\b.*"
    r")$",
    re.IGNORECASE,
)


def classify_direct_command(transcript: str) -> Optional[str]:
    """
    Identify clean imperative laptop commands and direct human-to-bot questions/dialogue
    while rejecting casual room conversation, phone calls, and third-party banter.
    Returns cleaned command/utterance string if confident, else None.
    """
    cleaned = " ".join((transcript or "").strip().split())
    stripped = cleaned.strip(".,!?;:\"' ")
    if not stripped:
        return None

    low = stripped.lower()
    if low in CONVERSATION_FILLERS or len(low) < 3:
        return None
    if len(stripped.split()) > 28:
        return None
    if HUMAN_ADDRESSED_RE.match(low) or THIRD_PARTY_HUMAN_RE.search(low) or SOCIAL_CONVO_RE.search(low):
        return None
    if PHYSICAL_WORLD_NOUN_RE.search(low) and "windows" not in low:
        return None

    candidate = stripped
    for _ in range(3):
        m = POLITE_CMD_PREFIX_RE.match(candidate)
        if not m:
            break
        rest = candidate[m.end() :].strip(" ,.:;!?-")
        if not rest:
            break
        candidate = rest

    # Normalize Whisper pause punctuation right after an action verb (e.g. "open, Brave Browser" -> "open Brave Browser")
    candidate = re.sub(
        r"^(open|launch|start|run|close|quit|exit|kill|focus|check|search|find|lock)\s*[,.:;]+\s+",
        r"\1 ",
        candidate,
        flags=re.IGNORECASE,
    )

    if not candidate:
        return None
    cand_low = candidate.lower()
    if cand_low in CONVERSATION_FILLERS:
        return None
    if THIRD_PARTY_HUMAN_RE.search(cand_low) or SOCIAL_CONVO_RE.search(cand_low):
        return None
    if FIRST_OR_THIRD_PERSON_NARRATIVE_RE.match(cand_low):
        return None

    if cand_low in DIRECT_STANDALONE_COMMANDS:
        return candidate
    if DIRECT_INFO_QUERY_RE.match(cand_low):
        return candidate
    if DIRECT_ACTION_VERB_RE.match(cand_low):
        # Single ambiguous words like "open" or "check" with no object shouldn't fire alone
        if len(cand_low.split()) >= 2 or cand_low in DIRECT_STANDALONE_COMMANDS:
            return candidate
    if DIRECT_INFO_QUERY_RE.match(low) and not FIRST_OR_THIRD_PERSON_NARRATIVE_RE.match(low):
        return stripped
    return None


def _l2_norm(vec: np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    denom = float(np.linalg.norm(arr))
    if denom <= 1e-9:
        return arr
    return (arr / denom).astype(np.float32)


def is_cuda_runtime_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(tok in msg for tok in ("cublas", "cudnn", "cuda", "curand", "cufft"))


def _decode_pcm_wav_16k(audio_bytes: bytes) -> Optional[tuple[np.ndarray, float]]:
    if len(audio_bytes) < 44 or audio_bytes[:4] != b"RIFF" or audio_bytes[8:12] != b"WAVE":
        return None
    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            rate = wf.getframerate()
            frames = wf.getnframes()
            if frames <= 0 or rate != 16000 or sampwidth not in (2, 4):
                return None
            raw = wf.readframes(frames)
        if sampwidth == 2:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        else:
            arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        if channels > 1:
            arr = arr.reshape(-1, channels).mean(axis=1).astype(np.float32)
        return arr, float(arr.size) / 16000.0
    except Exception:
        return None


def decode_audio_to_16k_mono(audio_bytes: bytes) -> tuple[np.ndarray, float]:
    """Decode compressed browser audio (webm/opus/wav/mp4) to 16kHz float32 mono."""
    if not audio_bytes:
        return np.empty(0, dtype=np.float32), 0.0

    wav_fast = _decode_pcm_wav_16k(audio_bytes)
    if wav_fast is not None:
        return wav_fast

    try:
        container = av.open(io.BytesIO(audio_bytes))
    except Exception:
        return np.empty(0, dtype=np.float32), 0.0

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
        tail = resampler.resample(None)
        if tail:
            tail_frames = tail if isinstance(tail, list) else [tail]
            for out_frame in tail_frames:
                arr = out_frame.to_ndarray()
                if arr.ndim > 1:
                    arr = arr.reshape(-1)
                chunks.append(arr.astype(np.float32, copy=False))
    except Exception:
        pass
    finally:
        container.close()

    if not chunks:
        return np.empty(0, dtype=np.float32), 0.0

    audio = np.concatenate(chunks, axis=0)
    duration = float(audio.size) / 16000.0
    return audio, duration


def analyze_speech_energy(audio_16k: np.ndarray) -> dict[str, float]:
    """Measure frame-level active speech RMS/duration so silent pauses don't fail quiet laptop mics."""
    if audio_16k is None or audio_16k.size == 0:
        return {
            "duration": 0.0,
            "peak": 0.0,
            "rms": 0.0,
            "active_rms": 0.0,
            "active_seconds": 0.0,
            "noise_floor": 0.0,
        }

    arr = np.asarray(audio_16k, dtype=np.float32).reshape(-1)
    arr = arr - float(np.mean(arr))
    duration = float(arr.size) / 16000.0
    peak = float(np.max(np.abs(arr)))
    rms = float(np.sqrt(np.mean(arr ** 2)))

    frame_len = 320  # 20ms at 16kHz
    usable = (arr.size // frame_len) * frame_len
    if usable < frame_len:
        return {
            "duration": duration,
            "peak": peak,
            "rms": rms,
            "active_rms": rms,
            "active_seconds": duration if rms >= 0.0012 else 0.0,
            "noise_floor": rms,
        }

    frames = arr[:usable].reshape(-1, frame_len)
    frame_rms = np.sqrt(np.mean(frames ** 2, axis=1))
    noise_floor = float(np.percentile(frame_rms, 15))
    # Cap adaptive threshold relative to signal peak so continuous clean speech isn't penalized
    active_thresh = max(0.0007, min(noise_floor * 2.5, peak * 0.22))
    voiced_mask = frame_rms >= active_thresh
    active_seconds = float(np.sum(voiced_mask)) * 0.02

    top_k = max(1, int(np.ceil(frame_rms.size * 0.35)))
    top_rms = float(np.sqrt(np.mean(np.sort(frame_rms)[-top_k:] ** 2)))
    voiced_rms = float(np.sqrt(np.mean(frame_rms[voiced_mask] ** 2))) if np.any(voiced_mask) else top_rms
    active_rms = max(voiced_rms, top_rms)

    return {
        "duration": duration,
        "peak": peak,
        "rms": rms,
        "active_rms": active_rms,
        "active_seconds": active_seconds,
        "noise_floor": noise_floor,
    }


def _query_or_unmute_windows_mic(*, unmute: bool = False) -> dict:
    """Inspect or unmute the default Windows capture endpoint via CoreAudio COM."""
    if sys.platform != "win32":
        return {"supported": False, "muted": False, "volume_percent": None}

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.ULONG),
            ("Data2", wintypes.USHORT),
            ("Data3", wintypes.USHORT),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        def __init__(self, spec: str) -> None:
            parsed = uuid.UUID(spec)
            super().__init__(
                parsed.time_low,
                parsed.time_mid,
                parsed.time_hi_version,
                (ctypes.c_ubyte * 8)(*parsed.bytes[8:]),
            )

    def _release(ptr: ctypes.c_void_p | None) -> None:
        if ptr and ptr.value:
            try:
                vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                rel = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtbl[2])
                rel(ptr)
            except Exception:
                pass

    ole32 = ctypes.windll.ole32
    co_hr = ole32.CoInitialize(None)
    p_enum = ctypes.c_void_p()
    p_dev = ctypes.c_void_p()
    p_vol = ctypes.c_void_p()
    try:
        clsid_enum = _GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
        iid_enum = _GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        iid_vol = _GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")

        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid_enum),
            None,
            1,
            ctypes.byref(iid_enum),
            ctypes.byref(p_enum),
        )
        if hr < 0 or not p_enum.value:
            return {"supported": False, "muted": False, "volume_percent": None}

        enum_vtbl = ctypes.cast(ctypes.cast(p_enum, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        get_default = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(enum_vtbl[4])
        if get_default(p_enum, 1, 0, ctypes.byref(p_dev)) < 0 or not p_dev.value:
            return {"supported": False, "muted": False, "volume_percent": None}

        dev_vtbl = ctypes.cast(ctypes.cast(p_dev, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        activate = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(_GUID), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(dev_vtbl[3])
        if activate(p_dev, ctypes.byref(iid_vol), 1, None, ctypes.byref(p_vol)) < 0 or not p_vol.value:
            return {"supported": False, "muted": False, "volume_percent": None}

        vol_vtbl = ctypes.cast(ctypes.cast(p_vol, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        get_vol = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(vol_vtbl[9])
        get_mute = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vol_vtbl[15])

        if unmute:
            set_mute = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p)(vol_vtbl[14])
            set_mute(p_vol, wintypes.BOOL(False), None)
            cur_lvl = ctypes.c_float()
            if get_vol(p_vol, ctypes.byref(cur_lvl)) >= 0 and cur_lvl.value < 0.45:
                set_vol = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p)(vol_vtbl[7])
                set_vol(p_vol, ctypes.c_float(0.80), None)

        level = ctypes.c_float()
        muted = wintypes.BOOL()
        get_vol(p_vol, ctypes.byref(level))
        get_mute(p_vol, ctypes.byref(muted))
        return {
            "supported": True,
            "muted": bool(muted.value),
            "volume_percent": round(float(level.value) * 100.0, 1),
        }
    except Exception:
        return {"supported": False, "muted": False, "volume_percent": None}
    finally:
        _release(p_vol)
        _release(p_dev)
        _release(p_enum)
        if co_hr in (0, 1):
            ole32.CoUninitialize()


def get_windows_mic_status() -> dict:
    return _query_or_unmute_windows_mic(unmute=False)


def unmute_windows_mic() -> dict:
    return _query_or_unmute_windows_mic(unmute=True)


def normalize_quiet_speech(
    audio_16k: np.ndarray,
    *,
    target_rms: float = 0.08,
    max_gain: float = 12.0,
) -> np.ndarray:
    """Boost clean low-gain laptop mic speech gently before WebRTC VAD / Whisper / Resemblyzer."""
    if audio_16k is None or audio_16k.size == 0:
        return np.empty(0, dtype=np.float32)

    arr = np.asarray(audio_16k, dtype=np.float32).reshape(-1)
    arr = arr - float(np.mean(arr))
    metrics = analyze_speech_energy(arr)
    if metrics["peak"] < 0.0012 or metrics["active_rms"] < 0.0008:
        return arr

    if metrics["active_rms"] < target_rms:
        gain = min(
            max_gain,
            target_rms / max(metrics["active_rms"], 1e-6),
            0.92 / max(metrics["peak"], 1e-6),
        )
        if gain > 1.05:
            arr = arr * gain

    return np.clip(arr, -0.98, 0.98).astype(np.float32)


@dataclass
class DirectedParseResult:
    accepted: bool
    action: str  # command | wake_only | sleep | ignored
    command: str
    reason: str
    wake_detected: bool


def parse_directed_utterance(
    transcript: str,
    *,
    in_followup_window: bool = False,
    allow_direct_commands: bool = True,
) -> DirectedParseResult:
    """
    Distinguish commands directed at VORTEX (either via wake word OR clear imperative command syntax)
    from normal conversation, phone calls, or casual background mentions.
    """
    cleaned = " ".join((transcript or "").strip().split())
    lowered = cleaned.lower().strip(".,!?;:\"' ")
    if is_whisper_hallucination(cleaned):
        return DirectedParseResult(
            accepted=False,
            action="ignored",
            command="",
            reason="empty_or_filler",
            wake_detected=False,
        )

    if any(phrase in lowered for phrase in SLEEP_PHRASES) and (in_followup_window or ANY_WAKE_RE.search(cleaned)):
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
        # Whisper tiny can occasionally echo "Hey Vortex, Hey Vortex" on short wake clips; strip repeated wake prefixes
        while cmd:
            nested = PREFIX_WAKE_RE.match(cmd)
            if not nested:
                break
            cmd = nested.group("cmd").strip(" ,.:;!?-")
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
        # Allow genuine questions/commands addressed about VORTEX directly (e.g. "What can Vortex do?",
        # "Why isn't Vortex talking?") while keeping third-party narratives as casual_mention.
        if allow_direct_commands:
            direct_with_name = classify_direct_command(cleaned)
            if direct_with_name:
                return DirectedParseResult(
                    accepted=True,
                    action="command",
                    command=direct_with_name,
                    reason="direct_command",
                    wake_detected=True,
                )
        return DirectedParseResult(
            accepted=False,
            action="ignored",
            command="",
            reason="casual_mention",
            wake_detected=True,
        )

    if in_followup_window:
        if (
            lowered in CONVERSATION_FILLERS
            or HUMAN_ADDRESSED_RE.match(lowered)
            or SOCIAL_CONVO_RE.search(lowered)
            or (PHYSICAL_WORLD_NOUN_RE.search(lowered) and "windows" not in lowered)
            or BARE_PHANTOM_APP_RE.match(lowered)
        ):
            return DirectedParseResult(
                accepted=False,
                action="ignored",
                command="",
                reason="followup_filler",
                wake_detected=False,
            )
        if len(lowered.split()) == 1 and lowered not in FOLLOWUP_SINGLE_WORD_ALLOW:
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

    if allow_direct_commands:
        direct_cmd = classify_direct_command(cleaned)
        if direct_cmd:
            return DirectedParseResult(
                accepted=True,
                action="command",
                command=direct_cmd,
                reason="direct_command",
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
        prepared = normalize_quiet_speech(audio_16k)
        wav = preprocess_wav(prepared, source_sr=16000)
        if wav.size < 1600:
            wav = prepared
        emb = encoder.embed_utterance(wav)
        return _l2_norm(emb)

    def verify_speaker(
        self,
        audio_16k: np.ndarray,
        duration_sec: float,
        *,
        camera_presence: str = "owner",
    ) -> tuple[bool, float]:
        gallery, source = self.load_gallery()
        if gallery.shape[0] == 0 or not self.guard_enabled:
            return True, 1.0

        probe = self.embed_audio(audio_16k)
        sims = gallery @ probe
        best = float(np.max(sims))
        mean_emb = _l2_norm(np.mean(gallery, axis=0))
        centroid_sim = float(np.dot(mean_emb, probe))
        score = 0.7 * best + 0.3 * centroid_sim if gallery.shape[0] > 1 else best

        if source == "legacy_voiceprint":
            # Legacy single-vector voiceprints have wider variance across mics until re-enrolled in Voice Lab;
            # when 24/7 Face Guard already confirms the owner on camera, soften the single-vector floor slightly.
            eff_thresh = max(0.36, self.threshold - 0.24) if camera_presence == "owner" else max(0.46, self.threshold - 0.14)
        elif duration_sec < 1.15:
            eff_thresh = max(0.48, self.threshold - (0.10 if camera_presence == "owner" else 0.06))
        else:
            eff_thresh = max(0.48, self.threshold - 0.04) if camera_presence == "owner" else self.threshold
        return score >= eff_thresh, score

    def enroll_sample(self, audio_16k: np.ndarray, *, reset: bool = False) -> tuple[bool, str, dict]:
        metrics = analyze_speech_energy(audio_16k)
        if metrics["duration"] < 0.70:
            return (
                False,
                f"Recording was too short ({metrics['duration']:.1f}s). Speak clearly for 2-3 seconds.",
                self.get_status(),
            )
        if metrics["peak"] < 0.0018 or metrics["active_rms"] < 0.0008:
            mic = get_windows_mic_status()
            if mic.get("muted"):
                vol = mic.get("volume_percent")
                vol_note = f", gain {vol:.0f}%" if isinstance(vol, (int, float)) else ""
                return (
                    False,
                    f"No clear voice detected — your Windows microphone is MUTED (mic level {metrics['active_rms']:.4f}{vol_note}). Click 'Unmute Windows Mic' above or turn off your mic's mute switch, then record again.",
                    self.get_status(),
                )
            if isinstance(mic.get("volume_percent"), (int, float)) and mic["volume_percent"] <= 5.0:
                return (
                    False,
                    f"No clear voice detected — Windows mic input volume is {mic['volume_percent']:.0f}%. Increase mic volume above 50% and record again.",
                    self.get_status(),
                )
            return (
                False,
                f"No clear voice detected (mic level {metrics['active_rms']:.4f}). Check your selected microphone in Device Diagnostics and speak normally.",
                self.get_status(),
            )
        if metrics["active_seconds"] < 0.35:
            return (
                False,
                f"Captured mostly silence ({metrics['active_seconds']:.1f}s speech). Speak a full phrase while recording.",
                self.get_status(),
            )

        emb = self.embed_audio(audio_16k)
        with self._lock:
            if reset:
                self._staging.clear()
            self._staging.append(emb)
            count = len(self._staging)
        return (
            True,
            f"Voice sample #{count} captured ({metrics['active_seconds']:.1f}s clear speech).",
            self.get_status(),
        )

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


def build_stt_bias(language_hint: str = "hinglish") -> tuple[str, str]:
    """Keep STT vocabulary compact (only custom names) so Whisper never echoes long app lists."""
    return "", "Vortex, Antigravity"


def _extract_app_action_target(command: str) -> str | None:
    m = re.match(
        r"^\s*(?:open|launch|start|run|close|quit|kill|focus|switch\s+to|maximize|maximise|minimize|minimise|restore)\s+(?:the\s+|an?\s+|app\s+)?(?P<target>.+?)\s*$",
        command or "",
        re.IGNORECASE,
    )
    if not m:
        return None
    target = re.sub(r"\b(?:please|now|for me|window|app|application)\b", "", m.group("target"), flags=re.IGNORECASE)
    return target.strip(" ,.!?\"'") or None


def _is_unresolved_app_command(command: str) -> bool:
    target = _extract_app_action_target(command)
    if not target:
        return False
    low = target.lower()
    if any(tok in low for tok in ("youtube", "google", "http", ".com", "drive", "\\", ":", "window", "screen")):
        return False
    try:
        from assistant_api.tools.desktop_app_control import resolve_known_app_name

        return resolve_known_app_name(target) is None
    except Exception:
        return False


def _dedupe_repeated_clauses(text: str) -> str:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text or "") if p.strip()]
    if len(parts) >= 2:
        norm0 = re.sub(r"[^a-z0-9 ]", "", parts[0].lower()).strip()
        if norm0 and all(re.sub(r"[^a-z0-9 ]", "", p.lower()).strip() == norm0 for p in parts[1:]):
            return parts[0]
    return text


def _normalize_spoken_command(command: str) -> str:
    """Fix common STT phonetic slips ('anti gravity' -> 'Antigravity', 'shrome'/'crow' -> 'Chrome', 'bowser' -> 'Browser') and echo loops."""
    if not command:
        return ""
    out = _dedupe_repeated_clauses(command)
    out = re.sub(
        r"^(open|launch|start|run|close|quit|exit|kill|focus|switch\s+to)\s*[,.:;]+\s+",
        r"\1 ",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(r"\banti[\s-]+gravity(?:\s+ide)?\b", "Antigravity", out, flags=re.IGNORECASE)
    out = re.sub(r"\b(?:shrome|crome|grome|chrom|chrone|krome|crow|crohm|chorme)\b", "Chrome", out, flags=re.IGNORECASE)
    out = re.sub(r"\bbrave\s+bowser\b", "Brave Browser", out, flags=re.IGNORECASE)
    out = re.sub(r"\bbowser\b", "Browser", out, flags=re.IGNORECASE)
    return " ".join(out.split())


class AlwaysOnSpeechService:
    """
    Combines fast Whisper transcription, dynamic installed-app biasing, adaptive
    high-accuracy rescue decoding, wake-phrase/direct-address filtering, active
    follow-up window, and owner speaker verification.
    """

    def __init__(self) -> None:
        self._model = None
        self._rescue_model = None
        self._model_lock = threading.Lock()
        self._followup_until: float = 0.0
        self.voice_id = VoiceIdentityService(data_dir=Path(settings.REPO_ROOT) / "data")

    def _build_whisper_model(self, model_name: str, *, force_cpu: bool = False, local_only: bool = False):
        from faster_whisper import WhisperModel

        device = "cpu" if force_cpu else settings.VORTEX_STT_DEVICE
        compute_type = "int8" if force_cpu else settings.VORTEX_STT_COMPUTE_TYPE
        kwargs: dict = {"device": device, "compute_type": compute_type}
        if device == "cpu":
            kwargs["cpu_threads"] = min(8, max(2, os.cpu_count() or 4))
        if local_only:
            kwargs["local_files_only"] = True
        try:
            return WhisperModel(model_name, **kwargs)
        except Exception as exc:
            if not force_cpu and device != "cpu" and is_cuda_runtime_error(exc):
                cpu_kwargs = {
                    "device": "cpu",
                    "compute_type": "int8",
                    "cpu_threads": min(8, max(2, os.cpu_count() or 4)),
                }
                if local_only:
                    cpu_kwargs["local_files_only"] = True
                return WhisperModel(model_name, **cpu_kwargs)
            raise

    def _get_wake_model(self, *, force_cpu: bool = False):
        if force_cpu or self._model is None:
            with self._model_lock:
                if force_cpu or self._model is None:
                    model_name = getattr(settings, "VORTEX_WAKE_STT_MODEL", "tiny")
                    self._model = self._build_whisper_model(model_name, force_cpu=force_cpu)
        return self._model

    def _get_rescue_model(self):
        wake_name = getattr(settings, "VORTEX_WAKE_STT_MODEL", "tiny")
        rescue_name = getattr(settings, "VORTEX_STT_MODEL", "small")
        if not rescue_name or rescue_name == wake_name:
            return None
        if self._rescue_model is None:
            with self._model_lock:
                if self._rescue_model is None:
                    try:
                        # Prefer already-cached model offline so live commands never hang downloading
                        self._rescue_model = self._build_whisper_model(rescue_name, force_cpu=True, local_only=True)
                    except Exception:
                        return None
        return self._rescue_model

    def _decode_segments(self, model, audio_16k: np.ndarray, transcribe_kwargs: dict) -> tuple[str, float, float]:
        segments, _info = model.transcribe(audio_16k, **transcribe_kwargs)
        segments_list = list(segments)
        kept_texts: list[str] = []
        logprobs: list[float] = []
        no_speech_probs: list[float] = []
        for seg in segments_list:
            nsp = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
            if nsp > 0.55:
                continue
            avg_lp = float(getattr(seg, "avg_logprob", -0.3) or -0.3)
            if avg_lp < -1.05:
                continue
            comp_ratio = float(getattr(seg, "compression_ratio", 1.0) or 1.0)
            if comp_ratio > 2.4:
                continue
            txt = seg.text.strip()
            if txt:
                kept_texts.append(txt)
                logprobs.append(avg_lp)
                no_speech_probs.append(nsp)
        text = " ".join(kept_texts).strip()
        mean_lp = float(sum(logprobs) / len(logprobs)) if logprobs else -2.0
        max_nsp = float(max(no_speech_probs)) if no_speech_probs else 1.0
        # Reject suspiciously low-confidence 1-2 word artifacts that often come from clicks/breaths
        if text and len(text.split()) <= 2 and (mean_lp < -0.68 or max_nsp > 0.45):
            return "", mean_lp, max_nsp
        return text, mean_lp, max_nsp

    def is_followup_active(self) -> bool:
        return time.time() < self._followup_until

    def extend_followup(self, seconds: float | None = None) -> float:
        dur = float(seconds or getattr(settings, "VORTEX_WAKE_FOLLOWUP_SECONDS", 24.0))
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
        listen_mode: str | None = None,
        camera_presence: str = "owner",
    ) -> dict:
        audio_16k, duration = decode_audio_to_16k_mono(audio_bytes)
        metrics = analyze_speech_energy(audio_16k)

        is_stationary_hum = metrics["active_rms"] < 0.006 and metrics["active_rms"] < metrics["noise_floor"] * 1.9
        if (
            duration < 0.32
            or metrics["peak"] < 0.0025
            or metrics["active_rms"] < 0.0012
            or metrics["active_seconds"] < 0.16
            or is_stationary_hum
        ):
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

        norm_audio = normalize_quiet_speech(audio_16k)
        is_hindi_explicit = "hi" in language_hint.lower() and language_hint.lower() not in {"hinglish", "mixed", "auto"}
        primary_lang = "hi" if is_hindi_explicit else "en"
        initial_prompt, rescue_hotwords = build_stt_bias(language_hint)
        transcribe_kwargs = {
            "task": "transcribe",
            "language": primary_lang,
            "beam_size": 2,
            "best_of": 2,
            "vad_filter": True,
            "vad_parameters": {"min_silence_duration_ms": 240, "speech_pad_ms": 220},
            "condition_on_previous_text": False,
            "repetition_penalty": 1.18,
            "no_repeat_ngram_size": 3,
        }
        if initial_prompt:
            transcribe_kwargs["initial_prompt"] = initial_prompt

        try:
            model = self._get_wake_model()
            transcript, mean_logprob, max_nsp = self._decode_segments(model, norm_audio, transcribe_kwargs)
        except Exception as exc:
            if is_cuda_runtime_error(exc):
                model = self._get_wake_model(force_cpu=True)
                transcript, mean_logprob, max_nsp = self._decode_segments(model, norm_audio, transcribe_kwargs)
            else:
                raise

        transcript = _normalize_spoken_command(transcript) if transcript else ""

        mode = (listen_mode or ("smart" if require_wake_word else "open")).strip().lower()
        if mode == "strict":
            in_window = self.is_followup_active()
            allow_direct = False
        elif mode == "open":
            in_window = True
            allow_direct = True
        else:
            in_window = self.is_followup_active()
            allow_direct = True

        parsed = (
            parse_directed_utterance(
                transcript,
                in_followup_window=in_window,
                allow_direct_commands=allow_direct,
            )
            if transcript
            else DirectedParseResult(False, "ignored", "", "low_speech_confidence", False)
        )

        # Two-stage adaptive rescue using cached small Whisper when fast pass was blank/hallucinated on strong speech,
        # had very low confidence, or returned an unrecognized app target (e.g. "open and dig it...")
        has_strong_active_speech = metrics["active_rms"] >= 0.0085 and metrics["active_seconds"] >= 0.42
        tiny_heard_real_attempt = bool(transcript) and (
            _is_unresolved_app_command(parsed.command) or len(transcript.split()) >= 2
        )
        needs_rescue = (
            ((not transcript or is_whisper_hallucination(transcript)) and has_strong_active_speech)
            or (transcript and mean_logprob < -0.78 and has_strong_active_speech)
            or (parsed.accepted and parsed.action == "command" and _is_unresolved_app_command(parsed.command))
        )
        if needs_rescue:
            rescue_model = self._get_rescue_model()
            if rescue_model is not None:
                rescue_lang = None if language_hint in {"hinglish", "mixed", "auto"} else primary_lang
                rescue_kwargs = {
                    **transcribe_kwargs,
                    "language": rescue_lang,
                    "beam_size": 1,
                    "best_of": 1,
                    "vad_filter": True,
                    "vad_parameters": {"min_silence_duration_ms": 220, "speech_pad_ms": 240},
                }
                if tiny_heard_real_attempt or (metrics["active_rms"] >= 0.012 and metrics["active_seconds"] >= 0.50):
                    rescue_kwargs["hotwords"] = rescue_hotwords
                try:
                    rescue_txt, rescue_lp, rescue_nsp = self._decode_segments(rescue_model, norm_audio, rescue_kwargs)
                    rescue_txt = _normalize_spoken_command(rescue_txt) if rescue_txt else ""
                    if rescue_txt and not is_whisper_hallucination(rescue_txt):
                        rescue_parsed = parse_directed_utterance(
                            rescue_txt,
                            in_followup_window=in_window,
                            allow_direct_commands=allow_direct,
                        )
                        rescue_resolved_better = (
                            parsed.accepted
                            and parsed.action == "command"
                            and _is_unresolved_app_command(parsed.command)
                            and rescue_parsed.accepted
                            and not _is_unresolved_app_command(rescue_parsed.command)
                        )
                        # Reject rescue single-word solo wake if tiny heard nothing and confidence isn't high
                        weak_wake_rescue = (
                            not transcript
                            and rescue_parsed.action == "wake_only"
                            and (rescue_lp < -0.58 or rescue_nsp > 0.35)
                        )
                        if not weak_wake_rescue and (
                            rescue_resolved_better
                            or (not parsed.accepted and rescue_parsed.accepted)
                            or rescue_lp > mean_logprob + 0.08
                        ):
                            transcript = rescue_txt
                            mean_logprob = rescue_lp
                            max_nsp = rescue_nsp
                            parsed = rescue_parsed
                except Exception:
                    pass

        if not transcript or is_whisper_hallucination(transcript):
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

        if parsed.accepted and parsed.command:
            parsed.command = _normalize_spoken_command(parsed.command)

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
        speaker_ok, speaker_score = self.voice_id.verify_speaker(
            norm_audio,
            duration,
            camera_presence=camera_presence,
        )
        if not speaker_ok:
            return {
                "accepted": False,
                "action": "ignored",
                "reason": "speaker_mismatch",
                "transcript": transcript,
                "command": "",
                "speaker_ok": False,
                "speaker_score": round(speaker_score, 3),
                "profile_source": self.voice_id.get_status().get("profile_source", "none"),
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
