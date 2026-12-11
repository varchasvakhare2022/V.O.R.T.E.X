from __future__ import annotations

from dataclasses import dataclass, field, asdict
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Callable, Optional
import uuid

from django.conf import settings

from .tools.base import ToolResult
from .tools.desktop_app_control import APP_CATALOG, bring_window_to_front, enumerate_app_windows, find_matching_window
from .tools.screen_observer import ScreenObserverTool, analyze_image_with_ollama_vision, run_windows_ocr
from .workspace_features import UNSAFE_SKILL_PATTERNS, get_skill_library, redact_secrets


@dataclass
class LearnedProcedure:
    id: str
    app: str
    trigger: str
    description: str
    steps: list[dict] = field(default_factory=list)
    source: str = "self_discovered"  # self_discovered | user_taught_text | user_taught_click
    success_count: int = 1
    failure_count: int = 0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)


def _normalize_app_key(exe_name: str, window_title: str) -> str:
    combined = f"{exe_name} {window_title}".lower()
    for app_key, cfg in APP_CATALOG.items():
        for proc in cfg.get("process_names", []):
            if proc.lower() == (exe_name or "").lower():
                return app_key
        for ft in cfg.get("focus_titles", []):
            if ft.lower() in combined:
                return app_key
    stem = Path(exe_name).stem.lower() if exe_name else ""
    return re.sub(r"[^a-z0-9]+", "_", stem).strip("_") or "active_window"


def get_active_window_context(*, prefer_non_vortex: bool = True) -> dict:
    """
    Fast (<2ms) foreground & top non-VORTEX window inspector.
    When VORTEX Desktop itself holds focus (e.g. typing in chat), resolves the visible window right behind it.
    """
    try:
        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow() or 0)
        title = ""
        exe = ""
        rect = [0, 0, 1920, 1080]
        if hwnd:
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            r = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                rect = [int(r.left), int(r.top), int(r.right), int(r.bottom)]

        if prefer_non_vortex and (not hwnd or "vortex" in title.lower()):
            wins = enumerate_app_windows()
            for win in wins:
                wtitle = str(win.get("title") or "")
                if win.get("is_minimized"):
                    continue
                if "vortex" in wtitle.lower() or wtitle in {"Program Manager", "Windows Input Experience"}:
                    continue
                hwnd = int(win["hwnd"])
                title = wtitle
                exe = str(win.get("exe") or "")
                wr = wintypes.RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(wr)):
                    rect = [int(wr.left), int(wr.top), int(wr.right), int(wr.bottom)]
                break

        if hwnd and not exe:
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                try:
                    import psutil

                    exe = psutil.Process(pid.value).name()
                except Exception:
                    exe = ""

        app = _normalize_app_key(exe, title)
        return {
            "hwnd": hwnd,
            "title": title,
            "exe": exe,
            "app": app,
            "rect": rect,
        }
    except Exception:
        return {"hwnd": 0, "title": "", "exe": "", "app": "active_window", "rect": [0, 0, 1920, 1080]}


def _scan_uia_boxes(target_hwnd: int = 0, limit: int = 40) -> list[dict]:
    """Read visible non-chrome UIA controls with exact physical bounding boxes and window-relative ratios."""
    ps_script = rf"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$code = @'
using System;
using System.Runtime.InteropServices;
public class WinScan {{
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}}
'@
Add-Type -TypeDefinition $code -ErrorAction SilentlyContinue
[WinScan]::SetProcessDPIAware() | Out-Null
$target = [IntPtr]::new({int(target_hwnd or 0)})
if ($target -eq [IntPtr]::Zero) {{ $target = [WinScan]::GetForegroundWindow() }}
if ($target -eq [IntPtr]::Zero) {{ '[]'; exit 0 }}
try {{
  $root = [System.Windows.Automation.AutomationElement]::FromHandle($target)
  $wr = $root.Current.BoundingRectangle
  $wL = if ([double]::IsInfinity($wr.Left)) {{ 0.0 }} else {{ $wr.Left }}
  $wT = if ([double]::IsInfinity($wr.Top)) {{ 0.0 }} else {{ $wr.Top }}
  $wW = [Math]::Max(1.0, if ([double]::IsInfinity($wr.Width)) {{ 1920.0 }} else {{ $wr.Width }})
  $wH = [Math]::Max(1.0, if ([double]::IsInfinity($wr.Height)) {{ 1080.0 }} else {{ $wr.Height }})
  $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  $out = New-Object System.Collections.Generic.List[object]
  $seen = @{{}}
  $cap = [Math]::Min($all.Count, 520)
  for ($i = 0; $i -lt $cap; $i++) {{
    $el = $all.Item($i)
    $name = ($el.Current.Name | Out-String).Trim()
    if ([string]::IsNullOrWhiteSpace($name) -or $name.Length -lt 2 -or $name.Length -gt 70) {{ continue }}
    $nlow = $name.ToLower()
    if ($nlow -match 'title\s*bar|appwindow|chrome legacy window|^close$|^minimize$|^minimise$|^maximize$|^maximise$|^restore$|^system$') {{ continue }}
    $r = $el.Current.BoundingRectangle
    if ($r.Width -lt 8 -or $r.Height -lt 8 -or [double]::IsInfinity($r.Left) -or [double]::IsInfinity($r.Top)) {{ continue }}
    $cx = [int]($r.Left + $r.Width / 2)
    $cy = [int]($r.Top + $r.Height / 2)
    if ($cx -lt 0 -or $cy -lt 0 -or $cy -le ($wT + 36)) {{ continue }}
    $ctype = $el.Current.ControlType.ProgrammaticName -replace '^ControlType\.', ''
    $key = "$nlow|$ctype|$([int]($cx/16))|$([int]($cy/16))"
    if (-not $seen.ContainsKey($key)) {{
      $seen[$key] = $true
      $out.Add(@{{
        name = $name
        type = $ctype
        x = $cx
        y = $cy
        w = [int]$r.Width
        h = [int]$r.Height
        rel_x = [Math]::Round(($cx - $wL) / $wW, 4)
        rel_y = [Math]::Round(($cy - $wT) / $wH, 4)
      }})
      if ($out.Count -ge {int(limit)}) {{ break }}
    }}
  }}
  $out | ConvertTo-Json -Compress
}} catch {{
  '[]'
}}
"""
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if isinstance(data, dict):
            return [data]
        return data if isinstance(data, list) else []
    except Exception:
        return []


def describe_element_at_point(x: int, y: int, target_hwnd: int = 0) -> dict:
    """Inspect the interactive UI control & OCR label directly underneath screen coordinates (x, y)."""
    win = get_active_window_context(prefer_non_vortex=True)
    hwnd = int(target_hwnd or win.get("hwnd") or 0)
    l, t, r, b = win.get("rect") or [0, 0, 1920, 1080]
    ww = max(1, r - l)
    wh = max(1, b - t)
    rel_x = round((int(x) - l) / ww, 4)
    rel_y = round((int(y) - t) / wh, 4)

    ps_script = rf"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
$code = @'
using System;
using System.Runtime.InteropServices;
public class WinPt {{
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}}
'@
Add-Type -TypeDefinition $code -ErrorAction SilentlyContinue
[WinPt]::SetProcessDPIAware() | Out-Null
try {{
  $pt = New-Object System.Windows.Point({int(x)}, {int(y)})
  $el = [System.Windows.Automation.AutomationElement]::FromPoint($pt)
  if ($el) {{
    $name = ($el.Current.Name | Out-String).Trim()
    $ctype = $el.Current.ControlType.ProgrammaticName -replace '^ControlType\.', ''
    $bb = $el.Current.BoundingRectangle
    @{{
      name = $name
      type = $ctype
      x = [int]{int(x)}
      y = [int]{int(y)}
      w = if ([double]::IsInfinity($bb.Width)) {{ 48 }} else {{ [int][Math]::Max(16, $bb.Width) }}
      h = if ([double]::IsInfinity($bb.Height)) {{ 28 }} else {{ [int][Math]::Max(16, $bb.Height) }}
    }} | ConvertTo-Json -Compress
  }}
}} catch {{ '' }}
"""
    el_info = {"name": "", "type": "Control", "x": int(x), "y": int(y), "w": 48, "h": 28}
    try:
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps_script], capture_output=True, text=True, timeout=4, check=False)
        raw = (proc.stdout or "").strip()
        if raw:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                el_info.update(parsed)
    except Exception:
        pass

    return {
        "hwnd": hwnd,
        "app": win.get("app") or "active_window",
        "window_title": win.get("title") or "",
        "control_name": str(el_info.get("name") or "").strip(),
        "control_type": str(el_info.get("type") or "Control"),
        "x": int(x),
        "y": int(y),
        "w": int(el_info.get("w") or 48),
        "h": int(el_info.get("h") or 28),
        "rel_x": rel_x,
        "rel_y": rel_y,
    }


_SCREEN_CACHE_LOCK = threading.Lock()
_SCREEN_CACHE: dict | None = None
_SCREEN_CACHE_AT: float = 0.0


def invalidate_screen_cache() -> None:
    global _SCREEN_CACHE, _SCREEN_CACHE_AT
    with _SCREEN_CACHE_LOCK:
        _SCREEN_CACHE = None
        _SCREEN_CACHE_AT = 0.0


def scan_actionable_screen(
    *,
    target_hwnd: int = 0,
    include_ocr: bool = True,
    include_vision: bool = False,
    query: str = "",
    max_age_sec: float = 2.5,
) -> dict:
    """Capture a structured snapshot of the active screen: window metadata, UIA controls, OCR boxes, and optional Vision."""
    global _SCREEN_CACHE, _SCREEN_CACHE_AT
    now = time.time()
    with _SCREEN_CACHE_LOCK:
        if _SCREEN_CACHE is not None and not include_vision and (now - _SCREEN_CACHE_AT) < max_age_sec and not target_hwnd:
            return dict(_SCREEN_CACHE)

    win = get_active_window_context(prefer_non_vortex=True)
    hwnd = int(target_hwnd or win.get("hwnd") or 0)
    controls = _scan_uia_boxes(hwnd, limit=36) if hwnd else []

    ocr_text = ""
    ocr_words: list[dict] = []
    screenshot_path = ""
    vision_notes = ""

    if include_ocr or include_vision:
        try:
            screenshot_path = ScreenObserverTool()._capture_screenshot()
        except Exception:
            screenshot_path = ""
        if screenshot_path and include_ocr:
            try:
                ocr = run_windows_ocr(screenshot_path, include_words=True)
                ocr_text = (ocr.get("ocr_text") or "")[:2400]
                ocr_words = list(ocr.get("words") or [])[:120]
            except Exception:
                pass
        if screenshot_path and include_vision:
            try:
                vision_notes = analyze_image_with_ollama_vision(screenshot_path, query or "Identify clickable UI controls and screen state.")
            except Exception:
                vision_notes = ""

    snap = {
        "window": win,
        "controls": controls,
        "ocr_text": ocr_text,
        "ocr_words": ocr_words,
        "vision_notes": vision_notes,
        "screenshot_path": screenshot_path,
        "captured_at": now,
    }
    if not include_vision and not target_hwnd:
        with _SCREEN_CACHE_LOCK:
            _SCREEN_CACHE = dict(snap)
            _SCREEN_CACHE_AT = now
    return snap


def _group_ocr_lines(ocr_words: list[dict], *, win_rect: list[int] | None = None) -> list[dict]:
    """Merge same-row adjacent OCR tokens into readable UI phrases with bounding boxes."""
    wL, wT, wR, wB = win_rect or [0, 0, 1920, 1080]
    filtered = [
        w
        for w in (ocr_words or [])
        if str(w.get("text") or "").strip()
        and int(w.get("y", 0)) > (wT + 38)
        and int(w.get("x", 0)) >= wL - 4
        and int(w.get("x", 0)) <= wR
    ]
    if not filtered:
        return []
    filtered.sort(key=lambda w: (int(w.get("y", 0)), int(w.get("x", 0))))

    lines: list[list[dict]] = []
    for w in filtered:
        wy = int(w["y"]) + int(w.get("h") or 18) // 2
        wx = int(w["x"])
        wh = max(14, int(w.get("h") or 18))
        placed = False
        for line in reversed(lines[-12:]):
            last = line[-1]
            ly = int(last["y"]) + int(last.get("h") or 18) // 2
            lx2 = int(last["x"]) + int(last.get("w") or 20)
            if abs(wy - ly) <= max(11, int(wh * 0.7)) and (wx - lx2) <= max(46, wh * 2.5) and wx >= int(last["x"]) - 8:
                line.append(w)
                placed = True
                break
        if not placed:
            lines.append([w])

    grouped: list[dict] = []
    for line in lines:
        line.sort(key=lambda t: int(t["x"]))
        text = " ".join(str(t.get("text") or "").strip() for t in line if str(t.get("text") or "").strip())
        if len(text) < 2:
            continue
        left = min(int(t["x"]) for t in line)
        top = min(int(t["y"]) for t in line)
        right = max(int(t["x"]) + int(t.get("w") or 24) for t in line)
        bottom = max(int(t["y"]) + int(t.get("h") or 18) for t in line)
        grouped.append(
            {
                "text": text,
                "left": left,
                "top": top,
                "x": (left + right) // 2,
                "y": (top + bottom) // 2,
                "w": max(24, right - left),
                "h": max(18, bottom - top),
            }
        )
    grouped.sort(key=lambda item: (item["top"], item["left"]))
    return grouped


_ORDINAL_MAP = {
    "first": 0,
    "1st": 0,
    "top": 0,
    "second": 1,
    "2nd": 1,
    "third": 2,
    "3rd": 2,
    "fourth": 3,
    "4th": 3,
    "fifth": 4,
    "5th": 4,
    "last": -1,
    "bottom": -1,
}


def _collect_list_row_candidates(snap: dict, *, pane: str = "any") -> list[dict]:
    """Identify visual list items (UIA ListItems or clustered OCR rows) ordered top-to-bottom."""
    win = snap.get("window") or {}
    wL, wT, wR, wB = win.get("rect") or [0, 0, 1920, 1080]
    wW = max(1, wR - wL)
    controls = snap.get("controls") or []

    # 1. Prefer genuine UIA list/tree/tab items inside the scrollable content region
    uia_rows = [
        {
            "label": str(c.get("name") or "").strip(),
            "x": int(c["x"]),
            "y": int(c["y"]),
            "w": max(40, int(c.get("w") or 180)),
            "h": max(24, int(c.get("h") or 36)),
            "rel_x": float(c.get("rel_x") or ((int(c["x"]) - wL) / wW)),
            "rel_y": float(c.get("rel_y") or 0.3),
            "source": "uia_list",
        }
        for c in controls
        if str(c.get("type") or "") in {"ListItem", "TreeItem", "DataItem"}
        and str(c.get("name") or "").strip()
        and int(c.get("y", 0)) > (wT + 145)
        and (pane != "left_list" or int(c.get("x", 0)) <= wL + int(wW * 0.45))
    ]
    if len(uia_rows) >= 2:
        uia_rows.sort(key=lambda r: (r["y"], r["x"]))
        return uia_rows

    # 2. Cluster grouped OCR lines cleanly into card rows (e.g. WhatsApp/Slack/Discord sidebar chats)
    lines = _group_ocr_lines(snap.get("ocr_words") or [], win_rect=[wL, wT, wR, wB])
    min_y = wT + (225 if pane == "left_list" else 135)
    max_x = wL + int(wW * (0.42 if pane == "left_list" else 0.96))
    noise_re = re.compile(
        r"^(?:\d{1,2}:\d{2}|yesterday|today|all|unread(?:\s+\d+)?|favourites|favorites|chats|search.*|\+?\d[\d\s-]{2,6}|✓+|w)$",
        re.IGNORECASE,
    )
    eligible = [
        ln
        for ln in lines
        if ln["y"] >= min_y
        and ln["x"] <= max_x
        and not noise_re.match(ln["text"].strip())
        and len(ln["text"].strip()) >= 2
    ]
    if not eligible:
        return []

    clusters: list[list[dict]] = []
    for ln in eligible:
        if clusters and abs(ln["top"] - clusters[-1][0]["top"]) <= 56:
            clusters[-1].append(ln)
        else:
            clusters.append([ln])

    rows: list[dict] = []
    for cl in clusters:
        cl.sort(key=lambda r: (r["top"], r["left"]))
        primary = cl[0]
        rows.append(
            {
                "label": primary["text"][:48],
                "x": primary["x"],
                "y": primary["y"],
                "w": primary["w"],
                "h": primary["h"],
                "rel_x": round((primary["x"] - wL) / wW, 4),
                "rel_y": round((primary["y"] - wT) / max(1, wB - wT), 4),
                "source": "ocr_row",
            }
        )
    return rows


class AdaptiveSkillStore:
    """Self-growing persistent playbook memory stored locally per app & intent (plus synced to SKILL.md)."""

    def __init__(self, *, data_dir: Path | None = None) -> None:
        base = Path(data_dir) if data_dir else Path(settings.REPO_ROOT) / "data"
        base.mkdir(parents=True, exist_ok=True)
        self.store_file = base / "learned_procedures.json"
        self._lock = threading.RLock()
        self._items: list[LearnedProcedure] = self._load()

    def _load(self) -> list[LearnedProcedure]:
        if not self.store_file.is_file():
            return []
        try:
            raw = json.loads(self.store_file.read_text(encoding="utf-8"))
            out: list[LearnedProcedure] = []
            for row in raw if isinstance(raw, list) else []:
                out.append(
                    LearnedProcedure(
                        id=str(row.get("id") or f"proc-{uuid.uuid4().hex[:6]}"),
                        app=str(row.get("app") or "active_window"),
                        trigger=str(row.get("trigger") or ""),
                        description=str(row.get("description") or ""),
                        steps=list(row.get("steps") or []),
                        source=str(row.get("source") or "self_discovered"),
                        success_count=int(row.get("success_count") or 1),
                        failure_count=int(row.get("failure_count") or 0),
                        created_at=float(row.get("created_at") or time.time()),
                        updated_at=float(row.get("updated_at") or time.time()),
                    )
                )
            return out
        except Exception:
            return []

    def _save(self) -> None:
        self.store_file.write_text(json.dumps([p.to_dict() for p in self._items[-80:]], indent=2), encoding="utf-8")

    def list_procedures(self) -> list[dict]:
        with self._lock:
            ordered = sorted(self._items, key=lambda p: (p.success_count - p.failure_count, p.updated_at), reverse=True)
            return [p.to_dict() for p in ordered]

    def save_procedure(
        self,
        *,
        app: str,
        trigger: str,
        description: str,
        steps: list[dict],
        source: str = "user_taught_click",
    ) -> LearnedProcedure:
        clean_trigger = redact_secrets(" ".join((trigger or "").strip().split()))[:120]
        clean_desc = redact_secrets(" ".join((description or "").strip().split()))[:200]
        joined = json.dumps(steps).lower() + " " + clean_trigger.lower()
        for pat in UNSAFE_SKILL_PATTERNS:
            if pat in joined:
                raise ValueError(f"Blocked unsafe procedure content: {pat}")

        norm_app = (app or "active_window").strip().lower() or "active_window"
        now = time.time()

        with self._lock:
            # Update existing matching procedure for the same app & trigger
            for existing in self._items:
                if existing.app == norm_app and existing.trigger.lower() == clean_trigger.lower():
                    existing.description = clean_desc or existing.description
                    existing.steps = list(steps)
                    existing.source = source
                    existing.success_count += 1
                    existing.updated_at = now
                    self._save()
                    self._sync_to_skill_md(existing)
                    return existing

            proc = LearnedProcedure(
                id=f"proc-{uuid.uuid4().hex[:6]}",
                app=norm_app,
                trigger=clean_trigger,
                description=clean_desc or clean_trigger,
                steps=list(steps),
                source=source,
                success_count=1,
                failure_count=0,
                created_at=now,
                updated_at=now,
            )
            self._items.append(proc)
            self._save()
            self._sync_to_skill_md(proc)
            return proc

    @staticmethod
    def _sync_to_skill_md(proc: LearnedProcedure) -> None:
        try:
            lines = [f"App: {proc.app}", f"Trigger: {proc.trigger}", f"Description: {proc.description}", "Steps:"]
            for idx, st in enumerate(proc.steps, start=1):
                lines.append(f"{idx}. {json.dumps(st)}")
            get_skill_library().save_skill(
                name=f"{proc.app} {proc.trigger}"[:60],
                description=proc.description[:120],
                steps="\n".join(lines),
            )
        except Exception:
            pass

    def find_best_match(self, query: str, app_hint: str = "") -> Optional[LearnedProcedure]:
        q_low = " ".join((query or "").lower().split())
        q_tokens = {tok for tok in re.findall(r"[a-z0-9_]+", q_low) if len(tok) >= 3 and tok not in {"please", "can", "you", "the", "this", "that"}}
        if not q_tokens:
            return None

        best_score = 0.0
        best_proc: Optional[LearnedProcedure] = None
        with self._lock:
            for proc in self._items:
                if proc.failure_count > proc.success_count + 2:
                    continue
                if app_hint and proc.app not in {"active_window", app_hint.lower()} and proc.app not in q_low:
                    continue
                t_low = proc.trigger.lower()
                t_tokens = {tok for tok in re.findall(r"[a-z0-9_]+", t_low) if len(tok) >= 3}
                if not t_tokens:
                    continue
                overlap = len(q_tokens & t_tokens)
                score = overlap / max(1, min(len(q_tokens), len(t_tokens)))
                if t_low in q_low:
                    score += 0.6
                if app_hint and proc.app == app_hint.lower():
                    score += 0.35
                elif proc.app in q_low:
                    score += 0.35
                if score >= 0.85 and score > best_score:
                    best_score = score
                    best_proc = proc
        return best_proc

    def record_outcome(self, proc_id: str, *, succeeded: bool) -> None:
        with self._lock:
            for proc in self._items:
                if proc.id == proc_id:
                    if succeeded:
                        proc.success_count += 1
                    else:
                        proc.failure_count += 1
                    proc.updated_at = time.time()
                    self._save()
                    break

    def delete_procedure(self, proc_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [p for p in self._items if p.id != proc_id]
            changed = len(self._items) != before
            if changed:
                self._save()
            return changed


class AdaptiveScreenAgent:
    """
    Self-planning & interactive self-learning UI agent.
    1) Checks learned procedures for the active app first.
    2) Scans live UIA controls + OCR + optional Vision to plan steps autonomously & auto-learn successes.
    3) When uncertain, highlights candidates with screen rings & asks the user to click or explain how to do it.
    """

    def __init__(self, store: AdaptiveSkillStore | None = None) -> None:
        self.store = store or get_learned_skill_store()

    def build_teach_prompt(
        self,
        *,
        goal: str,
        tool_name: str = "desktop_input_control",
        snap: dict | None = None,
    ) -> dict:
        snapshot = snap or scan_actionable_screen(include_ocr=True, include_vision=False)
        win = snapshot.get("window") or {}
        app = win.get("app") or "active_window"
        win_title = win.get("title") or app
        controls = snapshot.get("controls") or []
        ocr_words = snapshot.get("ocr_words") or []

        candidates: list[dict] = []
        annotations: list[dict] = []

        # Prioritize meaningful named interactive UI controls (Button/Edit/ListItem/MenuItem)
        for ctrl in controls:
            cname = str(ctrl.get("name") or "").strip()
            if not cname:
                continue
            candidates.append(
                {
                    "index": len(candidates) + 1,
                    "label": cname,
                    "type": ctrl.get("type") or "Control",
                    "x": int(ctrl["x"]),
                    "y": int(ctrl["y"]),
                    "w": max(24, int(ctrl.get("w") or 48)),
                    "h": max(20, int(ctrl.get("h") or 24)),
                    "rel_x": float(ctrl.get("rel_x") or 0.5),
                    "rel_y": float(ctrl.get("rel_y") or 0.5),
                }
            )
            if len(candidates) >= 4:
                break

        # Top up with grouped OCR phrases (falling back to single OCR tokens) if fewer UIA controls exposed
        if len(candidates) < 4:
            seen_labels = {c["label"].lower() for c in candidates}
            grouped_lines = _group_ocr_lines(ocr_words, win_rect=win.get("rect"))
            fallback_items = grouped_lines or ocr_words
            for w in fallback_items:
                txt = str(w.get("text") or "").strip()
                if len(txt) < 3 or txt.lower() in seen_labels or int(w.get("y", 0)) <= 40:
                    continue
                seen_labels.add(txt.lower())
                wx = int(w.get("left") if "left" in w else w["x"])
                wy = int(w.get("top") if "top" in w else w["y"])
                ww, wh = max(24, int(w.get("w") or 40)), max(18, int(w.get("h") or 20))
                cx = int(w["x"]) if "left" in w else (wx + ww // 2)
                cy = int(w["y"]) if "top" in w else (wy + wh // 2)
                candidates.append(
                    {
                        "index": len(candidates) + 1,
                        "label": txt[:42],
                        "type": "OCRLine" if "left" in w else "OCRText",
                        "x": cx,
                        "y": cy,
                        "w": ww,
                        "h": wh,
                        "rel_x": 0.5,
                        "rel_y": 0.5,
                    }
                )
                if len(candidates) >= 4:
                    break

        for cand in candidates:
            annotations.append(
                {
                    "id": f"teach-{cand['index']}",
                    "kind": "ring",
                    "x": max(0, cand["x"] - cand["w"] // 2),
                    "y": max(0, cand["y"] - cand["h"] // 2),
                    "w": cand["w"],
                    "h": cand["h"],
                    "label": f"#{cand['index']} {cand['label'][:24]}",
                    "step": cand["index"],
                    "tone": "amber" if cand["index"] == 1 else "sky",
                }
            )

        return {
            "goal": goal,
            "app": app,
            "window_title": win_title,
            "hwnd": int(win.get("hwnd") or 0),
            "tool_name": tool_name,
            "candidates": candidates,
            "annotations": annotations,
            "created_at": time.time(),
        }

    def execute_steps(
        self,
        steps: list[dict],
        *,
        app_hint: str = "",
        confirmed: bool = False,
    ) -> tuple[bool, str, list[str]]:
        """Execute grounded UI steps safely via Win32 helpers without touching caption chrome."""
        from .tools.desktop_input_control import (
            DesktopInputControlTool,
            _ensure_dpi_aware,
            send_hotkey,
            send_unicode_text,
        )

        _ensure_dpi_aware()
        input_tool = DesktopInputControlTool()
        trace: list[str] = []

        target_app = app_hint
        if target_app and target_app in APP_CATALOG:
            cfg = APP_CATALOG[target_app]
            win = find_matching_window(
                aliases=cfg.get("aliases", []),
                focus_titles=cfg.get("focus_titles", []),
                process_names=cfg.get("process_names", []),
                target_name=target_app,
            )
            if win:
                bring_window_to_front(win["hwnd"], maximize=bool(win.get("is_minimized")))
                time.sleep(0.18)

        win_ctx = get_active_window_context(prefer_non_vortex=True)
        wL, wT, wR, wB = win_ctx.get("rect") or [0, 0, 1920, 1080]
        wW = max(1, wR - wL)
        wH = max(1, wB - wT)

        for step in steps:
            stype = str(step.get("type") or "").lower()
            if stype == "focus_app":
                app_name = str(step.get("app") or target_app).lower()
                if app_name in APP_CATALOG:
                    cfg = APP_CATALOG[app_name]
                    w = find_matching_window(
                        aliases=cfg.get("aliases", []),
                        focus_titles=cfg.get("focus_titles", []),
                        process_names=cfg.get("process_names", []),
                        target_name=app_name,
                    )
                    if w:
                        bring_window_to_front(w["hwnd"], maximize=bool(w.get("is_minimized")))
                        time.sleep(0.20)
                        trace.append(f"focused {app_name}")
            elif stype in {"click_control", "click_point"}:
                name = str(step.get("name") or step.get("label") or "").strip()
                hit = input_tool._find_uia_element_center(name) if name else None
                if hit is None and step.get("fallback_ocr"):
                    hit = input_tool._find_ocr_target_center(str(step["fallback_ocr"]))
                if hit is not None:
                    cx, cy, el_lbl = hit
                elif "rel_x" in step and "rel_y" in step:
                    cx = int(wL + float(step["rel_x"]) * wW)
                    cy = int(wT + float(step["rel_y"]) * wH)
                    el_lbl = name or "learned point"
                    if cy <= wT + 38:
                        return False, "Skipped clicking top window title bar for safety.", trace
                elif "x" in step and "y" in step:
                    cx, cy = int(step["x"]), int(step["y"])
                    el_lbl = name or f"({cx},{cy})"
                    if cy <= wT + 38:
                        return False, "Skipped clicking top window title bar for safety.", trace
                else:
                    return False, f"Could not locate UI target '{name}' on screen.", trace
                ctypes.windll.user32.SetCursorPos(cx, cy)
                time.sleep(0.04)
                input_tool._mouse_click_here("left")
                time.sleep(0.15)
                trace.append(f"clicked '{el_lbl}' at ({cx}, {cy})")
            elif stype == "click_ordinal_row":
                snap_now = scan_actionable_screen(include_ocr=True, include_vision=False, max_age_sec=1.5)
                rows = _collect_list_row_candidates(snap_now, pane=str(step.get("pane") or "any"))
                ord_idx = int(step.get("ordinal") or 0)
                if not rows or abs(ord_idx) >= len(rows) and ord_idx != -1:
                    return False, f"Could not find row #{ord_idx + 1 if ord_idx >= 0 else 'last'} on screen.", trace
                chosen = rows[-1] if ord_idx == -1 else rows[ord_idx]
                cx, cy = int(chosen["x"]), int(chosen["y"])
                if cy <= wT + 38:
                    return False, "Skipped clicking top window title bar for safety.", trace
                ctypes.windll.user32.SetCursorPos(cx, cy)
                time.sleep(0.04)
                input_tool._mouse_click_here("left")
                time.sleep(0.15)
                trace.append(f"clicked '{chosen['label']}' at ({cx}, {cy})")
            elif stype in {"hotkey", "key"}:
                keys = [str(k).lower() for k in (step.get("keys") or []) if str(k).strip()]
                if keys:
                    if keys == ["enter"] and not confirmed:
                        trace.append("skipped Enter (confirmation required)")
                        continue
                    send_hotkey(*keys)
                    time.sleep(0.12)
                    trace.append(f"pressed {'+'.join(keys)}")
            elif stype in {"type_text", "type"}:
                txt = str(step.get("text") or "")
                if txt:
                    send_unicode_text(txt)
                    time.sleep(0.08)
                    trace.append(f"typed '{txt[:30]}'")
            elif stype == "wait":
                time.sleep(max(0.05, min(1.2, float(step.get("seconds") or 0.2))))

        invalidate_screen_cache()
        return True, ("; ".join(trace) if trace else "Executed learned workflow."), trace

    def try_autonomous_resolve(
        self,
        *,
        goal: str,
        llm_generate_fn: Callable[[str, str], str] | None = None,
    ) -> dict:
        """
        Try (1) saved learned procedure, then (2) live full-screen scan + LLM/heuristic resolution.
        Returns {'status': 'done'|'teach'|'skip', 'summary': ..., 'steps': ..., 'snap': ..., 'teach_pending': ...}
        """
        snap = scan_actionable_screen(include_ocr=True, include_vision=bool(getattr(settings, "VORTEX_VISION_MODEL", "")))
        win = snap.get("window") or {}
        app = win.get("app") or "active_window"

        # 1. Check self-learned playbooks first
        learned = self.store.find_best_match(goal, app_hint=app)
        if learned:
            ok, msg, _trace = self.execute_steps(learned.steps, app_hint=learned.app, confirmed=False)
            self.store.record_outcome(learned.id, succeeded=ok)
            if ok:
                return {
                    "status": "done",
                    "summary": f"Used learned procedure '{learned.trigger}' on {learned.app}: {msg}.",
                    "steps": learned.steps,
                    "snap": snap,
                    "learned_used": learned.to_dict(),
                }

        # 1.5 Deterministic ordinal list/chat row OR exact on-screen label lookup
        ord_step = self._resolve_ordinal_or_named_step(goal=goal, snap=snap)
        if ord_step is not None:
            ok, msg, _trace = self.execute_steps([ord_step], app_hint=app, confirmed=False)
            if ok:
                if ord_step.get("save_trigger"):
                    try:
                        self.store.save_procedure(
                            app=app,
                            trigger=str(ord_step["save_trigger"]),
                            description=f"Auto-learned ordinal screen action on {app}",
                            steps=[ord_step],
                            source="self_discovered",
                        )
                    except Exception:
                        pass
                return {
                    "status": "done",
                    "summary": f"Scanned {win.get('title') or app} and completed action: {msg}.",
                    "steps": [ord_step],
                    "snap": snap,
                }

        # 2. Ask LLM Planner to ground action directly in scanned UIA boxes + grouped OCR coordinates
        controls = snap.get("controls") or []
        grouped_ocr = _group_ocr_lines(snap.get("ocr_words") or [], win_rect=win.get("rect"))
        if llm_generate_fn is not None and (controls or grouped_ocr or snap.get("ocr_text")):
            ctrl_lines = "\n".join(
                f"{idx + 1}. [{c['type']}] \"{c['name']}\" at ({c['x']},{c['y']})"
                for idx, c in enumerate(controls[:25])
            )
            ocr_coord_lines = "\n".join(
                f"- [OCR] \"{ln['text']}\" at ({ln['x']},{ln['y']})"
                for ln in grouped_ocr[:35]
            )
            sys_p = (
                "You are VORTEX's screen action planner. Given the active window, UI controls, and grouped OCR text lines with (x, y) coordinates, "
                "decide if you can confidently execute the user's UI task with safe steps (WITHOUT ever guessing Close/X buttons). "
                "Return ONLY JSON: "
                '{"confident": true, "steps": [{"type":"click_control","name":"...","x":150,"y":280,"rel_x":0.5,"rel_y":0.5,"fallback_ocr":"..."}], "learn_trigger": "short trigger phrase"} '
                "OR if ambiguous/uncertain: "
                '{"confident": false, "question": "Ask the user where to click or how to do it concisely", "candidate_indices": [1,2]}.'
            )
            user_p = (
                f"Active App: {app} | Window: {win.get('title')}\n"
                f"User Goal: {goal}\n"
                f"UI Controls:\n{ctrl_lines or '(none detected)'}\n"
                f"OCR Elements with (x, y) coords:\n{ocr_coord_lines or (snap.get('ocr_text') or '')[:900]}"
            )
            try:
                raw = llm_generate_fn(sys_p, user_p)
                m = re.search(r"\{.*\}", raw or "", re.DOTALL)
                if m:
                    plan = json.loads(m.group(0))
                    if plan.get("confident") and isinstance(plan.get("steps"), list) and plan["steps"]:
                        ok, msg, _trace = self.execute_steps(plan["steps"][:4], app_hint=app, confirmed=False)
                        if ok:
                            try:
                                self.store.save_procedure(
                                    app=app,
                                    trigger=str(plan.get("learn_trigger") or goal)[:80],
                                    description=f"Auto-learned on {app}: {goal[:100]}",
                                    steps=plan["steps"][:4],
                                    source="self_discovered",
                                )
                            except Exception:
                                pass
                            return {
                                "status": "done",
                                "summary": f"Scanned {win.get('title') or app} and completed action: {msg}. (Saved to learned skills!)",
                                "steps": plan["steps"][:4],
                                "snap": snap,
                            }
            except Exception:
                pass

        # 3. Uncertain — prepare interactive Teach prompt + visual numbered screen rings
        teach_payload = self.build_teach_prompt(goal=goal, snap=snap)
        return {
            "status": "teach",
            "summary": f"Not completely sure where to act on '{win.get('title') or app}'. Highlighted candidates on screen for learning.",
            "snap": snap,
            "teach_pending": teach_payload,
        }

    @staticmethod
    def _resolve_ordinal_or_named_step(*, goal: str, snap: dict) -> dict | None:
        low = (goal or "").lower().strip()
        win = snap.get("window") or {}
        app = (win.get("app") or "").lower()

        # Check ordinal references ("open the first chat", "click 2nd item", "top result")
        ord_m = re.search(
            r"\b(?:the\s+)?(?P<ord>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|top|last|bottom)\s+(?P<noun>chat|chats|message|messages|thread|conversation|dm|item|row|result|email|mail|notification|one)\b",
            low,
        )
        if ord_m:
            noun = ord_m.group("noun")
            idx = _ORDINAL_MAP.get(ord_m.group("ord"), 0)
            is_chat_pane = noun in {"chat", "chats", "message", "messages", "thread", "conversation", "dm"} or app in {"whatsapp", "telegram", "slack", "discord", "teams"}
            pane = "left_list" if is_chat_pane else "any"
            rows = _collect_list_row_candidates(snap, pane=pane)
            if rows and (idx == -1 or idx < len(rows)):
                chosen = rows[-1] if idx == -1 else rows[idx]
                return {
                    "type": "click_ordinal_row",
                    "ordinal": idx,
                    "pane": pane,
                    "label": chosen["label"],
                    "x": chosen["x"],
                    "y": chosen["y"],
                    "rel_x": chosen["rel_x"],
                    "rel_y": chosen["rel_y"],
                    "save_trigger": f"{ord_m.group('ord')} {noun}",
                }

        # Check direct exact/high-overlap match against visible grouped OCR phrases or UIA controls
        cleaned_target = re.sub(
            r"^\s*(?:please\s+|can\s+you\s+)?(?:open|select|click|tap|hit|choose)\s+(?:the\s+|on\s+)?",
            "",
            low,
        ).strip(" \"'.?!")
        cleaned_target = re.sub(r"\b(?:chat|button|tab|link|menu|icon|row|item|profile)\b$", "", cleaned_target).strip()
        if len(cleaned_target) >= 3 and cleaned_target not in {"first", "second", "third", "it", "this", "that", "one"}:
            wL, wT, wR, wB = win.get("rect") or [0, 0, 1920, 1080]
            wW, wH = max(1, wR - wL), max(1, wB - wT)
            for c in snap.get("controls") or []:
                cname = str(c.get("name") or "").strip()
                if cname and (cleaned_target == cname.lower() or cleaned_target in cname.lower()):
                    return {
                        "type": "click_control",
                        "name": cname,
                        "fallback_ocr": cname,
                        "x": int(c["x"]),
                        "y": int(c["y"]),
                        "rel_x": float(c.get("rel_x") or ((int(c["x"]) - wL) / wW)),
                        "rel_y": float(c.get("rel_y") or ((int(c["y"]) - wT) / wH)),
                    }
            for ln in _group_ocr_lines(snap.get("ocr_words") or [], win_rect=[wL, wT, wR, wB]):
                ltxt = ln["text"].lower()
                if cleaned_target == ltxt or (len(cleaned_target) >= 4 and cleaned_target in ltxt):
                    return {
                        "type": "click_control",
                        "name": ln["text"],
                        "fallback_ocr": ln["text"],
                        "x": ln["x"],
                        "y": ln["y"],
                        "rel_x": round((ln["x"] - wL) / wW, 4),
                        "rel_y": round((ln["y"] - wT) / wH, 4),
                    }
        return None

    def apply_teach_click(
        self,
        *,
        x: int,
        y: int,
        goal: str,
        label: str = "",
        execute_now: bool = True,
        confirmed: bool = False,
    ) -> dict:
        """Record a user-pointed screen click into permanent learned procedures and optionally click it."""
        info = describe_element_at_point(x, y)
        app = info["app"]
        ctrl_name = label.strip() or info["control_name"] or f"Button at ({info['rel_x']}, {info['rel_y']})"
        step = {
            "type": "click_control",
            "name": ctrl_name if info["control_name"] else "",
            "fallback_ocr": label.strip() or info["control_name"] or "",
            "rel_x": info["rel_x"],
            "rel_y": info["rel_y"],
            "x": int(x),
            "y": int(y),
        }
        proc = self.store.save_procedure(
            app=app,
            trigger=goal or f"click {ctrl_name}",
            description=f"User showed '{ctrl_name}' on {app} ({info['window_title'][:40]})",
            steps=[step],
            source="user_taught_click",
        )
        exec_msg = ""
        if execute_now:
            ok, msg, _ = self.execute_steps([step], app_hint=app, confirmed=confirmed)
            exec_msg = msg if ok else f"Saved, though immediate click skipped: {msg}"
        return {
            "ok": True,
            "procedure": proc.to_dict(),
            "element": info,
            "executed": bool(execute_now),
            "summary": f"Learned '{ctrl_name}' for {app} ({proc.success_count}x). {exec_msg}".strip(),
        }

    def parse_verbal_teach(self, *, text: str, pending_teach: dict) -> tuple[list[dict], str] | None:
        """Turn user's verbal/typed instructions (e.g. '#2', 'click Send', 'Ctrl+F, type Rahul, Enter') into learned steps."""
        raw = " ".join((text or "").strip().split())
        low = raw.lower()
        candidates = pending_teach.get("candidates") or []

        # Case 1: User picked a numbered ring (#1, 2, option 2, click 2)
        num_m = re.match(r"^(?:option\s+|number\s+|click\s+|use\s+)?#?(\d)\b", low)
        if num_m:
            idx = int(num_m.group(1))
            chosen = next((c for c in candidates if int(c.get("index", 0)) == idx), None)
            if chosen:
                step = {
                    "type": "click_control",
                    "name": chosen["label"],
                    "fallback_ocr": chosen["label"],
                    "rel_x": float(chosen.get("rel_x", 0.5)),
                    "rel_y": float(chosen.get("rel_y", 0.5)),
                    "x": int(chosen["x"]),
                    "y": int(chosen["y"]),
                }
                return [step], f"candidate #{idx} ({chosen['label']})"

        # Case 2: Multi-step sequence separated by comma / 'then' / 'and'
        clauses = [c.strip() for c in re.split(r"\s*(?:,|;|->|\bthen\b|\band then\b)\s*", raw, flags=re.IGNORECASE) if c.strip()]
        steps: list[dict] = []
        for cl in clauses[:6]:
            cl_low = cl.lower()
            if cl_low in {"enter", "press enter", "hit enter"}:
                steps.append({"type": "key", "keys": ["enter"]})
            elif cl_low.startswith(("press ", "hotkey ")):
                keys = [k.strip().lower() for k in re.split(r"[\s+]+", cl_low.split(" ", 1)[1]) if k.strip()]
                if keys:
                    steps.append({"type": "hotkey", "keys": keys})
            elif "ctrl+" in cl_low:
                keys = [k.strip().lower() for k in re.search(r"((?:ctrl|alt|shift)\+[a-z0-9]+)", cl_low).group(1).split("+")]
                steps.append({"type": "hotkey", "keys": keys})
            elif re.match(r"^(?:type|write)\s+", cl_low):
                payload = re.sub(r"^(?:type|write)\s+", "", cl, flags=re.IGNORECASE).strip(" \"'")
                if payload:
                    steps.append({"type": "type_text", "text": payload})
            else:
                target = re.sub(r"^(?:click|tap|select|hit|choose)\s+(?:on\s+|the\s+)?", "", cl, flags=re.IGNORECASE).strip(" \"'")
                target = re.sub(r"\b(?:button|icon|tab|box|field)\b", "", target, flags=re.IGNORECASE).strip()
                if target:
                    matched_cand = next((c for c in candidates if target.lower() in str(c.get("label") or "").lower()), None)
                    step = {
                        "type": "click_control",
                        "name": matched_cand["label"] if matched_cand else target,
                        "fallback_ocr": target,
                    }
                    if matched_cand:
                        step["rel_x"] = float(matched_cand.get("rel_x", 0.5))
                        step["rel_y"] = float(matched_cand.get("rel_y", 0.5))
                    steps.append(step)

        if steps:
            return steps, raw
        return None


def _parse_circled_send_text(question: str) -> tuple[bool, str]:
    """Detect send/reply commands for a circled screen region and extract the message text."""
    raw = " ".join((question or "").strip().split())
    low = raw.lower()
    if re.search(r"\b(?:what|why|how|explain|summarize|describe|read|translate)\b", low) and not re.search(
        r"\b(?:send|reply|message|text)\b", low
    ):
        return False, ""
    if re.match(r"^\s*send\s+me\s+(?:a\s+|the\s+)?(?:summary|details|info|link|explanation)\b", low):
        return False, ""

    m = re.match(
        r"^\s*(?:(?:hey|vortex|listen|please|pls|plz|just|now|ok(?:ay)?|can\s+you|could\s+you)[\s,]+)*(?:send|reply(?:\s+back)?|message|text|dm|say)\b(?P<rest>.*)$",
        raw,
        re.IGNORECASE,
    )
    if not m:
        return False, ""

    rest = (m.group("rest") or "").strip(" ,.:;!?\"'")
    if not rest:
        return True, ""

    # Remove trailing recipient pronoun phrasing ("a hy to him") or leading ("him a hy")
    rest = re.sub(
        r"\s+to\s+(?:him|her|them|this(?:\s+(?:chat|person|contact|user))?|that(?:\s+(?:chat|person|contact))?)$",
        "",
        rest,
        flags=re.IGNORECASE,
    ).strip()
    rest = re.sub(
        r"^(?:to\s+)?(?:him|her|them|this(?:\s+(?:chat|person|contact|user))?|that(?:\s+(?:chat|person|contact))?)\b\s*",
        "",
        rest,
        flags=re.IGNORECASE,
    ).strip()
    rest = re.sub(
        r"^(?:a\s+|an\s+|the\s+)?(?:whatsapp\s+|quick\s+|short\s+)?(?:message|msg|text|reply)\s*(?:saying|that|as|:|-)?\s*",
        "",
        rest,
        flags=re.IGNORECASE,
    ).strip(" ,.:;\"'")
    rest = re.sub(r"^(?:that|saying)\s+", "", rest, flags=re.IGNORECASE).strip(" ,.:;\"'")
    # "send him a hy" / "send a hello" -> drop leading indefinite article before short greeting tokens
    m_art = re.match(r"^a\s+([a-z0-9!?.]{1,18})$", rest, re.IGNORECASE)
    if m_art and m_art.group(1).lower() not in {"lot", "few", "bit"}:
        rest = m_art.group(1)
    if rest.lower() in {"a message", "message", "msg", "reply", "a reply", "text", "a text", "it", "this"}:
        rest = ""
    return True, rest


def is_circled_region_action_query(question: str) -> bool:
    """Fast classifier used by Circle-to-Ask to decide whether OCR-only action handling applies."""
    raw = " ".join((question or "").strip().split())
    low = raw.lower()
    if not low:
        return False
    is_send, _ = _parse_circled_send_text(raw)
    if is_send:
        return True
    if re.match(
        r"^\s*(?:(?:hey|vortex|listen|please|pls|plz|just|now|can\s+you|could\s+you)[\s,]+)*(?:click|tap|open|select|press|choose|type|write|enter|copy)\b",
        low,
    ):
        return True
    return False


def execute_circled_region_action(region_action: dict) -> tuple[bool, str]:
    """Execute a confirmed or safe action targeting the user's circled coordinates (cx, cy)."""
    from .tools.desktop_input_control import (
        DesktopInputControlTool,
        _ensure_dpi_aware,
        send_hotkey,
        send_unicode_text,
        set_clipboard_text,
    )

    _ensure_dpi_aware()
    action = str(region_action.get("action") or "click")
    target_label = str(region_action.get("target_label") or "circled item").strip()
    app = str(region_action.get("app") or "active window").strip()

    if action == "copy":
        text = str(region_action.get("text") or "").strip()
        if not text:
            return False, "No readable text was found inside the circled area to copy."
        ok = set_clipboard_text(text)
        return (ok, f"Copied circled text to clipboard: {text[:220]}" if ok else "Could not access Windows clipboard.")

    cx = int(region_action.get("cx") or 0)
    cy = int(region_action.get("cy") or 0)
    hwnd = int(region_action.get("hwnd") or 0)
    win = get_active_window_context(prefer_non_vortex=True)
    wL, wT, wR, wB = win.get("rect") or [0, 0, 1920, 1080]
    wW, wH = max(1, wR - wL), max(1, wB - wT)

    if cy <= wT + 38 or cx < 0 or cy < 0:
        return False, "Refused to click near the top window caption bar for safety."

    if not hwnd:
        hwnd = int(win.get("hwnd") or 0)
    if hwnd:
        bring_window_to_front(hwnd, maximize=bool(win.get("is_minimized")))
        time.sleep(0.18)

    input_tool = DesktopInputControlTool()
    ctypes.windll.user32.SetCursorPos(cx, cy)
    time.sleep(0.05)
    input_tool._mouse_click_here("left")
    invalidate_screen_cache()

    if action == "click":
        time.sleep(0.15)
        return True, f"Opened/clicked '{target_label}' in {app}."

    text = str(region_action.get("text") or "").strip()
    if action == "type_only":
        time.sleep(0.20)
        if not text:
            return True, f"Focused '{target_label}' in {app}."
        send_unicode_text(text)
        time.sleep(0.08)
        return True, f"Typed \"{text}\" into '{target_label}' in {app}."

    # action == "send_message"
    time.sleep(0.32)
    if not text:
        return True, f"Opened '{target_label}' in {app}. Tell me what message you want to send."

    text = input_tool.resolve_send_payload(text)

    # If a UIA message composer exists on the right content pane (not the left chat list), click it cleanly
    clicked_composer = False
    for box_hint in ("Type a message", "Message"):
        composer = input_tool._find_uia_element_center(box_hint)
        if composer and composer[0] > (wL + int(wW * 0.30)) and composer[1] > (wT + int(wH * 0.45)):
            ctypes.windll.user32.SetCursorPos(composer[0], composer[1])
            time.sleep(0.04)
            input_tool._mouse_click_here("left")
            time.sleep(0.10)
            clicked_composer = True
            break

    if not clicked_composer and "whatsapp" in app.lower() and wW >= 600 and wH >= 320:
        bx = wL + int(wW * 0.58)
        by = max(wT + 140, wB - 48)
        ctypes.windll.user32.SetCursorPos(bx, by)
        time.sleep(0.04)
        input_tool._mouse_click_here("left")
        time.sleep(0.10)

    send_unicode_text(text)
    time.sleep(0.10)
    send_hotkey("enter")
    invalidate_screen_cache()
    return True, f"Opened '{target_label}' in {app} and sent \"{text}\"."


def plan_circled_region_action(
    *,
    x: int,
    y: int,
    w: int,
    h: int,
    question: str,
    region_info: dict,
) -> dict:
    """Turn a Circle-to-Ask box + prompt into an immediate action, confirmation request, or QA fallback."""
    from .policy import Phase1Policy

    raw_q = " ".join((question or "").strip().split())
    low_q = raw_q.lower()
    cx = int(x) + max(8, int(w) // 2)
    cy = int(y) + max(8, int(h) // 2)

    win = get_active_window_context(prefer_non_vortex=True)
    app = str(win.get("app") or "active_window")
    hwnd = int(win.get("hwnd") or 0)
    ocr_lines = [str(ln).strip() for ln in (region_info.get("ocr_lines") or []) if str(ln).strip()]
    ocr_text = str(region_info.get("ocr_text") or "").strip()
    target_label = (ocr_lines[0] if ocr_lines else ocr_text.splitlines()[0] if ocr_text else "circled chat")[:48].strip()

    # 1. Copy circled text
    if re.match(r"^\s*(?:please\s+|just\s+)?(?:copy|extract\s+text)\b", low_q):
        ok, msg = execute_circled_region_action({"action": "copy", "text": ocr_text})
        return {"mode": "action_done", "executed": ok, "answer": msg}

    # 2. Send / reply to circled contact or chat
    is_send, send_body = _parse_circled_send_text(raw_q)
    if is_send:
        region_action = {
            "action": "send_message",
            "cx": cx,
            "cy": cy,
            "hwnd": hwnd,
            "app": app,
            "target_label": target_label or "circled chat",
            "text": send_body,
        }
        if not send_body:
            ok, msg = execute_circled_region_action(region_action)
            return {"mode": "action_done", "executed": ok, "answer": msg}

        pol = Phase1Policy().evaluate(
            query=f"send message {send_body} to {target_label or 'circled chat'}",
            tool_name="desktop_input_control",
        )
        if not pol.allowed:
            return {"mode": "action_done", "executed": False, "answer": "; ".join(pol.reasons)}
        if pol.requires_confirmation:
            return {
                "mode": "needs_confirmation",
                "region_action": region_action,
                "query": f"Open '{target_label or 'circled chat'}' and send \"{send_body}\"",
                "reasons": pol.reasons,
            }
        ok, msg = execute_circled_region_action(region_action)
        return {"mode": "action_done", "executed": ok, "answer": msg}

    # 3. Type into circled input field
    type_m = re.match(
        r"^\s*(?:(?:hey|vortex|listen|please|pls|just)[\s,]+)*(?:type|write|enter)\s+(?P<body2>.+)$",
        raw_q,
        re.IGNORECASE,
    )
    if type_m:
        body = type_m.group("body2").strip(" \"'")
        ok, msg = execute_circled_region_action(
            {
                "action": "type_only",
                "cx": cx,
                "cy": cy,
                "hwnd": hwnd,
                "app": app,
                "target_label": target_label or "circled field",
                "text": body,
            }
        )
        return {"mode": "action_done", "executed": ok, "answer": msg}

    # 4. Click / open / select circled UI element
    if re.match(
        r"^\s*(?:(?:hey|vortex|listen|please|pls|just)[\s,]+)*(?:click|tap|open|select|press|choose)\b",
        low_q,
    ):
        ok, msg = execute_circled_region_action(
            {
                "action": "click",
                "cx": cx,
                "cy": cy,
                "hwnd": hwnd,
                "app": app,
                "target_label": target_label or "circled item",
            }
        )
        return {"mode": "action_done", "executed": ok, "answer": msg}

    return {"mode": "qa"}


_skill_store: AdaptiveSkillStore | None = None
_agent_lock = threading.Lock()


def get_learned_skill_store() -> AdaptiveSkillStore:
    global _skill_store
    if _skill_store is None:
        with _agent_lock:
            if _skill_store is None:
                _skill_store = AdaptiveSkillStore()
    return _skill_store
