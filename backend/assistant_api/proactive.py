from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import threading
import time
from typing import Optional

from django.conf import settings


@dataclass
class ReminderItem:
    id: int
    text: str
    trigger_at: float
    created_at: float
    due_label: str
    fired: bool = False
    pre_warned: bool = False
    source: str = "voice_or_chat"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ProactiveEvent:
    id: int
    kind: str  # reminder_prewarn | reminder_due | battery_low | unlock_briefing | ambient_checkin
    title: str
    message: str
    speech: str
    created_at: float

    def to_dict(self) -> dict:
        return asdict(self)


DURATION_RE = re.compile(
    r"\bin\s+(?:(?P<num>\d+(?:\.\d+)?|half(?:\s+an?)?|a|an|one|two|three|four|five|ten|fifteen|twenty|thirty|forty(?:\s*-?\s*five)?)\s+"
    r"(?P<unit>seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d))\b",
    re.IGNORECASE,
)

AT_TIME_RE = re.compile(
    r"\bat\s+(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>a\.?m\.?|p\.?m\.?|am|pm)?\b",
    re.IGNORECASE,
)

WORD_NUMBERS = {
    "a": 1.0,
    "an": 1.0,
    "one": 1.0,
    "two": 2.0,
    "three": 3.0,
    "four": 4.0,
    "five": 5.0,
    "ten": 10.0,
    "fifteen": 15.0,
    "twenty": 20.0,
    "thirty": 30.0,
    "forty": 40.0,
    "forty five": 45.0,
    "forty-five": 45.0,
    "half": 0.5,
    "half a": 0.5,
    "half an": 0.5,
}


def _extract_reminder_subject(cleaned: str, time_span: tuple[int, int]) -> str:
    prefix_stripped = re.sub(
        r"^(?:please\s+)?(?:remind\s+me|set\s+(?:a\s+)?reminder|remember\s+that|remember|note\s+that|make\s+a\s+note\s+that|alarm|schedule)\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" ,.-:")
    matched_text = cleaned[time_span[0] : time_span[1]].strip()
    if matched_text and prefix_stripped.lower().startswith(matched_text.lower()):
        prefix_stripped = prefix_stripped[len(matched_text) :].strip(" ,.-:")
    subject = re.sub(r"^(?:to|that)\s+", "", prefix_stripped, flags=re.IGNORECASE).strip()
    return subject or cleaned


def parse_reminder_request(raw_text: str, *, now_ts: float | None = None) -> tuple[str, float, str] | None:
    """
    Detect a timed reminder or time-tagged note (e.g., "remember I have an exam in 2 hours"
    or "remind me at 8:30 pm to revise notes"). Returns (clean_text, trigger_ts, due_label) or None.
    """
    cleaned = " ".join((raw_text or "").strip().split())
    lowered = cleaned.lower()
    if not cleaned:
        return None

    has_intent = any(
        lowered.startswith(prefix) or f" {prefix}" in lowered
        for prefix in ("remind me", "set reminder", "set a reminder", "remember", "note that", "alarm", "schedule")
    )
    now = time.time() if now_ts is None else float(now_ts)

    dur_match = DURATION_RE.search(cleaned)
    if dur_match and (has_intent or len(cleaned.split()) <= 12):
        num_raw = dur_match.group("num").lower().strip()
        val = WORD_NUMBERS.get(num_raw)
        if val is None:
            try:
                val = float(num_raw)
            except ValueError:
                val = None
        if val is not None and val > 0:
            unit = dur_match.group("unit").lower()
            if unit.startswith("s"):
                seconds = val
            elif unit.startswith("m"):
                seconds = val * 60.0
            elif unit.startswith("h"):
                seconds = val * 3600.0
            else:
                seconds = val * 86400.0

            subject = _extract_reminder_subject(cleaned, dur_match.span())
            trigger_at = now + seconds
            dt = datetime.fromtimestamp(trigger_at)
            due_label = dt.strftime("%I:%M %p").lstrip("0")
            return subject, trigger_at, due_label

    at_match = AT_TIME_RE.search(cleaned)
    if at_match and has_intent:
        hour = int(at_match.group("hour"))
        minute = int(at_match.group("minute") or 0)
        ampm = (at_match.group("ampm") or "").replace(".", "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            base_dt = datetime.fromtimestamp(now)
            target_dt = base_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target_dt.timestamp() <= now + 5:
                target_dt = target_dt + timedelta(days=1)
            subject = _extract_reminder_subject(cleaned, at_match.span())
            due_label = target_dt.strftime("%I:%M %p").lstrip("0")
            return subject, target_dt.timestamp(), due_label

    return None


class ProactiveEngine:
    """
    Persistent timed reminder scheduler + proactive ambient awareness daemon.
    Tracks upcoming reminders, battery warnings, unlock briefings, and gentle idle check-ins.
    """

    def __init__(self, *, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else Path(settings.REPO_ROOT) / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.reminders_file = self.data_dir / "reminders.json"

        self._lock = threading.Lock()
        self._reminders: list[ReminderItem] = self._load_reminders()
        self._events: list[ProactiveEvent] = []
        self._next_event_id: int = 1
        self._last_battery_warn_at: float = 0.0
        self._last_ambient_at: float = 0.0
        self._last_unlock_briefing_at: float = 0.0
        self._last_user_activity_at: float = time.time()
        self._running: bool = False
        self._thread: Optional[threading.Thread] = None

    def _load_reminders(self) -> list[ReminderItem]:
        if not self.reminders_file.is_file():
            return []
        try:
            raw = json.loads(self.reminders_file.read_text(encoding="utf-8"))
            items: list[ReminderItem] = []
            for row in raw if isinstance(raw, list) else []:
                items.append(
                    ReminderItem(
                        id=int(row["id"]),
                        text=str(row["text"]),
                        trigger_at=float(row["trigger_at"]),
                        created_at=float(row.get("created_at", time.time())),
                        due_label=str(row.get("due_label", "")),
                        fired=bool(row.get("fired", False)),
                        pre_warned=bool(row.get("pre_warned", False)),
                        source=str(row.get("source", "voice_or_chat")),
                    )
                )
            return items
        except Exception:
            return []

    def _save_reminders(self) -> None:
        self.reminders_file.write_text(
            json.dumps([asdict(r) for r in self._reminders], indent=2),
            encoding="utf-8",
        )

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._thread = threading.Thread(target=self._run_loop, name="vortex-proactive", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def note_user_activity(self) -> None:
        self._last_user_activity_at = time.time()

    def _emit_event(self, kind: str, title: str, message: str, speech: str, now_ts: float) -> ProactiveEvent:
        ev = ProactiveEvent(
            id=self._next_event_id,
            kind=kind,
            title=title,
            message=message,
            speech=speech,
            created_at=now_ts,
        )
        self._next_event_id += 1
        self._events.append(ev)
        if len(self._events) > 60:
            self._events = self._events[-60:]
        return ev

    def add_reminder(self, text: str, trigger_at: float, due_label: str, *, source: str = "voice_or_chat") -> ReminderItem:
        now = time.time()
        with self._lock:
            next_id = max((r.id for r in self._reminders), default=0) + 1
            item = ReminderItem(
                id=next_id,
                text=text.strip(),
                trigger_at=float(trigger_at),
                created_at=now,
                due_label=due_label,
                fired=False,
                pre_warned=False,
                source=source,
            )
            self._reminders.append(item)
            self._save_reminders()
            return item

    def list_reminders(self, *, include_fired: bool = False) -> list[ReminderItem]:
        with self._lock:
            items = [r for r in self._reminders if include_fired or not r.fired]
        items.sort(key=lambda r: r.trigger_at)
        return items

    def delete_reminder(self, reminder_id: int | str) -> bool:
        try:
            target = int(reminder_id)
        except (TypeError, ValueError):
            return False
        with self._lock:
            before = len(self._reminders)
            self._reminders = [r for r in self._reminders if r.id != target]
            changed = len(self._reminders) != before
            if changed:
                self._save_reminders()
            return changed

    def get_events_since(self, since_id: int = 0) -> list[dict]:
        self.start()
        with self._lock:
            return [asdict(ev) for ev in self._events if ev.id > int(since_id)]

    def trigger_unlock_briefing(self, *, away_seconds: float, owner_name: str) -> Optional[ProactiveEvent]:
        now = time.time()
        if away_seconds < 120.0 or (now - self._last_unlock_briefing_at) < 300.0:
            return None
        pending = self.list_reminders(include_fired=False)
        upcoming = [r for r in pending if 0 < (r.trigger_at - now) <= 6 * 3600]
        self._last_unlock_briefing_at = now
        if not upcoming:
            return None
        first = upcoming[0]
        mins = max(1, int(round((first.trigger_at - now) / 60.0)))
        msg = f"Welcome back, {owner_name}. Upcoming reminder in {mins} min: {first.text} (at {first.due_label})."
        with self._lock:
            return self._emit_event("unlock_briefing", "Welcome Briefing", msg, msg, now)

    def tick(self, *, now_ts: float | None = None, battery_percent: float | None = None, ac_plugged: bool | None = None) -> list[ProactiveEvent]:
        now = time.time() if now_ts is None else float(now_ts)
        emitted: list[ProactiveEvent] = []
        changed = False

        with self._lock:
            for item in self._reminders:
                if item.fired:
                    continue
                total_wait = item.trigger_at - item.created_at
                remaining = item.trigger_at - now

                if remaining <= 0:
                    item.fired = True
                    changed = True
                    emitted.append(
                        self._emit_event(
                            "reminder_due",
                            "Reminder Due",
                            f"Heads up: '{item.text}' (scheduled for {item.due_label}).",
                            f"Heads up. Reminder due now: {item.text}.",
                            now,
                        )
                    )
                elif total_wait >= 35 * 60 and not item.pre_warned and 0 < remaining <= 15 * 60:
                    item.pre_warned = True
                    changed = True
                    mins = max(1, int(round(remaining / 60.0)))
                    emitted.append(
                        self._emit_event(
                            "reminder_prewarn",
                            f"Upcoming in {mins}m",
                            f"Coming up in {mins} minutes: '{item.text}' ({item.due_label}).",
                            f"Quick heads up. In {mins} minutes: {item.text}.",
                            now,
                        )
                    )

            if changed:
                self._save_reminders()

            if (
                battery_percent is not None
                and ac_plugged is False
                and battery_percent <= 15
                and (now - self._last_battery_warn_at) >= 1200.0
            ):
                self._last_battery_warn_at = now
                pct = int(round(battery_percent))
                emitted.append(
                    self._emit_event(
                        "battery_low",
                        f"Battery Low ({pct}%)",
                        f"Laptop battery is at {pct}% on battery power. Plug in your charger soon.",
                        f"Battery alert. Laptop battery is down to {pct} percent.",
                        now,
                    )
                )

            # Warm ambient late-night / long-session check-in (quiet, >= 45 min apart)
            idle_sec = now - self._last_user_activity_at
            if idle_sec >= 2400.0 and (now - self._last_ambient_at) >= 2700.0:
                hour = datetime.fromtimestamp(now).hour
                if hour >= 23 or hour < 5:
                    self._last_ambient_at = now
                    from vortex.core.personality import PersonalityProfile

                    prompt = PersonalityProfile(settings.VORTEX_OWNER_NAME).idle_prompt()
                    emitted.append(
                        self._emit_event("ambient_checkin", "VORTEX Check-In", prompt, prompt, now)
                    )

        return emitted

    def _run_loop(self) -> None:
        from .tools.system_health import SystemHealthTool

        last_health_check = 0.0
        batt_pct = None
        ac_plugged = None
        health_tool = SystemHealthTool()

        while self._running:
            now = time.time()
            if (now - last_health_check) >= 30.0:
                last_health_check = now
                try:
                    res = health_tool.run("battery")
                    if res.success and res.data:
                        batt_pct = res.data[0].get("battery_percent")
                        ac_plugged = res.data[0].get("ac_plugged_in")
                except Exception:
                    pass
            try:
                self.tick(now_ts=now, battery_percent=batt_pct, ac_plugged=ac_plugged)
            except Exception:
                pass
            time.sleep(3.0)


_proactive_instance: Optional[ProactiveEngine] = None
_proactive_lock = threading.Lock()


def get_proactive_engine() -> ProactiveEngine:
    global _proactive_instance
    if _proactive_instance is None:
        with _proactive_lock:
            if _proactive_instance is None:
                _proactive_instance = ProactiveEngine()
    return _proactive_instance
